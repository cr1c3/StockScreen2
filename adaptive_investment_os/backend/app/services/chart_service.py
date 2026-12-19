from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd
from sqlalchemy import and_, case, desc, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.database import ensure_schema_migrations
from app.models.feature import FeatureStore
from app.models.stock import DailyOHLCV, InvestorFlow, StockMetadata
from app.pipeline.collector import Collector


def _normalize_ticker(ticker: str) -> str:
    t = str(ticker or "").strip().upper()
    if t.isdigit() and len(t) < 6:
        t = t.zfill(6)
    return t


def _upsert_rows(session: Session, model: Any, rows: List[Dict[str, Any]], keys: List[str]) -> None:
    if not rows:
        return
    dialect = session.bind.dialect.name
    chunk_size = 400 if dialect == "sqlite" else 4000
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i : i + chunk_size]
        if dialect == "postgresql":
            stmt = pg_insert(model).values(chunk)
        else:
            stmt = sqlite_insert(model).values(chunk)
        update_dict = {
            c.name: stmt.excluded[c.name]
            for c in model.__table__.columns
            if c.name not in keys
        }
        stmt = stmt.on_conflict_do_update(index_elements=keys, set_=update_dict)
        session.execute(stmt)
    session.commit()


def _safe_float(val: Any) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    return float(val)


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    return int(val)


def _is_real_flow_row(f: Optional[InvestorFlow]) -> bool:
    if f is None:
        return False
    return (
        (int(f.institution_buy or 0) != 0)
        or (int(f.foreign_buy or 0) != 0)
        or (int(f.individual_buy or 0) != 0)
        or (f.foreign_hold_ratio is not None)
    )


def _has_real_flow(flow_rows: List[InvestorFlow]) -> bool:
    return any(_is_real_flow_row(f) for f in flow_rows)


def _compute_streak(values: List[int]) -> int:
    """Count consecutive net-buy (>0) or net-sell (<0) days from the tail."""
    if not values:
        return 0
    latest = 0
    idx = len(values) - 1
    while idx >= 0 and values[idx] == 0:
        idx -= 1
    if idx < 0:
        return 0
    sign = 1 if values[idx] > 0 else -1
    streak = 0
    while idx >= 0 and ((values[idx] > 0 and sign > 0) or (values[idx] < 0 and sign < 0)):
        streak += sign
        idx -= 1
    return streak


def _summarize_window(points: List[Dict[str, Any]], n: int) -> Dict[str, Any]:
    sub = points[-n:] if n > 0 else points
    foreign_buy = sum(p["foreign_buy"] for p in sub)
    institution_buy = sum(p["institution_buy"] for p in sub)
    individual_buy = sum(p["individual_buy"] for p in sub)
    foreign_value = sum(p["foreign_value"] for p in sub)
    institution_value = sum(p["institution_value"] for p in sub)
    individual_value = sum(p["individual_value"] for p in sub)
    dual_buy_days = sum(1 for p in sub if p["foreign_buy"] > 0 and p["institution_buy"] > 0)
    foreign_buy_days = sum(1 for p in sub if p["foreign_buy"] > 0)
    inst_buy_days = sum(1 for p in sub if p["institution_buy"] > 0)
    return {
        "days": len(sub),
        "foreign_buy": int(foreign_buy),
        "institution_buy": int(institution_buy),
        "individual_buy": int(individual_buy),
        "foreign_value": round(foreign_value, 0),
        "institution_value": round(institution_value, 0),
        "individual_value": round(individual_value, 0),
        "dual_buy_days": dual_buy_days,
        "foreign_buy_days": foreign_buy_days,
        "inst_buy_days": inst_buy_days,
    }


def _compute_flow_summary(display_points: List[Dict[str, Any]], flow_status: str) -> Dict[str, Any]:
    if not display_points:
        empty = _summarize_window([], 0)
        return {
            "status": flow_status,
            "recent_5d": empty,
            "recent_20d": empty,
            "recent_60d": empty,
            "foreign_streak": 0,
            "inst_streak": 0,
            "latest_foreign_hold_ratio": None,
            "foreign_hold_ratio_change_20d": None,
        }

    if HAS_RUST_CORE:
        res = dict(
            aios_core.compute_flow_summary(
                [int(p["foreign_buy"]) for p in display_points],
                [int(p["institution_buy"]) for p in display_points],
                [int(p["individual_buy"]) for p in display_points],
                [float(p["close"]) for p in display_points],
                [p["foreign_hold_ratio"] for p in display_points],
            )
        )
        res["status"] = flow_status
        return res

    foreign_seq = [p["foreign_buy"] for p in display_points]
    inst_seq = [p["institution_buy"] for p in display_points]

    ratios = [p["foreign_hold_ratio"] for p in display_points if p["foreign_hold_ratio"] is not None]
    latest_ratio = ratios[-1] if ratios else None
    ratio_20d = None
    if len(display_points) >= 20:
        prev_ratios = [
            p["foreign_hold_ratio"]
            for p in display_points[-20:]
            if p["foreign_hold_ratio"] is not None
        ]
        if prev_ratios and latest_ratio is not None:
            ratio_20d = round(latest_ratio - prev_ratios[0], 2)

    return {
        "status": flow_status,
        "recent_5d": _summarize_window(display_points, 5),
        "recent_20d": _summarize_window(display_points, 20),
        "recent_60d": _summarize_window(display_points, 60),
        "foreign_streak": _compute_streak(foreign_seq),
        "inst_streak": _compute_streak(inst_seq),
        "latest_foreign_hold_ratio": latest_ratio,
        "foreign_hold_ratio_change_20d": ratio_20d,
    }


def get_stock_chart_payload(
    db: Session,
    ticker: str,
    target_date: Optional[date] = None,
    days: int = 360,
    sync_flow: bool = True,
    collector: Optional[Collector] = None,
) -> Dict[str, Any]:
    """
    종목의 OHLCV + 기술적 지표 + 실제 투자자 수급(외인/기관/개인) 통합 차트 데이터를 반환합니다.
    - 250봉의 워밍업 구간을 추가 조회하여 MA200/MA240 및 주봉/월봉 계산 정확도를 보장합니다.
    - DB 수급이 누락되었거나 과거 pykrx 0값 폴백으로 채워진 경우 Naver trend API로 자동 복구·적재합니다.
    """
    ensure_schema_migrations(db.get_bind())
    norm_ticker = _normalize_ticker(ticker)
    warmup_bars = 250
    total_limit = max(30, int(days)) + warmup_bars

    q = db.query(DailyOHLCV).filter(DailyOHLCV.ticker == norm_ticker)
    if target_date is not None:
        q = q.filter(DailyOHLCV.trade_date <= target_date)
    ohlcv_rows = q.order_by(DailyOHLCV.trade_date.desc()).limit(total_limit).all()

    if not ohlcv_rows:
        raise ValueError(f"No price data found for ticker {norm_ticker}")

    ohlcv_rows.reverse()
    dates = [row.trade_date for row in ohlcv_rows]
    ohlcv_start = dates[0]
    ohlcv_end = dates[-1]
    display_start_index = max(0, len(ohlcv_rows) - int(days))
    display_dates = dates[display_start_index:]

    meta = db.query(StockMetadata).filter(StockMetadata.ticker == norm_ticker).first()

    feature_rows = (
        db.query(FeatureStore)
        .filter(and_(FeatureStore.ticker == norm_ticker, FeatureStore.base_date.in_(dates)))
        .all()
    )
    feat_map = {f.base_date: f for f in feature_rows}

    flow_rows = (
        db.query(InvestorFlow)
        .filter(
            and_(
                InvestorFlow.ticker == norm_ticker,
                InvestorFlow.trade_date >= ohlcv_start,
                InvestorFlow.trade_date <= ohlcv_end,
            )
        )
        .all()
    )
    flow_map = {f.trade_date: f for f in flow_rows}

    recent_check_dates = display_dates[-60:]
    recent_real_count = sum(1 for d in recent_check_dates if _is_real_flow_row(flow_map.get(d)))
    recent_real_coverage = recent_real_count / max(1, len(recent_check_dates))

    tail_dates = display_dates[-5:]
    has_tail_real = any(_is_real_flow_row(flow_map.get(d)) for d in tail_dates)

    window_check_dates = display_dates[-min(len(display_dates), 240):]
    window_real_count = sum(1 for d in window_check_dates if _is_real_flow_row(flow_map.get(d)))
    window_real_coverage = window_real_count / max(1, len(window_check_dates))

    flow_status = "unavailable"
    if has_tail_real and recent_real_coverage >= 0.70 and window_real_coverage >= 0.65:
        flow_status = "cached"
    elif sync_flow:
        active_collector = collector or Collector()
        # Fetch at least the requested display window (or up to 550 calendar days) aligned to ohlcv_end
        cal_span = max(int(days * 1.6) + 30, 520)
        fetch_start = max(ohlcv_start, ohlcv_end - timedelta(days=cal_span))
        fetched_df = active_collector.fetch_investor_flow(
            norm_ticker,
            fetch_start.isoformat(),
            ohlcv_end.isoformat(),
            max_pages=12,
        )
        if not fetched_df.empty:
            flow_records = fetched_df.where(pd.notnull(fetched_df), None).to_dict(orient="records")
            _upsert_rows(db, InvestorFlow, flow_records, ["ticker", "trade_date"])
            flow_rows = (
                db.query(InvestorFlow)
                .filter(
                    and_(
                        InvestorFlow.ticker == norm_ticker,
                        InvestorFlow.trade_date >= ohlcv_start,
                        InvestorFlow.trade_date <= ohlcv_end,
                    )
                )
                .all()
            )
            flow_map = {f.trade_date: f for f in flow_rows}
            recent_flows = [flow_map[d] for d in recent_check_dates if d in flow_map]
            flow_status = "synced" if _has_real_flow(recent_flows) else "unavailable"
        elif _has_real_flow(list(flow_map.values())):
            flow_status = "partial"
    elif _has_real_flow(list(flow_map.values())):
        flow_status = "partial"

    # Compute fallback MAs cleanly across the entire loaded history (Rust when available)
    closes_list = [float(r.close) for r in ohlcv_rows]
    ma_windows = (5, 10, 20, 50, 60, 120, 150, 200, 240)
    if HAS_RUST_CORE:
        fallback_mas = aios_core.compute_multi_sma(closes_list, list(ma_windows))
        prev_closes = [None] + closes_list[:-1]
    else:
        closes_series = pd.Series(closes_list, dtype=float)
        fallback_mas = {
            w: closes_series.rolling(window=w, min_periods=w).mean().tolist() for w in ma_windows
        }
        prev_closes = closes_series.shift(1).tolist()

    points: List[Dict[str, Any]] = []
    for idx, row in enumerate(ohlcv_rows):
        d = row.trade_date
        f = feat_map.get(d)
        fl = flow_map.get(d)

        close_val = float(row.close)
        open_val = float(row.open)
        high_val = float(row.high)
        low_val = float(row.low)
        vol_val = int(row.volume)
        val_traded = int(row.value) if row.value is not None else int(close_val * vol_val)

        prev_c = prev_closes[idx]
        if f is not None and f.change_pct is not None and float(f.change_pct) != 0.0:
            chg_pct = round(float(f.change_pct), 2)
        elif prev_c is not None and not pd.isna(prev_c) and prev_c > 0:
            chg_pct = round(((close_val - prev_c) / prev_c) * 100.0, 2)
        else:
            chg_pct = 0.0

        inst_buy = _safe_int(fl.institution_buy, 0) if fl else 0
        for_buy = _safe_int(fl.foreign_buy, 0) if fl else 0
        ind_buy = _safe_int(fl.individual_buy, 0) if fl else 0
        hold_ratio = _safe_float(fl.foreign_hold_ratio) if fl else None

        def pick_ma(window: int) -> Optional[float]:
            feat_val = _safe_float(getattr(f, f"ma{window}", None)) if f is not None else None
            if feat_val is not None:
                return round(feat_val, 2)
            fb_val = fallback_mas[window][idx]
            return round(float(fb_val), 2) if not pd.isna(fb_val) else None

        points.append(
            {
                "date": d.strftime("%Y-%m-%d"),
                "is_warmup": idx < display_start_index,
                "open": open_val,
                "high": high_val,
                "low": low_val,
                "close": close_val,
                "volume": vol_val,
                "value": val_traded,
                "change_pct": chg_pct,
                "ma5": pick_ma(5),
                "ma10": pick_ma(10),
                "ma20": pick_ma(20),
                "ma50": pick_ma(50),
                "ma60": pick_ma(60),
                "ma120": pick_ma(120),
                "ma150": pick_ma(150),
                "ma200": pick_ma(200),
                "ma240": pick_ma(240),
                "rs_score": round(float(f.rs_score), 1) if f and f.rs_score is not None else None,
                "rsi14": round(float(f.rsi14), 2) if f and f.rsi14 is not None else None,
                "atr14": round(float(f.atr14), 2) if f and f.atr14 is not None else None,
                "vcp_score": round(float(f.vcp_score), 1) if f and f.vcp_score is not None else None,
                "vcp_count": int(f.vcp_count) if f and f.vcp_count is not None else 0,
                "pivot_price": float(f.pivot_price) if f and f.pivot_price is not None else None,
                "volume_dryup": bool(f.volume_dryup) if f and f.volume_dryup is not None else False,
                "trend_stage": int(f.trend_stage) if f and f.trend_stage is not None else None,
                "ma_alignment": bool(f.ma_alignment) if f and f.ma_alignment is not None else None,
                "institution_buy": inst_buy,
                "foreign_buy": for_buy,
                "individual_buy": ind_buy,
                "institution_value": round(inst_buy * close_val, 0),
                "foreign_value": round(for_buy * close_val, 0),
                "individual_value": round(ind_buy * close_val, 0),
                "foreign_hold_ratio": hold_ratio,
            }
        )

    display_points = points[display_start_index:]
    latest_pt = points[-1]

    return {
        "ticker": norm_ticker,
        "meta": {
            "ticker": norm_ticker,
            "company_name": meta.company_name if meta else norm_ticker,
            "market": meta.market if meta else "",
            "sector": meta.sector if meta else "",
            "industry": meta.industry if meta else "",
            "latest_date": latest_pt["date"],
            "latest_close": latest_pt["close"],
            "latest_change_pct": latest_pt["change_pct"],
            "rs_score": latest_pt["rs_score"],
            "trend_stage": latest_pt["trend_stage"],
            "ma_alignment": latest_pt["ma_alignment"],
            "flow_status": flow_status,
            "core_engine": "rust" if HAS_RUST_CORE else "python",
            "total_bars": len(points),
            "display_bars": len(display_points),
        },
        "display_start_index": display_start_index,
        "flow_summary": _compute_flow_summary(display_points, flow_status),
        "points": points,
    }


def sync_ticker_latest_data(
    db: Session,
    ticker: str,
    lookback_days: int = 420,
    collector: Optional[Collector] = None,
) -> Dict[str, Any]:
    """특정 종목의 최신 OHLCV 및 Naver 투자자 수급 데이터를 오늘 날짜까지 즉시 동기화합니다."""
    ensure_schema_migrations(db.get_bind())
    norm_ticker = _normalize_ticker(ticker)
    active_collector = collector or Collector()

    today_dt = datetime.now().date()
    start_dt = today_dt - timedelta(days=lookback_days)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str = today_dt.strftime("%Y-%m-%d")

    ohlcv_df = active_collector.fetch_single_ohlcv(norm_ticker, start_str, end_str)
    if not ohlcv_df.empty:
        ohlcv_df = ohlcv_df[
            (ohlcv_df["open"] > 0)
            & (ohlcv_df["high"] > 0)
            & (ohlcv_df["low"] > 0)
            & (ohlcv_df["close"] > 0)
        ].copy()
        if not ohlcv_df.empty:
            _upsert_rows(
                db,
                DailyOHLCV,
                ohlcv_df.to_dict(orient="records"),
                ["ticker", "trade_date"],
            )

    flow_df = active_collector.fetch_investor_flow(norm_ticker, start_str, end_str, max_pages=12)
    if not flow_df.empty:
        flow_rows = flow_df.where(pd.notnull(flow_df), None).to_dict(orient="records")
        _upsert_rows(db, InvestorFlow, flow_rows, ["ticker", "trade_date"])

    return get_stock_chart_payload(db, norm_ticker, target_date=None, days=360, sync_flow=False)


def search_stocks(db: Session, query: str = "", limit: int = 20) -> List[Dict[str, Any]]:
    """종목명 또는 티커로 메타데이터를 검색합니다."""
    q = (query or "").strip()
    if not q:
        featured_tickers = ["005930", "000660", "042700", "089030", "267260", "012450", "034020", "068270", "005380", "329180"]
        rows = (
            db.query(StockMetadata)
            .filter(StockMetadata.ticker.in_(featured_tickers))
            .all()
        )
        order_map = {t: i for i, t in enumerate(featured_tickers)}
        rows.sort(key=lambda r: order_map.get(r.ticker, 999))
        if len(rows) < limit:
            extra = (
                db.query(StockMetadata)
                .filter(StockMetadata.is_active == True, ~StockMetadata.ticker.in_(featured_tickers))
                .limit(limit - len(rows))
                .all()
            )
            rows.extend(extra)
    else:
        like_pattern = f"%{q}%"
        prefix_pattern = f"{q}%"
        rows = (
            db.query(StockMetadata)
            .filter(
                and_(
                    StockMetadata.is_active == True,
                    or_(
                        StockMetadata.ticker.ilike(like_pattern),
                        StockMetadata.company_name.ilike(like_pattern),
                    ),
                )
            )
            .order_by(
                case(
                    (StockMetadata.ticker == q, 0),
                    (StockMetadata.ticker.ilike(prefix_pattern), 1),
                    (StockMetadata.company_name.ilike(prefix_pattern), 2),
                    else_=3,
                ),
                StockMetadata.ticker.asc(),
            )
            .limit(limit)
            .all()
        )

    return [
        {
            "ticker": r.ticker,
            "company_name": r.company_name,
            "market": r.market,
            "sector": r.sector or "",
            "industry": r.industry or "",
        }
        for r in rows
    ]
