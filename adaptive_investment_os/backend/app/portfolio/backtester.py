from datetime import datetime, timedelta
from typing import List, Dict, Any
from sqlalchemy import select, and_, text
from sqlalchemy.orm import Session

from app.models.stock import DailyOHLCV
from app.models.feature import FeatureStore
from app.models.market_health import MarketHealthHistory
from app.rule_engine.engine import RuleEngine
from app.portfolio.engine import PortfolioEngine


class BacktestEngine:
    def __init__(self, rules_dir: str = None):
        self.rule_engine = RuleEngine(rules_dir)
        self.portfolio_engine = PortfolioEngine()

    def run_backtest(self, session: Session, rule_name: str, start_date, end_date, 
                     holding_days: int = 10, capital: float = 100000000.0, is_fallback: bool = False) -> Dict[str, Any]:
        """
        특정 기간 동안 지정한 스크리닝 룰의 성과를 백테스트 시뮬레이션합니다.
        
        :param session: 데이터베이스 세션
        :param rule_name: 검증할 YAML 규칙 이름 (예: 'stage2_minervini')
        :param start_date: 백테스트 시작일
        :param end_date: 백테스트 종료일
        :param holding_days: 최대 보유 영업일 수 (기본값: 10일 = 2주)
        :param capital: 가상 초기 자본금 (기본값: 100,000,000원)
        """
        from datetime import timedelta
        
        # 1. 대상 기간 및 청산 관리를 위한 연장 기간 내 모든 영업일 목록 조회
        extended_end_date = end_date + timedelta(days=45)  # 보유일수(10일) + 주말/휴일 대비 충분한 버퍼
        
        trading_dates = session.execute(
            select(DailyOHLCV.trade_date)
            .where(and_(DailyOHLCV.trade_date >= start_date, DailyOHLCV.trade_date <= extended_end_date))
            .distinct()
            .order_by(DailyOHLCV.trade_date.asc())
        ).scalars().all()
        
        if not trading_dates:
            return {"summary": {}, "trades": []}
            
        # 2. 백테스트 기간 내 모든 종목의 주가 데이터를 메모리에 캐싱 (성능 최적화)
        ohlcv_data = session.query(DailyOHLCV).filter(
            DailyOHLCV.trade_date >= start_date,
            DailyOHLCV.trade_date <= extended_end_date
        ).all()
        
        price_map = {}
        for row in ohlcv_data:
            if row.ticker not in price_map:
                price_map[row.ticker] = {}
            price_map[row.ticker][row.trade_date] = {
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close)
            }
            
        # 2-1. Fetch Beta tracking ETF data (KODEX 200 = 069500.KS) via yfinance
        import yfinance as yf
        try:
            etf_df = yf.download("069500.KS", start=start_date.strftime("%Y-%m-%d"), end=extended_end_date.strftime("%Y-%m-%d"), progress=False)
            if not etf_df.empty:
                price_map["BETA_ETF"] = {}
                for idx, r in etf_df.iterrows():
                    d = idx.date()
                    price_map["BETA_ETF"][d] = {
                        "open": float(r["Open"].iloc[0] if hasattr(r["Open"], "iloc") else r["Open"]),
                        "high": float(r["High"].iloc[0] if hasattr(r["High"], "iloc") else r["High"]),
                        "low": float(r["Low"].iloc[0] if hasattr(r["Low"], "iloc") else r["Low"]),
                        "close": float(r["Close"].iloc[0] if hasattr(r["Close"], "iloc") else r["Close"])
                    }
        except Exception as e:
            print(f"⚠️ [Backtester] Failed to fetch Beta ETF: {e}")
            
        # 2-2. 백테스트 기간 내 모든 시장 건전성 데이터를 일괄 조회하여 메모리에 캐싱
        health_regime_map = {}
        if not is_fallback:
            health_records = session.query(MarketHealthHistory).filter(
                MarketHealthHistory.base_date >= start_date,
                MarketHealthHistory.base_date <= end_date
            ).all()
            for hr in health_records:
                health_regime_map[hr.base_date] = hr.market_regime

        # 3. 일별 시뮬레이션 진행
        cash = capital
        active_positions = []  # 현재 보유 포지션 목록 (최대 5개)
        trades = []
        total_gains = 0.0
        total_losses = 0.0
        
        # 일별 자산 변화 기록 (시계열 차트용)
        daily_equity = []
        
        # 시장 건전성 연산 엔진 로드
        from app.portfolio.market_health_engine import MarketHealthEngine
        health_engine = MarketHealthEngine()
        
        print(f"🎬 [Backtester] {rule_name} 규칙으로 포트폴리오 백테스트 가동 ({start_date} ~ {end_date}, 보유기간: {holding_days}일, 자산: {capital:,.0f}원)...")
        
        for t_date in trading_dates:
            # A. 기존 포지션 업데이트 및 청산 판단
            closed_positions = []
            for pos in active_positions:
                ticker = pos["ticker"]
                
                # 해당 종목의 당일 가격 정보 조회
                if ticker not in price_map or t_date not in price_map[ticker]:
                    # 당일 주가 정보가 없는 경우 보유기간만 차감하고 유지
                    pos["holding_days_left"] -= 1
                    if pos["holding_days_left"] <= 0:
                        # 주가 정보가 없으나 만기된 경우 직전가로 강제 청산
                        closed_positions.append((pos, pos["entry_price"], "Time Exit (No Data)"))
                    continue
                    
                price_info = price_map[ticker][t_date]
                open_p = price_info["open"]
                high_p = price_info["high"]
                low_p = price_info["low"]
                close_p = price_info["close"]
                
                stop_loss = pos["stop_loss"]
                target = pos["target"]
                
                # 익절/손절 여부 체크
                # 1) 손절 체크
                if low_p <= stop_loss:
                    exit_price = open_p if open_p <= stop_loss else stop_loss
                    closed_positions.append((pos, exit_price, "Stop Loss"))
                # 2) 익절 체크
                elif high_p >= target:
                    exit_price = open_p if open_p >= target else target
                    closed_positions.append((pos, exit_price, "Target Limit"))
                # 3) 만기 체크
                else:
                    pos["holding_days_left"] -= 1
                    if pos["holding_days_left"] <= 0:
                        closed_positions.append((pos, close_p, "Time Exit"))
                        
            # 청산 처리 진행
            for pos, exit_price, reason in closed_positions:
                active_positions.remove(pos)
                
                # 결과 집계
                return_pct = ((exit_price - pos["entry_price"]) / pos["entry_price"]) * 100.0
                pnl = pos["position_value"] * (return_pct / 100.0)
                
                if pnl > 0:
                    total_gains += pnl
                else:
                    total_losses += abs(pnl)
                    
                cash += pos["position_value"] + pnl
                
                trades.append({
                    "ticker": pos["ticker"],
                    "entry_date": str(pos["entry_date"]),
                    "entry_price": pos["entry_price"],
                    "exit_date": str(t_date),
                    "exit_price": exit_price,
                    "return_pct": return_pct,
                    "pnl": pnl,
                    "shares": pos["shares"],
                    "position_value": pos["position_value"],
                    "exit_reason": reason
                })
                
            # B. 신규 진입 신호 스캔 (백테스트 기간 내에만 진입 가능)
            if t_date <= end_date:
                # 당일의 시장 Regime 조회 (메모리 캐시 맵 조회 및 없을 시 실시간 동적 계산)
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
                
                # Regime별 매매 한도 및 파라미터 동적 튜닝 (Adaptive Investment)
                if regime == "Bull":
                    max_slots = 5
                    allocation_pct = 0.20
                    stop_loss_pct = 0.07   # -7%
                    target_pct = 0.21      # +21%
                elif regime == "Constructive":
                    max_slots = 3
                    allocation_pct = 0.15
                    stop_loss_pct = 0.06   # -6%
                    target_pct = 0.18      # +18%
                elif regime == "Neutral":
                    max_slots = 2
                    allocation_pct = 0.10
                    stop_loss_pct = 0.05   # -5%
                    target_pct = 0.15      # +15%
                elif regime == "Weakening":
                    max_slots = 1
                    allocation_pct = 0.05
                    stop_loss_pct = 0.04   # -4%
                    target_pct = 0.10      # +10%
                else:  # Risk Off
                    max_slots = 0
                    allocation_pct = 0.0
                    stop_loss_pct = 0.0
                    target_pct = 0.0
                
                if len(active_positions) < max_slots and allocation_pct > 0:
                    # 당일 시그널 종목 조회
                    candidates = self.rule_engine.execute_rule(session, rule_name, t_date)
                    if candidates:
                        for cand in candidates:
                            if len(active_positions) >= max_slots:
                                break
                                
                            ticker = cand.ticker
                            # 이미 보유 중인 종목인 경우 제외
                            if any(pos["ticker"] == ticker for pos in active_positions):
                                continue
                                
                            # 진입 처리
                            entry_price = float(cand.close_price)
                            if entry_price <= 0:
                                continue
                                
                            # 단일 종목당 투자금액 산출 (총 자산 가치 기준 allocation_pct 배분)
                            current_total_equity = cash + sum(p["position_value"] for p in active_positions)
                            target_allocation = current_total_equity * allocation_pct
                            
                            # 가용 현금이 부족하면 가용 현금 전액 투입
                            position_value = min(cash, target_allocation)
                            if position_value < entry_price:
                                continue
                                
                            shares = int(position_value / entry_price)
                            if shares <= 0:
                                continue
                                
                            actual_pos_value = shares * entry_price
                            cash -= actual_pos_value
                            
                            # 동적 손절라인 및 익절라인 적용
                            stop_loss = entry_price * (1.0 - stop_loss_pct)
                            target = entry_price * (1.0 + target_pct)
                            
                            active_positions.append({
                                "ticker": ticker,
                                "entry_date": t_date,
                                "entry_price": entry_price,
                                "stop_loss": stop_loss,
                                "target": target,
                                "holding_days_left": holding_days,
                                "shares": shares,
                                "position_value": actual_pos_value
                            })
                            
                    # --- Beta Tracking (Market Index ETF Fallback) ---
                    if len(active_positions) < max_slots and regime in ["Bull", "Constructive"] and "BETA_ETF" in price_map and t_date in price_map["BETA_ETF"]:
                        empty_slots = max_slots - len(active_positions)
                        for _ in range(empty_slots):
                            ticker_suffix = len(active_positions)
                            ticker = f"069500.KS_beta_{ticker_suffix}"
                            
                            # Fetch beta prices for updating & exit checking
                            price_map[ticker] = price_map["BETA_ETF"]
                            
                            entry_price = price_map["BETA_ETF"][t_date]["close"]
                            current_total_equity = cash + sum(p["position_value"] for p in active_positions)
                            target_allocation = current_total_equity * allocation_pct
                            
                            position_value = min(cash, target_allocation)
                            if position_value < entry_price:
                                break
                                
                            shares = int(position_value / entry_price)
                            if shares <= 0:
                                break
                                
                            actual_pos_value = shares * entry_price
                            cash -= actual_pos_value
                            
                            # ETF Stop/Target
                            stop_loss = entry_price * (1.0 - stop_loss_pct)
                            target = entry_price * (1.0 + target_pct)
                            
                            active_positions.append({
                                "ticker": ticker,
                                "entry_date": t_date,
                                "entry_price": entry_price,
                                "stop_loss": stop_loss,
                                "target": target,
                                "holding_days_left": holding_days,
                                "shares": shares,
                                "position_value": actual_pos_value
                            })
                        
            # 매일 장 종료 후 총 자산 가치 기록
            current_total_equity = cash + sum(p["position_value"] for p in active_positions)
            daily_equity.append({
                "date": str(t_date),
                "equity": current_total_equity
            })

        # 4. 백테스트 통계 정리
        total_trades = len(trades)
        winning_trades = sum(1 for t in trades if t["pnl"] > 0)
        losing_trades = sum(1 for t in trades if t["pnl"] <= 0)
        
        win_rate = (winning_trades / total_trades * 100.0) if total_trades > 0 else 0.0
        avg_return = (sum(t["return_pct"] for t in trades) / total_trades) if total_trades > 0 else 0.0
        profit_factor = (total_gains / total_losses) if total_losses > 0 else (99.9 if total_gains > 0 else 0.0)
        
        # 기말 총 자산 가치 계산
        final_equity = cash + sum(p["position_value"] for p in active_positions)
        net_profit = final_equity - capital
        strategy_return_pct = (net_profit / capital) * 100.0
        
        # 지수 벤치마크 수익률 조회
        kospi_return = 0.0
        kosdaq_return = 0.0
        try:
            import FinanceDataReader as fdr
            start_str = start_date.strftime("%Y-%m-%d")
            end_str = end_date.strftime("%Y-%m-%d")
            
            # KOSPI
            kospi_daily = []
            df_kospi = fdr.DataReader("KS11", start_str, end_str)
            if not df_kospi.empty:
                close_start = float(df_kospi.iloc[0]["Close"])
                close_end = float(df_kospi.iloc[-1]["Close"])
                kospi_return = ((close_end - close_start) / close_start) * 100.0
                
                for date_val, row in df_kospi.iterrows():
                    kospi_eq = capital * (float(row["Close"]) / close_start)
                    kospi_daily.append({
                        "date": date_val.strftime("%Y-%m-%d"),
                        "equity": kospi_eq
                    })
                
            # KOSDAQ
            df_kosdaq = fdr.DataReader("KQ11", start_str, end_str)
            if not df_kosdaq.empty:
                close_start = float(df_kosdaq.iloc[0]["Close"])
                close_end = float(df_kosdaq.iloc[-1]["Close"])
                kosdaq_return = ((close_end - close_start) / close_start) * 100.0
        except Exception as e:
            print(f"⚠️ [Backtester] Failed to fetch benchmark returns: {e}")

        return {
            "summary": {
                "rule_name": rule_name,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "holding_days": holding_days,
                "initial_capital": capital,
                "net_profit": net_profit,
                "profit_factor": profit_factor,
                "total_trades": total_trades,
                "win_rate": win_rate,
                "avg_return_pct": avg_return,
                "winning_trades": winning_trades,
                "losing_trades": losing_trades,
                "strategy_return_pct": strategy_return_pct,
                "kospi_return_pct": kospi_return,
                "kosdaq_return_pct": kosdaq_return,
                "outperformance_pct": strategy_return_pct - kospi_return
            },
            "trades": trades,
            "daily_equity": daily_equity,
            "kospi_daily": kospi_daily if 'kospi_daily' in locals() else []
        }
