from datetime import datetime, timedelta
import math
import time
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import select, and_
from sqlalchemy.orm import Session

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.models.stock import DailyOHLCV
from app.models.market_health import MarketHealthHistory
from app.rule_engine.engine import RuleEngine
from app.portfolio.engine import PortfolioEngine


class BacktestEngine:
    def __init__(self, rules_dir: str = None):
        self.rule_engine = RuleEngine(rules_dir)
        self.portfolio_engine = PortfolioEngine()

    @staticmethod
    def _compute_benchmarks(start_date, end_date, capital: float) -> Tuple[float, float, List[Dict[str, Any]]]:
        kospi_return = 0.0
        kosdaq_return = 0.0
        kospi_daily: List[Dict[str, Any]] = []
        try:
            import FinanceDataReader as fdr

            start_str = start_date.strftime("%Y-%m-%d")
            end_str = end_date.strftime("%Y-%m-%d")

            df_kospi = fdr.DataReader("KS11", start_str, end_str)
            if not df_kospi.empty:
                close_start = float(df_kospi.iloc[0]["Close"])
                close_end = float(df_kospi.iloc[-1]["Close"])
                kospi_return = ((close_end - close_start) / close_start) * 100.0
                for date_val, row in df_kospi.iterrows():
                    kospi_eq = capital * (float(row["Close"]) / close_start)
                    kospi_daily.append({"date": date_val.strftime("%Y-%m-%d"), "equity": kospi_eq})

            df_kosdaq = fdr.DataReader("KQ11", start_str, end_str)
            if not df_kosdaq.empty:
                close_start = float(df_kosdaq.iloc[0]["Close"])
                close_end = float(df_kosdaq.iloc[-1]["Close"])
                kosdaq_return = ((close_end - close_start) / close_start) * 100.0
        except Exception as e:
            print(f"⚠️ [Backtester] Failed to fetch benchmark returns: {e}")

        return kospi_return, kosdaq_return, kospi_daily

    @staticmethod
    def _compute_drawdown_and_sharpe(daily_equity: List[Dict[str, Any]]) -> Tuple[float, float]:
        if not daily_equity:
            return 0.0, 0.0
        peak = daily_equity[0]["equity"]
        max_dd = 0.0
        rets = []
        for idx, pt in enumerate(daily_equity):
            eq = pt["equity"]
            if eq > peak:
                peak = eq
            if peak > 0:
                dd = ((peak - eq) / peak) * 100.0
                if dd > max_dd:
                    max_dd = dd
            if idx > 0:
                prev = daily_equity[idx - 1]["equity"]
                if prev > 0:
                    rets.append((eq - prev) / prev)

        sharpe = 0.0
        if len(rets) >= 2:
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / len(rets)
            std = math.sqrt(var)
            if std > 1e-12:
                sharpe = (mean / std) * math.sqrt(252.0)

        return round(max_dd, 2), round(sharpe, 2)

    def _prepare_backtest_context(
        self,
        session: Session,
        rule_name: str,
        start_date,
        end_date,
        is_fallback: bool = False,
    ) -> Optional[Dict[str, Any]]:
        extended_end_date = end_date + timedelta(days=45)

        trading_dates = (
            session.execute(
                select(DailyOHLCV.trade_date)
                .where(and_(DailyOHLCV.trade_date >= start_date, DailyOHLCV.trade_date <= extended_end_date))
                .distinct()
                .order_by(DailyOHLCV.trade_date.asc())
            )
            .scalars()
            .all()
        )
        if not trading_dates:
            return None

        ohlcv_data = (
            session.query(DailyOHLCV)
            .filter(DailyOHLCV.trade_date >= start_date, DailyOHLCV.trade_date <= extended_end_date)
            .all()
        )
        price_map: Dict[str, Dict[Any, Dict[str, float]]] = {}
        ohlcv_lookup: Dict[Tuple[str, Any], Tuple[float, float, float, float]] = {}
        for row in ohlcv_data:
            bar = (float(row.open), float(row.high), float(row.low), float(row.close))
            ohlcv_lookup[(row.ticker, row.trade_date)] = bar
            if not HAS_RUST_CORE:
                price_map.setdefault(row.ticker, {})[row.trade_date] = {
                    "open": bar[0],
                    "high": bar[1],
                    "low": bar[2],
                    "close": bar[3],
                }

        import yfinance as yf

        beta_by_date: Dict[Any, Tuple[float, float, float, float]] = {}
        try:
            etf_df = yf.download(
                "069500.KS",
                start=start_date.strftime("%Y-%m-%d"),
                end=extended_end_date.strftime("%Y-%m-%d"),
                progress=False,
            )
            if not etf_df.empty:
                beta_map: Dict[Any, Dict[str, float]] = {}
                for idx, r in etf_df.iterrows():
                    d = idx.date()
                    o = float(r["Open"].iloc[0] if hasattr(r["Open"], "iloc") else r["Open"])
                    h = float(r["High"].iloc[0] if hasattr(r["High"], "iloc") else r["High"])
                    l = float(r["Low"].iloc[0] if hasattr(r["Low"], "iloc") else r["Low"])
                    c = float(r["Close"].iloc[0] if hasattr(r["Close"], "iloc") else r["Close"])
                    beta_by_date[d] = (o, h, l, c)
                    if not HAS_RUST_CORE:
                        beta_map[d] = {"open": o, "high": h, "low": l, "close": c}
                if not HAS_RUST_CORE:
                    price_map["BETA_ETF"] = beta_map
        except Exception as e:
            print(f"⚠️ [Backtester] Failed to fetch Beta ETF: {e}")

        health_regime_map: Dict[Any, str] = {}
        if not is_fallback:
            health_records = (
                session.query(MarketHealthHistory)
                .filter(MarketHealthHistory.base_date >= start_date, MarketHealthHistory.base_date <= end_date)
                .all()
            )
            for hr in health_records:
                health_regime_map[hr.base_date] = hr.market_regime

        from app.portfolio.market_health_engine import MarketHealthEngine

        health_engine = MarketHealthEngine()
        date_strs = [str(d) for d in trading_dates]
        entry_active = [d <= end_date for d in trading_dates]
        regimes: List[str] = []
        raw_candidates: List[List[Tuple[str, float]]] = []
        ticker_to_idx: Dict[str, int] = {}
        ticker_names: List[str] = []

        for t_date in trading_dates:
            if t_date > end_date:
                regimes.append("Bull")
                raw_candidates.append([])
                continue

            regime = "Bull"
            if not is_fallback:
                if t_date in health_regime_map:
                    regime = health_regime_map[t_date]
                else:
                    try:
                        health_rec = health_engine.run_market_health_check(session, t_date)
                        if health_rec:
                            regime = health_rec.market_regime
                            health_regime_map[t_date] = regime
                    except Exception as ex:
                        print(f"⚠️ [Backtester] Failed to run dynamic market health check for {t_date}: {ex}")
            regimes.append(regime)

            day_cands: List[Tuple[str, float]] = []
            if regime != "Risk Off":
                candidates = self.rule_engine.execute_rule(session, rule_name, t_date)
                if candidates:
                    for cand in candidates:
                        tkr = cand.ticker
                        cp = float(cand.close_price)
                        if tkr not in ticker_to_idx:
                            ticker_to_idx[tkr] = len(ticker_names)
                            ticker_names.append(tkr)
                        day_cands.append((tkr, cp))
            raw_candidates.append(day_cands)

        num_days = len(trading_dates)
        num_tickers = len(ticker_names)
        prices_flat: List[Optional[Tuple[float, float, float, float]]] = [None] * (num_tickers * num_days)
        for tid, tkr in enumerate(ticker_names):
            row_offset = tid * num_days
            for did, td in enumerate(trading_dates):
                bar = ohlcv_lookup.get((tkr, td))
                if bar is not None:
                    prices_flat[row_offset + did] = bar

        beta_etf_bars = [beta_by_date.get(td) for td in trading_dates]
        candidates_indexed = [
            [(ticker_to_idx[tkr], cp) for tkr, cp in day_cands] for day_cands in raw_candidates
        ]

        return {
            "trading_dates": trading_dates,
            "date_strs": date_strs,
            "entry_active": entry_active,
            "regimes": regimes,
            "ticker_names": ticker_names,
            "prices_flat": prices_flat,
            "beta_etf_bars": beta_etf_bars,
            "candidates_indexed": candidates_indexed,
            "raw_candidates": raw_candidates,
            "price_map": price_map,
        }

    def _run_python_simulation(
        self,
        ctx: Dict[str, Any],
        holding_days: int,
        capital: float,
        stop_loss_scale: float = 1.0,
        target_scale: float = 1.0,
    ) -> Dict[str, Any]:
        trading_dates = ctx["trading_dates"]
        price_map = ctx["price_map"]
        regimes = ctx["regimes"]
        entry_active = ctx["entry_active"]
        raw_candidates = ctx["raw_candidates"]

        cash = capital
        active_positions: List[Dict[str, Any]] = []
        trades: List[Dict[str, Any]] = []
        total_gains = 0.0
        total_losses = 0.0
        daily_equity: List[Dict[str, Any]] = []

        for day_idx, t_date in enumerate(trading_dates):
            closed_positions = []
            for pos in active_positions:
                ticker = pos["ticker"]
                if ticker not in price_map or t_date not in price_map[ticker]:
                    pos["holding_days_left"] -= 1
                    if pos["holding_days_left"] <= 0:
                        closed_positions.append((pos, pos["entry_price"], "Time Exit (No Data)"))
                    continue

                price_info = price_map[ticker][t_date]
                open_p = price_info["open"]
                high_p = price_info["high"]
                low_p = price_info["low"]
                close_p = price_info["close"]

                stop_loss = pos["stop_loss"]
                target = pos["target"]
                if low_p <= stop_loss:
                    exit_price = open_p if open_p <= stop_loss else stop_loss
                    closed_positions.append((pos, exit_price, "Stop Loss"))
                elif high_p >= target:
                    exit_price = open_p if open_p >= target else target
                    closed_positions.append((pos, exit_price, "Target Limit"))
                else:
                    pos["holding_days_left"] -= 1
                    if pos["holding_days_left"] <= 0:
                        closed_positions.append((pos, close_p, "Time Exit"))

            for pos, exit_price, reason in closed_positions:
                active_positions.remove(pos)
                return_pct = ((exit_price - pos["entry_price"]) / pos["entry_price"]) * 100.0
                pnl = pos["position_value"] * (return_pct / 100.0)
                if pnl > 0:
                    total_gains += pnl
                else:
                    total_losses += abs(pnl)
                cash += pos["position_value"] + pnl
                trades.append(
                    {
                        "ticker": pos["ticker"],
                        "entry_date": str(pos["entry_date"]),
                        "entry_price": pos["entry_price"],
                        "exit_date": str(t_date),
                        "exit_price": exit_price,
                        "return_pct": return_pct,
                        "pnl": pnl,
                        "shares": pos["shares"],
                        "position_value": pos["position_value"],
                        "exit_reason": reason,
                    }
                )

            if entry_active[day_idx]:
                regime = regimes[day_idx]
                if regime == "Bull":
                    max_slots, allocation_pct, sl, tgt = 5, 0.20, 0.07, 0.21
                elif regime == "Constructive":
                    max_slots, allocation_pct, sl, tgt = 3, 0.15, 0.06, 0.18
                elif regime == "Neutral":
                    max_slots, allocation_pct, sl, tgt = 2, 0.10, 0.05, 0.15
                elif regime == "Weakening":
                    max_slots, allocation_pct, sl, tgt = 1, 0.05, 0.04, 0.10
                else:
                    max_slots, allocation_pct, sl, tgt = 0, 0.0, 0.0, 0.0

                stop_loss_pct = max(0.005, min(0.90, sl * stop_loss_scale))
                target_pct = max(0.01, tgt * target_scale)

                if len(active_positions) < max_slots and allocation_pct > 0:
                    for ticker, entry_price in raw_candidates[day_idx]:
                        if len(active_positions) >= max_slots:
                            break
                        if any(pos["ticker"] == ticker for pos in active_positions) or entry_price <= 0:
                            continue
                        current_total_equity = cash + sum(p["position_value"] for p in active_positions)
                        position_value = min(cash, current_total_equity * allocation_pct)
                        if position_value < entry_price:
                            continue
                        shares = int(position_value / entry_price)
                        if shares <= 0:
                            continue
                        actual_pos_value = shares * entry_price
                        cash -= actual_pos_value
                        active_positions.append(
                            {
                                "ticker": ticker,
                                "entry_date": t_date,
                                "entry_price": entry_price,
                                "stop_loss": entry_price * (1.0 - stop_loss_pct),
                                "target": entry_price * (1.0 + target_pct),
                                "holding_days_left": holding_days,
                                "shares": shares,
                                "position_value": actual_pos_value,
                            }
                        )

                    if (
                        len(active_positions) < max_slots
                        and regime in ["Bull", "Constructive"]
                        and "BETA_ETF" in price_map
                        and t_date in price_map["BETA_ETF"]
                    ):
                        empty_slots = max_slots - len(active_positions)
                        for _ in range(empty_slots):
                            ticker = f"069500.KS_beta_{len(active_positions)}"
                            price_map[ticker] = price_map["BETA_ETF"]
                            entry_price = price_map["BETA_ETF"][t_date]["close"]
                            current_total_equity = cash + sum(p["position_value"] for p in active_positions)
                            position_value = min(cash, current_total_equity * allocation_pct)
                            if position_value < entry_price:
                                break
                            shares = int(position_value / entry_price)
                            if shares <= 0:
                                break
                            actual_pos_value = shares * entry_price
                            cash -= actual_pos_value
                            active_positions.append(
                                {
                                    "ticker": ticker,
                                    "entry_date": t_date,
                                    "entry_price": entry_price,
                                    "stop_loss": entry_price * (1.0 - stop_loss_pct),
                                    "target": entry_price * (1.0 + target_pct),
                                    "holding_days_left": holding_days,
                                    "shares": shares,
                                    "position_value": actual_pos_value,
                                }
                            )

            current_total_equity = cash + sum(p["position_value"] for p in active_positions)
            daily_equity.append({"date": str(t_date), "equity": current_total_equity})

        total_trades = len(trades)
        winning_trades = sum(1 for t in trades if t["pnl"] > 0)
        losing_trades = sum(1 for t in trades if t["pnl"] <= 0)
        win_rate = (winning_trades / total_trades * 100.0) if total_trades > 0 else 0.0
        avg_return = (sum(t["return_pct"] for t in trades) / total_trades) if total_trades > 0 else 0.0
        profit_factor = (total_gains / total_losses) if total_losses > 0 else (99.9 if total_gains > 0 else 0.0)
        final_equity = cash + sum(p["position_value"] for p in active_positions)
        net_profit = final_equity - capital
        strategy_return_pct = (net_profit / capital) * 100.0
        max_dd, sharpe = self._compute_drawdown_and_sharpe(daily_equity)

        return {
            "total_trades": total_trades,
            "winning_trades": winning_trades,
            "losing_trades": losing_trades,
            "win_rate": win_rate,
            "avg_return_pct": avg_return,
            "profit_factor": profit_factor,
            "net_profit": net_profit,
            "strategy_return_pct": strategy_return_pct,
            "max_drawdown_pct": max_dd,
            "sharpe_ratio": sharpe,
            "trades": trades,
            "daily_equity": daily_equity,
        }

    def run_backtest(
        self,
        session: Session,
        rule_name: str,
        start_date,
        end_date,
        holding_days: int = 10,
        capital: float = 100000000.0,
        is_fallback: bool = False,
    ) -> Dict[str, Any]:
        """
        특정 기간 동안 지정한 스크리닝 룰의 성과를 백테스트 시뮬레이션합니다.
        """
        ctx = self._prepare_backtest_context(session, rule_name, start_date, end_date, is_fallback=is_fallback)
        if ctx is None:
            return {"summary": {}, "trades": []}

        print(f"🎬 [Backtester] {rule_name} 규칙으로 포트폴리오 백테스트 가동 ({start_date} ~ {end_date}, 보유기간: {holding_days}일, 자산: {capital:,.0f}원)...")

        if HAS_RUST_CORE:
            sim = dict(
                aios_core.simulate_backtest(
                    ctx["date_strs"],
                    ctx["ticker_names"],
                    ctx["entry_active"],
                    ctx["regimes"],
                    ctx["prices_flat"],
                    ctx["beta_etf_bars"],
                    ctx["candidates_indexed"],
                    int(holding_days),
                    float(capital),
                    1.0,
                    1.0,
                )
            )
            backend_name = "rust"
        else:
            sim = self._run_python_simulation(ctx, holding_days, capital, 1.0, 1.0)
            backend_name = "python"

        kospi_return, kosdaq_return, kospi_daily = self._compute_benchmarks(start_date, end_date, capital)

        return {
            "summary": {
                "rule_name": rule_name,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "holding_days": holding_days,
                "initial_capital": capital,
                "net_profit": sim["net_profit"],
                "profit_factor": sim["profit_factor"],
                "total_trades": sim["total_trades"],
                "win_rate": sim["win_rate"],
                "avg_return_pct": sim["avg_return_pct"],
                "winning_trades": sim["winning_trades"],
                "losing_trades": sim["losing_trades"],
                "strategy_return_pct": sim["strategy_return_pct"],
                "max_drawdown_pct": sim["max_drawdown_pct"],
                "sharpe_ratio": sim["sharpe_ratio"],
                "engine_backend": backend_name,
                "kospi_return_pct": kospi_return,
                "kosdaq_return_pct": kosdaq_return,
                "outperformance_pct": sim["strategy_return_pct"] - kospi_return,
            },
            "trades": sim["trades"],
            "daily_equity": sim["daily_equity"],
            "kospi_daily": kospi_daily,
        }

    def sweep_parameters(
        self,
        session: Session,
        rule_name: str,
        start_date,
        end_date,
        holding_days_list: List[int],
        stop_loss_scales: List[float],
        target_scales: List[float],
        capital: float = 100000000.0,
        is_fallback: bool = True,
    ) -> Dict[str, Any]:
        """
        다수 보유기간/손절배수/목표배수 조합을 Rust Rayon 병렬 스윕으로 동시 시뮬레이션합니다.
        """
        t0 = time.perf_counter()
        ctx = self._prepare_backtest_context(session, rule_name, start_date, end_date, is_fallback=is_fallback)
        if ctx is None:
            return {
                "rule_name": rule_name,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "total_combinations": 0,
                "elapsed_ms": 0.0,
                "engine_backend": "rust" if HAS_RUST_CORE else "python",
                "results": [],
            }

        param_tuples = [
            (int(hd), float(capital), float(sls), float(ts))
            for hd in holding_days_list
            for sls in stop_loss_scales
            for ts in target_scales
        ]

        if HAS_RUST_CORE:
            rows = list(
                aios_core.sweep_backtest_params(
                    ctx["date_strs"],
                    ctx["ticker_names"],
                    ctx["entry_active"],
                    ctx["regimes"],
                    ctx["prices_flat"],
                    ctx["beta_etf_bars"],
                    ctx["candidates_indexed"],
                    param_tuples,
                )
            )
            backend_name = "rust"
        else:
            rows = []
            for hd, cap, sls, ts in param_tuples:
                sim = self._run_python_simulation(ctx, hd, cap, sls, ts)
                rows.append(
                    {
                        "holding_days": hd,
                        "stop_loss_scale": sls,
                        "target_scale": ts,
                        "total_trades": sim["total_trades"],
                        "win_rate": round(sim["win_rate"], 2),
                        "avg_return_pct": round(sim["avg_return_pct"], 2),
                        "profit_factor": round(sim["profit_factor"], 2),
                        "net_profit": round(sim["net_profit"], 0),
                        "strategy_return_pct": round(sim["strategy_return_pct"], 2),
                        "max_drawdown_pct": sim["max_drawdown_pct"],
                        "sharpe_ratio": sim["sharpe_ratio"],
                    }
                )
            rows.sort(key=lambda r: (r["strategy_return_pct"], r["sharpe_ratio"]), reverse=True)
            backend_name = "python"

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "rule_name": rule_name,
            "start_date": str(start_date),
            "end_date": str(end_date),
            "total_combinations": len(param_tuples),
            "elapsed_ms": elapsed_ms,
            "engine_backend": backend_name,
            "results": rows,
        }
