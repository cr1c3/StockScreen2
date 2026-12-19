"""
Portfolio Lifecycle & Alert Engine (v1.3)
Tracks open swing positions, computes prioritized exit/risk alerts,
applies automatic Drawdown Brake from TradeJournal history, and computes
sector open-risk exposure (breakeven/partial-TP positions contribute 0% open risk).
"""
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.database import ensure_schema_migrations
from app.models.portfolio import PortfolioState, TradeJournal
from app.models.stock import DailyOHLCV, InvestorFlow, StockMetadata


def _normalize_ticker(ticker: str) -> str:
    t = str(ticker or "").strip().upper()
    if t.isdigit() and len(t) < 6:
        t = t.zfill(6)
    return t


def _drawdown_brake_py(dd_pct: float, consecutive_losses: int, base_risk_pct: float) -> Dict[str, Any]:
    dd = max(0.0, float(dd_pct or 0.0))
    base = max(0.0, float(base_risk_pct or 0.0))
    if dd >= 10.0 or consecutive_losses >= 5:
        return {
            "mode": "defensive",
            "effective_risk_pct": min(base, 0.5),
            "allow_risk_off_scout": False,
            "current_drawdown_pct": round(dd, 2),
            "consecutive_losses": int(consecutive_losses),
        }
    if dd >= 5.0 or consecutive_losses >= 3:
        return {
            "mode": "caution",
            "effective_risk_pct": min(base, 1.0),
            "allow_risk_off_scout": True,
            "current_drawdown_pct": round(dd, 2),
            "consecutive_losses": int(consecutive_losses),
        }
    return {
        "mode": "normal",
        "effective_risk_pct": base,
        "allow_risk_off_scout": True,
        "current_drawdown_pct": round(dd, 2),
        "consecutive_losses": int(consecutive_losses),
    }


def compute_drawdown_brake(dd_pct: float, consecutive_losses: int, base_risk_pct: float) -> Dict[str, Any]:
    if HAS_RUST_CORE:
        return dict(aios_core.compute_drawdown_brake(float(dd_pct), int(consecutive_losses), float(base_risk_pct)))
    return _drawdown_brake_py(dd_pct, consecutive_losses, base_risk_pct)


def _compute_journal_stats(db: Session, target_date: Optional[date] = None) -> Dict[str, Any]:
    q = db.query(TradeJournal).filter(TradeJournal.exit_date.isnot(None), TradeJournal.realized_return.isnot(None))
    if target_date is not None:
        q = q.filter(TradeJournal.exit_date <= target_date)
    closed = q.order_by(TradeJournal.exit_date.asc(), TradeJournal.created_at.asc()).all()

    if not closed:
        return {
            "total_closed": 0,
            "win_rate": 0.0,
            "avg_return_pct": 0.0,
            "consecutive_losses": 0,
            "realized_drawdown_pct": 0.0,
        }

    returns = [float(t.realized_return or 0.0) for t in closed]
    wins = sum(1 for r in returns if r > 0.0)
    win_rate = round((wins / len(returns)) * 100.0, 1)
    avg_ret = round(sum(returns) / len(returns), 2)

    consecutive_losses = 0
    for r in reversed(returns):
        if r <= 0.0:
            consecutive_losses += 1
        else:
            break

    # Approximate account equity drawdown from realized trades
    eq = 100.0
    peak = 100.0
    max_dd = 0.0
    for t in closed:
        w = max(0.0, min(100.0, float(t.position_size_pct or 10.0))) / 100.0
        r = float(t.realized_return or 0.0) / 100.0
        eq = max(1.0, eq * (1.0 + w * r))
        if eq > peak:
            peak = eq
    current_dd = ((peak - eq) / peak) * 100.0 if peak > 0 else 0.0
    if current_dd > max_dd:
        max_dd = current_dd

    return {
        "total_closed": len(closed),
        "win_rate": win_rate,
        "avg_return_pct": avg_ret,
        "consecutive_losses": consecutive_losses,
        "realized_drawdown_pct": round(current_dd, 2),
    }


def _compute_sma10(closes: List[float]) -> Optional[float]:
    if len(closes) < 10:
        return None
    if HAS_RUST_CORE:
        arr = aios_core.compute_sma(closes, 10)
        return arr[-1]
    return round(sum(closes[-10:]) / 10.0, 2)


def get_portfolio_overview(
    db: Session,
    total_capital: float = 100_000_000.0,
    target_date: Optional[date] = None,
    base_risk_pct: float = 1.5,
) -> Dict[str, Any]:
    ensure_schema_migrations(db.get_bind())
    capital = max(1.0, float(total_capital or 100_000_000.0))

    journal_stats = _compute_journal_stats(db, target_date)
    brake = compute_drawdown_brake(
        journal_stats["realized_drawdown_pct"],
        journal_stats["consecutive_losses"],
        base_risk_pct,
    )

    open_rows = db.query(PortfolioState).filter(PortfolioState.quantity > 0).all()
    if not open_rows:
        return {
            "open_count": 0,
            "total_invested": 0.0,
            "total_market_value": 0.0,
            "total_open_risk_pct": 0.0,
            "sector_counts": {},
            "sector_open_risk_pct": {},
            "drawdown_brake": brake,
            "journal_stats": journal_stats,
            "positions": [],
            "alerts": [],
        }

    tickers = [r.ticker for r in open_rows]
    meta_rows = db.query(StockMetadata).filter(StockMetadata.ticker.in_(tickers)).all()
    meta_map = {m.ticker: m for m in meta_rows}

    positions: List[Dict[str, Any]] = []
    alerts: List[Dict[str, Any]] = []
    sector_counts: Dict[str, int] = {}
    sector_open_risk_pct: Dict[str, float] = {}
    total_invested = 0.0
    total_market_value = 0.0
    total_open_risk_pct = 0.0

    priority_order = {
        "CRITICAL": 0,
        "TAKE_PROFIT": 1,
        "TRAILING_EXIT": 2,
        "FLOW_EXIT": 3,
        "TIME_EXIT": 4,
        "STAGNANT": 5,
    }

    for row in open_rows:
        tkr = row.ticker
        meta = meta_map.get(tkr)
        company_name = meta.company_name if meta else tkr
        sector = (row.sector or (meta.sector if meta else "") or "기타").strip() or "기타"

        q_price = db.query(DailyOHLCV).filter(DailyOHLCV.ticker == tkr)
        if target_date is not None:
            q_price = q_price.filter(DailyOHLCV.trade_date <= target_date)
        recent_bars = q_price.order_by(DailyOHLCV.trade_date.desc()).limit(25).all()
        recent_bars.reverse()

        qty = float(row.quantity or 0.0)
        avg_price = float(row.average_price or 0.0)
        stop_loss = float(row.stop_loss) if row.stop_loss is not None else round(avg_price * 0.93, 2)
        first_target = float(row.first_target) if row.first_target is not None else round(avg_price * 1.10, 2)
        partial_taken = bool(row.partial_taken)

        latest_close = float(recent_bars[-1].close) if recent_bars else float(row.current_price or avg_price)
        latest_high = float(recent_bars[-1].high) if recent_bars else latest_close
        latest_date = recent_bars[-1].trade_date if recent_bars else None
        closes = [float(b.close) for b in recent_bars]
        ma10 = _compute_sma10(closes)

        holding_days = 0
        if row.entry_date is not None:
            end_d = latest_date or target_date or date.today()
            holding_days = sum(1 for b in recent_bars if b.trade_date > row.entry_date and b.trade_date <= end_d)
            if holding_days == 0 and end_d > row.entry_date:
                holding_days = max(0, int((end_d - row.entry_date).days * 5 / 7))

        # 5D investor flow check
        q_flow = db.query(InvestorFlow).filter(InvestorFlow.ticker == tkr)
        if target_date is not None:
            q_flow = q_flow.filter(InvestorFlow.trade_date <= target_date)
        flow_5d_rows = q_flow.order_by(InvestorFlow.trade_date.desc()).limit(5).all()
        f5 = sum(int(fl.foreign_buy or 0) for fl in flow_5d_rows)
        i5 = sum(int(fl.institution_buy or 0) for fl in flow_5d_rows)
        has_flow_5d = any((int(fl.foreign_buy or 0) != 0 or int(fl.institution_buy or 0) != 0) for fl in flow_5d_rows)

        invested = avg_price * qty
        market_val = latest_close * qty
        pnl_amount = market_val - invested
        pnl_pct = ((latest_close - avg_price) / avg_price * 100.0) if avg_price > 0 else 0.0

        # Breakeven/partial-TP positions contribute 0% open risk (unlocking sector leader scaling)
        open_risk_pct = 0.0
        if not partial_taken and avg_price > stop_loss:
            open_risk_pct = ((avg_price - stop_loss) * qty / capital) * 100.0

        sector_counts[sector] = sector_counts.get(sector, 0) + 1
        sector_open_risk_pct[sector] = round(sector_open_risk_pct.get(sector, 0.0) + open_risk_pct, 3)
        total_invested += invested
        total_market_value += market_val
        total_open_risk_pct += open_risk_pct

        pos_alerts: List[Dict[str, Any]] = []
        if latest_close <= stop_loss:
            pos_alerts.append({
                "severity": "CRITICAL",
                "code": "stop_hit",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"손절가({stop_loss:,.0f}원) 이탈 — 즉시 청산 점검 필요",
                "action": "close",
            })
        elif latest_close <= stop_loss * 1.02:
            pos_alerts.append({
                "severity": "CRITICAL",
                "code": "stop_near",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"손절가({stop_loss:,.0f}원) 2% 이내 근접 — 대응 준비",
                "action": "close",
            })

        if not partial_taken and (latest_high >= first_target or latest_close >= first_target):
            pos_alerts.append({
                "severity": "TAKE_PROFIT",
                "code": "partial_tp_ready",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"1차 목표가(+10%, {first_target:,.0f}원) 도달 — 절반 익절 & 본절(+0.5%) 스탑 상향",
                "action": "partial_exit",
            })
        elif partial_taken and ma10 is not None and latest_close < ma10:
            pos_alerts.append({
                "severity": "TRAILING_EXIT",
                "code": "ma10_break",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"10일 이동평균선({ma10:,.0f}원) 이탈 — 잔량 익절 권장",
                "action": "close",
            })

        if has_flow_5d and f5 < 0 and i5 < 0:
            pos_alerts.append({
                "severity": "FLOW_EXIT",
                "code": "flow_outflow",
                "ticker": tkr,
                "company_name": company_name,
                "message": "최근 5일 외국인·기관 동반 순매도 이탈 — 비중 축소 검토",
                "action": "review",
            })

        if holding_days >= 20:
            pos_alerts.append({
                "severity": "TIME_EXIT",
                "code": "max_holding",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"스윙 최대 보유기간({holding_days}거래일) 도달 — 청산/교체 검토",
                "action": "close",
            })
        elif holding_days >= 10 and -2.0 <= pnl_pct <= 2.0:
            pos_alerts.append({
                "severity": "STAGNANT",
                "code": "dead_money",
                "ticker": tkr,
                "company_name": company_name,
                "message": f"{holding_days}거래일 경과 횡보({pnl_pct:+.1f}%) — 모멘텀 둔화 교체 검토",
                "action": "review",
            })

        alerts.extend(pos_alerts)
        positions.append({
            "ticker": tkr,
            "company_name": company_name,
            "sector": sector,
            "quantity": int(qty) if qty.is_integer() else qty,
            "average_price": round(avg_price, 2),
            "current_price": round(latest_close, 2),
            "stop_loss": round(stop_loss, 2),
            "first_target": round(first_target, 2),
            "ma10": round(ma10, 2) if ma10 is not None else None,
            "partial_taken": partial_taken,
            "entry_date": row.entry_date.isoformat() if row.entry_date else None,
            "holding_days": holding_days,
            "invested_value": round(invested, 0),
            "market_value": round(market_val, 0),
            "pnl_amount": round(pnl_amount, 0),
            "pnl_pct": round(pnl_pct, 2),
            "open_risk_pct": round(open_risk_pct, 2),
            "weight_pct": round((market_val / capital) * 100.0, 2),
            "alerts": pos_alerts,
            "latest_price_date": latest_date.isoformat() if latest_date else None,
        })

    alerts.sort(key=lambda a: priority_order.get(a["severity"], 99))
    positions.sort(key=lambda p: (min([priority_order.get(a["severity"], 99) for a in p["alerts"]] + [99]), -p["market_value"]))

    return {
        "open_count": len(positions),
        "total_invested": round(total_invested, 0),
        "total_market_value": round(total_market_value, 0),
        "total_open_risk_pct": round(total_open_risk_pct, 2),
        "sector_counts": sector_counts,
        "sector_open_risk_pct": sector_open_risk_pct,
        "drawdown_brake": brake,
        "journal_stats": journal_stats,
        "positions": positions,
        "alerts": alerts,
    }


def record_buy(
    db: Session,
    ticker: str,
    quantity: int,
    entry_price: float,
    stop_loss: float,
    first_target: Optional[float] = None,
    entry_date: Optional[date] = None,
    sector: Optional[str] = None,
    total_capital: float = 100_000_000.0,
) -> Dict[str, Any]:
    ensure_schema_migrations(db.get_bind())
    norm = _normalize_ticker(ticker)
    if quantity <= 0 or entry_price <= 0:
        raise ValueError("quantity and entry_price must be > 0")
    if stop_loss <= 0 or stop_loss >= entry_price:
        raise ValueError("stop_loss must satisfy 0 < stop_loss < entry_price")

    meta = db.query(StockMetadata).filter(StockMetadata.ticker == norm).first()
    resolved_sector = (sector or (meta.sector if meta else "") or "기타").strip() or "기타"
    resolved_date = entry_date or date.today()
    resolved_target = float(first_target) if first_target and first_target > entry_price else round(entry_price * 1.10, 2)
    cap = max(1.0, float(total_capital or 100_000_000.0))

    existing = db.query(PortfolioState).filter(PortfolioState.ticker == norm).first()
    if existing and float(existing.quantity or 0) > 0:
        old_qty = float(existing.quantity)
        old_avg = float(existing.average_price)
        new_qty = old_qty + quantity
        new_avg = ((old_qty * old_avg) + (quantity * entry_price)) / new_qty
        existing.quantity = new_qty
        existing.average_price = round(new_avg, 2)
        existing.current_price = round(entry_price, 2)
        existing.stop_loss = round(max(float(existing.stop_loss or 0.0), stop_loss), 2)
        existing.first_target = round(new_avg * 1.10, 2)
        existing.initial_quantity = float(existing.initial_quantity or old_qty) + quantity
        existing.actual_weight = round((new_qty * entry_price / cap) * 100.0, 2)
        existing.sector = resolved_sector
        existing.updated_at = datetime.now()
    else:
        weight = round((quantity * entry_price / cap) * 100.0, 2)
        row = PortfolioState(
            ticker=norm,
            quantity=quantity,
            average_price=round(entry_price, 2),
            current_price=round(entry_price, 2),
            target_weight=weight,
            actual_weight=weight,
            stop_loss=round(stop_loss, 2),
            entry_date=resolved_date,
            initial_quantity=quantity,
            partial_taken=False,
            first_target=resolved_target,
            sector=resolved_sector,
        )
        db.merge(row)

    db.commit()
    return {"status": "ok", "ticker": norm, "action": "buy", "quantity": quantity, "entry_price": entry_price}


def record_partial_exit(
    db: Session,
    ticker: str,
    exit_price: float,
    exit_date: Optional[date] = None,
    total_capital: float = 100_000_000.0,
    notes: str = "",
) -> Dict[str, Any]:
    ensure_schema_migrations(db.get_bind())
    norm = _normalize_ticker(ticker)
    if exit_price <= 0:
        raise ValueError("exit_price must be > 0")

    pos = db.query(PortfolioState).filter(and_(PortfolioState.ticker == norm, PortfolioState.quantity > 0)).first()
    if not pos:
        raise ValueError(f"No open position found for {norm}")

    cur_qty = int(float(pos.quantity))
    avg_price = float(pos.average_price)
    eff_exit_date = exit_date or date.today()
    be_stop = round(max(float(pos.stop_loss or 0.0), avg_price * 1.005), 2)
    cap = max(1.0, float(total_capital or 100_000_000.0))

    sold_qty = 0
    if cur_qty >= 2:
        sold_qty = cur_qty // 2
        rem_qty = cur_qty - sold_qty
        ret_pct = round(((exit_price - avg_price) / avg_price) * 100.0 - 0.30, 2)
        pos_size_pct = round((sold_qty * avg_price / cap) * 100.0, 2)
        journal = TradeJournal(
            ticker=norm,
            entry_date=pos.entry_date or eff_exit_date,
            exit_date=eff_exit_date,
            entry_price=round(avg_price, 2),
            exit_price=round(exit_price, 2),
            position_size_pct=min(100.0, pos_size_pct),
            realized_return=ret_pct,
            technical_score_at_buy=0.0,
            fundamental_score_at_buy=0.0,
            flow_score_at_buy=0.0,
            user_notes=notes or "1차 절반 익절 (+10% 단계형 트레일링)",
        )
        db.add(journal)
        pos.quantity = rem_qty
        pos.actual_weight = round((rem_qty * exit_price / cap) * 100.0, 2)
    pos.partial_taken = True
    pos.stop_loss = be_stop
    pos.current_price = round(exit_price, 2)
    pos.updated_at = datetime.now()
    db.commit()

    return {
        "status": "ok",
        "ticker": norm,
        "action": "partial_exit",
        "sold_quantity": sold_qty,
        "remaining_quantity": int(float(pos.quantity)),
        "new_stop_loss": be_stop,
    }


def close_position(
    db: Session,
    ticker: str,
    exit_price: float,
    exit_date: Optional[date] = None,
    total_capital: float = 100_000_000.0,
    reason: str = "",
) -> Dict[str, Any]:
    ensure_schema_migrations(db.get_bind())
    norm = _normalize_ticker(ticker)
    if exit_price <= 0:
        raise ValueError("exit_price must be > 0")

    pos = db.query(PortfolioState).filter(and_(PortfolioState.ticker == norm, PortfolioState.quantity > 0)).first()
    if not pos:
        raise ValueError(f"No open position found for {norm}")

    cur_qty = float(pos.quantity)
    avg_price = float(pos.average_price)
    eff_exit_date = exit_date or date.today()
    cap = max(1.0, float(total_capital or 100_000_000.0))

    ret_pct = round(((exit_price - avg_price) / avg_price) * 100.0 - 0.30, 2)
    pos_size_pct = round((cur_qty * avg_price / cap) * 100.0, 2)

    journal = TradeJournal(
        ticker=norm,
        entry_date=pos.entry_date or eff_exit_date,
        exit_date=eff_exit_date,
        entry_price=round(avg_price, 2),
        exit_price=round(exit_price, 2),
        position_size_pct=min(100.0, pos_size_pct),
        realized_return=ret_pct,
        technical_score_at_buy=0.0,
        fundamental_score_at_buy=0.0,
        flow_score_at_buy=0.0,
        user_notes=reason or "전량 청산",
    )
    db.add(journal)
    db.delete(pos)
    db.commit()

    return {
        "status": "ok",
        "ticker": norm,
        "action": "close",
        "closed_quantity": int(cur_qty) if cur_qty.is_integer() else cur_qty,
        "exit_price": round(exit_price, 2),
        "realized_return_pct": ret_pct,
    }
