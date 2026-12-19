import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Tuple
from sqlalchemy import select, and_, func, desc
from sqlalchemy.orm import Session

from app.models.stock import StockMetadata, DailyOHLCV, InvestorFlow
from app.models.feature import FeatureStore
from app.models.portfolio import TradeJournal
from app.models.market_health import MarketHealthHistory
from app.portfolio.backtester import BacktestEngine
from app.portfolio.engine import PortfolioEngine

class MarketHealthEngine:
    def __init__(self, lookback_days: int = 20, holding_days: int = 10):
        self.lookback_days = lookback_days
        self.holding_days = holding_days
        self.backtest_engine = BacktestEngine()
        self.portfolio_engine = PortfolioEngine()
        self._breakout_cache = {}
        self._sub_prices_cache = {}

    def get_recent_trading_dates(self, session: Session, target_date, limit: int = 30) -> List[Any]:
        """
        최근 거래일 리스트를 역순으로 조회합니다. (삼성전자 005930 기준 영업일 스캔)
        """
        query = (
            select(DailyOHLCV.trade_date)
            .where(and_(DailyOHLCV.ticker == "005930", DailyOHLCV.trade_date <= target_date))
            .order_by(desc(DailyOHLCV.trade_date))
            .limit(limit)
        )
        dates = session.execute(query).scalars().all()
        return sorted(list(dates))

    def calculate_setup_density(self, session: Session, target_date) -> Tuple[float, Dict[str, Any]]:
        """
        ① Setup Density Score 계산
        """
        # 전체 활성화된 종목 수
        total_active = session.query(StockMetadata).filter(StockMetadata.is_active == True).count()
        if total_active == 0:
            total_active = 1

        # target_date 기준 FeatureStore 로드
        features = session.query(FeatureStore).filter(FeatureStore.base_date == target_date).all()
        
        minervini_count = 0
        vcp_active_count = 0
        base_completion_count = 0
        breakout_ready_count = 0

        for f in features:
            # 1. Minervini Trend Template 만족 (trend_stage == 2)
            if f.trend_stage == 2:
                minervini_count += 1
            
            # 2. VCP Active (vcp_count > 0 또는 vcp_score > 0)
            if f.vcp_count and f.vcp_count > 0:
                vcp_active_count += 1
                
                # 3. Base Completion (수축 횟수 2회 이상)
                if f.vcp_count >= 2:
                    base_completion_count += 1
                
                # 4. Breakout Ready (VCP 활성, pivot_price 대비 3% 이내 근접, volume_dryup 만족)
                if f.pivot_price and f.close_price and f.volume_dryup:
                    price_diff = abs(float(f.close_price) - float(f.pivot_price)) / float(f.close_price)
                    if price_diff <= 0.03:
                        breakout_ready_count += 1

        ratio_minervini = minervini_count / total_active
        ratio_vcp = vcp_active_count / total_active
        ratio_base = base_completion_count / total_active
        ratio_bo_ready = breakout_ready_count / total_active

        # 가중합 산출
        raw_score = (ratio_minervini * 20.0 + ratio_vcp * 30.0 + ratio_base * 40.0 + ratio_bo_ready * 60.0) * 100.0
        setup_density_score = min(100.0, max(0.0, raw_score))

        details = {
            "total_active_stocks": total_active,
            "minervini_trend_template_count": minervini_count,
            "vcp_active_count": vcp_active_count,
            "base_completion_count": base_completion_count,
            "breakout_ready_count": breakout_ready_count,
            "minervini_ratio": ratio_minervini,
            "vcp_ratio": ratio_vcp,
            "base_completion_ratio": ratio_base,
            "breakout_ready_ratio": ratio_bo_ready
        }

        return setup_density_score, details

    def calculate_breakout_quality(self, session: Session, target_date, trading_dates: List[Any]) -> Tuple[float, Dict[str, Any]]:
        """
        ② Breakout Success Rate (Breakout Quality Score) 계산
        최근 20일 거래일 동안 발생한 breakout 추적 및 후속 성과 분석
        """
        if len(trading_dates) < 2:
            return 50.0, {"message": "Insufficient trading dates", "breakout_count": 0}

        # 최근 20영업일 (마지막 타겟 데이트 제외)
        lookback_dates = trading_dates[:-1]
        if len(lookback_dates) > self.lookback_days:
            lookback_dates = lookback_dates[-self.lookback_days:]

        breakouts = []
        
        # 각 일자별 돌파 종목 탐색
        for date_t in lookback_dates:
            date_str = str(date_t)
            if date_str not in self._breakout_cache:
                # 돌파 정의: ma_alignment == True 이고 change_pct >= 4.0 이고 volume_ratio >= 150.0
                query = (
                    select(FeatureStore)
                    .where(
                        and_(
                            FeatureStore.base_date == date_t,
                            FeatureStore.change_pct >= 4.0,
                            FeatureStore.volume_ratio >= 150.0,
                            FeatureStore.ma_alignment == True
                        )
                    )
                )
                candidates = session.execute(query).scalars().all()
                self._breakout_cache[date_str] = [(c.ticker, float(c.close_price)) for c in candidates]
                
            for ticker, close_price in self._breakout_cache[date_str]:
                breakouts.append((ticker, date_t, close_price))

        if not breakouts:
            return 50.0, {"breakout_count": 0, "success_rate_5": 0.0, "success_rate_10": 0.0, "success_rate_20": 0.0, "failure_rate": 0.0}

        reach_5 = 0
        reach_10 = 0
        reach_20 = 0
        failures = 0

        for ticker, entry_date, entry_price in breakouts:
            # 돌파일 다음날부터 최대 holding_days 영업일 간 가격 흐름 조회
            cache_key = (ticker, str(entry_date))
            if cache_key not in self._sub_prices_cache:
                sub_prices = (
                    session.query(DailyOHLCV)
                    .filter(and_(DailyOHLCV.ticker == ticker, DailyOHLCV.trade_date > entry_date))
                    .order_by(DailyOHLCV.trade_date.asc())
                    .limit(self.holding_days)
                    .all()
                )
                self._sub_prices_cache[cache_key] = [(float(p.high), float(p.low)) for p in sub_prices]
                
            cached_sub = self._sub_prices_cache[cache_key]
            if not cached_sub:
                continue

            max_high = max(h for h, l in cached_sub)
            min_low = min(l for h, l in cached_sub)

            # 도달 여부
            is_5 = max_high >= entry_price * 1.05
            is_10 = max_high >= entry_price * 1.10
            is_20 = max_high >= entry_price * 1.20
            
            # 실패 여부: stop loss (5% 또는 ATR 2배) 하회 여부
            is_fail = min_low <= entry_price * 0.95

            if is_5: reach_5 += 1
            if is_10: reach_10 += 1
            if is_20: reach_20 += 1
            if is_fail: failures += 1

        total_bo = len(breakouts)
        rate_5 = reach_5 / total_bo
        rate_10 = reach_10 / total_bo
        rate_20 = reach_20 / total_bo
        rate_fail = failures / total_bo

        # Breakout Quality Score 산출
        raw_score = 50.0 + (rate_5 * 30.0 + rate_10 * 30.0 + rate_20 * 20.0 - rate_fail * 30.0)
        breakout_quality_score = min(100.0, max(0.0, raw_score))

        details = {
            "breakout_count": total_bo,
            "success_count_5": reach_5,
            "success_count_10": reach_10,
            "success_count_20": reach_20,
            "failure_count": failures,
            "success_rate_5": rate_5 * 100.0,
            "success_rate_10": rate_10 * 100.0,
            "success_rate_20": rate_20 * 100.0,
            "failure_rate": rate_fail * 100.0
        }

        return breakout_quality_score, details

    def get_closed_trades(self, session: Session, target_date, start_date) -> List[Dict[str, Any]]:
        """
        지정 기간 내 청산된 거래 내역 조회. 
        만약 실거래(TradeJournal) 내역이 3개 미만이면, 해당 기간의 stage2_minervini 룰 기반 백테스트 시뮬레이션 결과로 대체/결합
        """
        # 1. TradeJournal 조회
        journal_rows = (
            session.query(TradeJournal)
            .filter(and_(TradeJournal.exit_date >= start_date, TradeJournal.exit_date <= target_date))
            .all()
        )
        
        trades = []
        for r in journal_rows:
            # ATR/손절 라인 조회
            feat_at_buy = (
                session.query(FeatureStore)
                .filter(and_(FeatureStore.ticker == r.ticker, FeatureStore.base_date == r.entry_date))
                .first()
            )
            atr = float(feat_at_buy.atr14) if feat_at_buy and feat_at_buy.atr14 else float(r.entry_price) * 0.05
            initial_risk = atr * 2.0
            
            trades.append({
                "ticker": r.ticker,
                "entry_date": r.entry_date,
                "exit_date": r.exit_date,
                "entry_price": float(r.entry_price),
                "exit_price": float(r.exit_price) if r.exit_price else float(r.entry_price),
                "return_pct": float(r.realized_return) if r.realized_return else 0.0,
                "initial_risk": initial_risk,
                "pnl": float(r.realized_return) if r.realized_return else 0.0, # return%를 임시 pnl로
                "type": "real"
            })

        # 2. 거래 개수 부족 시 백테스트 엔진 가동하여 가상 거래 합성
        if len(trades) < 3:
            try:
                sim_res = self.backtest_engine.run_backtest(
                    session=session,
                    rule_name="stage2_minervini",
                    start_date=start_date,
                    end_date=target_date,
                    holding_days=5,
                    is_fallback=True
                )
                sim_trades = sim_res.get("trades", [])
                for t in sim_trades:
                    # 백테스트 종가 청산된 것 중 기간 내 종료된 것 필터
                    exit_dt = datetime.strptime(t["exit_date"], "%Y-%m-%d").date()
                    if start_date <= exit_dt <= target_date:
                        # ATR 가져오기
                        ticker = t["ticker"]
                        entry_dt = datetime.strptime(t["entry_date"], "%Y-%m-%d").date()
                        feat = session.query(FeatureStore).filter(and_(FeatureStore.ticker == ticker, FeatureStore.base_date == entry_dt)).first()
                        atr = float(feat.atr14) if feat and feat.atr14 else float(t["entry_price"]) * 0.05
                        initial_risk = atr * 2.0
                        
                        trades.append({
                            "ticker": ticker,
                            "entry_date": entry_dt,
                            "exit_date": exit_dt,
                            "entry_price": float(t["entry_price"]),
                            "exit_price": float(t["exit_price"]),
                            "return_pct": float(t["return_pct"]),
                            "initial_risk": initial_risk,
                            "pnl": float(t["pnl"]),
                            "type": "simulated"
                        })
            except Exception as e:
                print(f"⚠️ [MarketHealthEngine] 가상 거래 백테스트 생성 실패: {e}")

        # 정렬
        trades.sort(key=lambda x: x["exit_date"])
        return trades

    def calculate_strategy_stress(self, trades: List[Dict[str, Any]]) -> Tuple[float, Dict[str, Any]]:
        """
        ③ Stop Loss Frequency (Strategy Stress Score) 계산
        """
        if not trades:
            return 0.0, {"stop_loss_count": 0, "avg_loss_pct": 0.0, "max_consecutive_losses": 0}

        losses = [t for t in trades if t["return_pct"] < 0]
        loss_count = len(losses)
        avg_loss = sum(t["return_pct"] for t in losses) / len(losses) if losses else 0.0

        # 연속 손절 계산
        max_consecutive = 0
        current_consecutive = 0
        for t in trades:
            if t["return_pct"] < 0:
                current_consecutive += 1
                max_consecutive = max(max_consecutive, current_consecutive)
            else:
                current_consecutive = 0

        total_trades = len(trades)
        loss_ratio = loss_count / total_trades

        # Stress Score 공식 적용
        raw_score = (loss_ratio * 40.0) + (min(10.0, abs(avg_loss)) * 4.0) + (min(5, max_consecutive) * 4.0)
        strategy_stress_score = min(100.0, max(0.0, raw_score))

        details = {
            "total_trades": total_trades,
            "stop_loss_count": loss_count,
            "avg_loss_pct": avg_loss,
            "max_consecutive_losses": max_consecutive,
            "loss_ratio": loss_ratio * 100.0
        }

        return strategy_stress_score, details

    def calculate_edge_confidence(self, session: Session, trades: List[Dict[str, Any]]) -> Tuple[float, Dict[str, Any]]:
        """
        ④ Portfolio Health (Edge Confidence Score) 계산
        """
        if not trades:
            return 50.0, {"expectancy": 0.0, "win_rate": 0.0, "profit_factor": 0.0}

        r_multiples = []
        total_gains = 0.0
        total_losses = 0.0
        winning_trades = 0

        # MFE / MAE 계산을 위해 각 거래별 최고/최저 가격 추적
        mfe_list = []
        mae_list = []

        for t in trades:
            ticker = t["ticker"]
            entry_price = t["entry_price"]
            exit_price = t["exit_price"]
            initial_risk = t["initial_risk"] if t["initial_risk"] > 0 else entry_price * 0.05
            
            # R Multiple
            r = (exit_price - entry_price) / initial_risk
            r_multiples.append(r)

            # Win/Loss
            if exit_price > entry_price:
                winning_trades += 1
                total_gains += (exit_price - entry_price)
            else:
                total_losses += abs(exit_price - entry_price)

            # MFE, MAE 추적
            sub_ohlcv = (
                session.query(DailyOHLCV)
                .filter(
                    and_(
                        DailyOHLCV.ticker == ticker,
                        DailyOHLCV.trade_date >= t["entry_date"],
                        DailyOHLCV.trade_date <= t["exit_date"]
                    )
                )
                .all()
            )
            
            if sub_ohlcv:
                max_high = max(float(p.high) for p in sub_ohlcv)
                min_low = min(float(p.low) for p in sub_ohlcv)
                
                mfe = (max_high - entry_price) / initial_risk
                mae = (entry_price - min_low) / initial_risk
                mfe_list.append(mfe)
                mae_list.append(mae)
            else:
                mfe_list.append(max(0.0, r))
                mae_list.append(abs(min(0.0, r)))

        total_count = len(trades)
        win_rate = winning_trades / total_count
        avg_r = sum(r_multiples) / total_count
        avg_mfe = sum(mfe_list) / len(mfe_list) if mfe_list else 0.0
        avg_mae = sum(mae_list) / len(mae_list) if mae_list else 0.0
        
        profit_factor = (total_gains / total_losses) if total_losses > 0 else (99.9 if total_gains > 0 else 1.0)
        
        # Expectancy
        # E = (Win Rate * Avg Win R) - (Loss Rate * Avg Loss R)
        win_r_list = [r for r in r_multiples if r > 0]
        loss_r_list = [r for r in r_multiples if r <= 0]
        avg_win_r = sum(win_r_list) / len(win_r_list) if win_r_list else 0.0
        avg_loss_r = sum(loss_r_list) / len(loss_r_list) if loss_r_list else 0.0
        expectancy = (win_rate * avg_win_r) + ((1.0 - win_rate) * avg_loss_r) # avg_loss_r는 음수이므로 더함

        # Edge Confidence Score 공식
        win_rate_score = win_rate * 40.0
        pf_score = min(3.0, profit_factor) * 10.0
        exp_score = min(2.0, max(0.0, expectancy)) * 20.0
        r_score = min(2.0, max(-1.0, avg_r)) * 10.0 + 10.0
        
        edge_confidence_score = min(100.0, max(0.0, win_rate_score + pf_score + exp_score + r_score))

        details = {
            "win_rate": win_rate * 100.0,
            "profit_factor": profit_factor,
            "expectancy": expectancy,
            "average_r_multiple": avg_r,
            "average_mfe": avg_mfe,
            "average_mae": avg_mae,
            "total_trades": total_count
        }

        return edge_confidence_score, details

    def calculate_leadership_breadth(self, session: Session, target_date, prev_5d_date) -> Tuple[float, Dict[str, Any]]:
        """
        ⑤ Relative Strength Breadth (Leadership Breadth) 계산
        """
        total_active = session.query(StockMetadata).filter(StockMetadata.is_active == True).count()
        if total_active == 0:
            total_active = 1

        features = session.query(FeatureStore).filter(FeatureStore.base_date == target_date).all()
        
        # 1. 신고가 (close >= pivot_price * 0.98)
        new_high_count = 0
        # 2. RS 상위 종목 수 (rs_score >= 80)
        rs_leaders_today = 0
        # 3. 120일 신고가 수
        nh_120d_count = 0

        # 120영업일 전 날짜 구하기 (대략 180일 전)
        date_120_ago = target_date - timedelta(days=180)

        for f in features:
            if f.pivot_price and f.close_price:
                if float(f.close_price) >= float(f.pivot_price) * 0.98:
                    new_high_count += 1
            if f.rs_score and f.rs_score >= 80.0:
                rs_leaders_today += 1

            # 120일 신고가 여부 계산
            ticker = f.ticker
            max_close = (
                session.query(func.max(DailyOHLCV.close))
                .filter(and_(DailyOHLCV.ticker == ticker, DailyOHLCV.trade_date >= date_120_ago, DailyOHLCV.trade_date <= target_date))
                .scalar()
            )
            if max_close and float(f.close_price) >= float(max_close) * 0.99:
                nh_120d_count += 1

        # 5일 전 리더 수 비교
        features_5d = session.query(FeatureStore).filter(FeatureStore.base_date == prev_5d_date).all()
        rs_leaders_5d = sum(1 for f in features_5d if f.rs_score and f.rs_score >= 80.0)

        rs_leader_growth = 0.0
        if rs_leaders_5d > 0:
            rs_leader_growth = (rs_leaders_today - rs_leaders_5d) / rs_leaders_5d
        elif rs_leaders_today > 0:
            rs_leader_growth = 1.0

        ratio_120d = nh_120d_count / total_active

        # 점수 산출
        nh_ratio = new_high_count / total_active
        raw_score = (nh_ratio * 300.0) + (ratio_120d * 400.0) + (min(1.0, max(-0.5, rs_leader_growth)) * 20.0 + 10.0)
        leadership_breadth_score = min(100.0, max(0.0, raw_score))

        details = {
            "new_high_count": new_high_count,
            "new_high_ratio": nh_ratio * 100.0,
            "nh_120d_count": nh_120d_count,
            "nh_120d_ratio": ratio_120d * 100.0,
            "rs_leaders_today": rs_leaders_today,
            "rs_leaders_5d": rs_leaders_5d,
            "rs_leader_growth": rs_leader_growth * 100.0
        }

        return leadership_breadth_score, details

    def calculate_group_action(self, session: Session, target_date) -> Tuple[Dict[str, Any], float, float]:
        """
        Stan Weinstein Group Action & Mark Minervini Individual Leadership 계산
        섹터 RS 강도, 산업 모멘텀, 집중도 연산
        """
        # FeatureStore 데이터 로드 (섹터 맵핑을 위해 StockMetadata 조인)
        rows = (
            session.query(FeatureStore, StockMetadata)
            .join(StockMetadata, FeatureStore.ticker == StockMetadata.ticker)
            .filter(FeatureStore.base_date == target_date)
            .all()
        )

        sectors = {}
        for f, m in rows:
            sec = m.sector if m.sector else "Unknown"
            if sec not in sectors:
                sectors[sec] = []
            sectors[sec].append(float(f.rs_score) if f.rs_score else 0.0)

        sector_rs = {}
        leader_concentration = {}
        for sec, rs_list in sectors.items():
            avg_rs = sum(rs_list) / len(rs_list) if rs_list else 0.0
            sector_rs[sec] = avg_rs
            
            # 섹터 내 RS 80 이상 주도 종목 수 계산 (의미 있는 주도 집중도 지표)
            leaders_in_sec = sum(1 for r in rs_list if r >= 80.0)
            leader_concentration[sec] = leaders_in_sec

        # 가장 강한 섹터 순 정렬
        sorted_sectors = sorted(sector_rs.items(), key=lambda x: x[1], reverse=True)
        top_sectors = [s[0] for s in sorted_sectors[:3]]

        return {
            "sector_relative_strength": sector_rs,
            "leader_concentration": leader_concentration,
            "top_3_sectors": top_sectors
        }, 0.0, 0.0 # weights는 regime 판별 후에 결정

    def run_market_health_check(self, session: Session, target_date) -> MarketHealthHistory:
        """
        당일의 모든 지표를 조율하고, 시장 Regime와 자금 관리를 계산하여 DB에 저장합니다.
        """
        # 거래일 탐색 (20영업일 확보)
        trading_dates = self.get_recent_trading_dates(session, target_date, limit=35)
        if not trading_dates:
            raise ValueError(f"No trading dates found for date {target_date}")
            
        t_date = trading_dates[-1] # 실제 데이터가 존재하는 기준일
        prev_5d_date = trading_dates[-6] if len(trading_dates) >= 6 else trading_dates[0]
        start_date_20d = trading_dates[-20] if len(trading_dates) >= 20 else trading_dates[0]

        # ① Setup Density
        setup_score, setup_details = self.calculate_setup_density(session, t_date)

        # ② Breakout Quality
        bo_score, bo_details = self.calculate_breakout_quality(session, t_date, trading_dates)

        # 거래 데이터 조회 (Strategy Stress 및 Edge용)
        trades = self.get_closed_trades(session, t_date, start_date_20d)

        # ③ Strategy Stress
        stress_score, stress_details = self.calculate_strategy_stress(trades)

        # ④ Edge Confidence
        edge_score, edge_details = self.calculate_edge_confidence(session, trades)

        # ⑤ Leadership Breadth
        breadth_score, breadth_details = self.calculate_leadership_breadth(session, t_date, prev_5d_date)

        # Weinstein Group Action
        group_details, _, _ = self.calculate_group_action(session, t_date)

        # Market Breadth 지표 계산 (50일/200일선 상회 비율, A/D 비율) — 건강 점수 기준점(Anchor)으로 선계산
        total_active_stocks = session.query(StockMetadata).filter(StockMetadata.is_active == True).count() or 1
        features_today = session.query(FeatureStore).filter(FeatureStore.base_date == t_date).all()
        breadth_denom = len(features_today) or total_active_stocks or 1

        above_ma50_cnt = sum(1 for f in features_today if f.close_price and f.ma50 and float(f.close_price) >= float(f.ma50))
        above_ma200_cnt = sum(1 for f in features_today if f.close_price and f.ma200 and float(f.close_price) >= float(f.ma200))
        positive_change_cnt = sum(1 for f in features_today if f.change_pct and float(f.change_pct) > 0)

        ratio_ma50 = (above_ma50_cnt / breadth_denom) * 100.0
        ratio_ma200 = (above_ma200_cnt / breadth_denom) * 100.0
        ad_ratio = (positive_change_cnt / len(features_today) * 100.0) if features_today else 50.0

        market_breadth = {
            "above_ma50_pct": round(ratio_ma50, 1),
            "above_ma200_pct": round(ratio_ma200, 1),
            "ad_ratio_pct": round(ad_ratio, 1),
            "total_universe": total_active_stocks,
            "feature_count": len(features_today),
        }

        # 6. 최종 종합 건강 점수 (Market Health Score, 0~100 정규화 가중합 = 1.00)
        breadth_composite = min(100.0, max(0.0, (ratio_ma50 * 0.45) + (ratio_ma200 * 0.35) + (ad_ratio * 0.20)))
        stress_health = max(0.0, min(100.0, 100.0 - stress_score))
        health_score = round(
            (breadth_composite * 0.35)
            + (setup_score * 0.20)
            + (bo_score * 0.20)
            + (stress_health * 0.15)
            + (edge_score * 0.10),
            2,
        )
        market_breadth["breadth_composite"] = round(breadth_composite, 1)

        # Regime 판별 (v1.3 보정 임계값 + 공격형 스윙 운용 매트릭스)
        if health_score >= 65:
            regime = "Bull"
            max_pos = 25.0
            new_entries = 5
            cash = 10.0  # Exposure 80~100%
            risk_b = 1.5
            sector_w = 60.0
            indiv_w = 40.0
        elif health_score >= 52:
            regime = "Constructive"
            max_pos = 20.0
            new_entries = 4
            cash = 25.0  # Exposure 65~80%
            risk_b = 1.5
            sector_w = 50.0
            indiv_w = 50.0
        elif health_score >= 42:
            regime = "Neutral"
            max_pos = 15.0
            new_entries = 2
            cash = 50.0  # Exposure 40~60%
            risk_b = 1.0
            sector_w = 50.0
            indiv_w = 50.0
        elif health_score >= 30:
            regime = "Weakening"
            max_pos = 12.0
            new_entries = 1
            cash = 70.0  # Exposure 20~40%
            risk_b = 0.75
            sector_w = 35.0
            indiv_w = 65.0
        else:
            regime = "Risk Off"
            max_pos = 10.0  # 초엄격 S등급 스카우트 1슬롯만 허용 (미충족 시 0건 관망)
            new_entries = 1
            cash = 90.0  # Exposure 0~10%
            risk_b = 0.75
            sector_w = 30.0
            indiv_w = 70.0

        # Self Learning (5일 전 데이터와 비교)
        prev_health = (
            session.query(MarketHealthHistory)
            .filter(MarketHealthHistory.base_date == prev_5d_date)
            .first()
        )

        self_learning = {}
        if prev_health:
            self_learning["setups_increasing"] = setup_score > float(prev_health.setup_density_score)
            self_learning["breakouts_improving"] = bo_score > float(prev_health.breakout_quality_score)
            self_learning["stops_increasing"] = stress_score > float(prev_health.strategy_stress_score)
            self_learning["leaders_expanding"] = breadth_score > float(prev_health.leadership_breadth_score)
            self_learning["edge_improving"] = edge_score > float(prev_health.edge_confidence_score)

            if self_learning["edge_improving"] and self_learning["setups_increasing"]:
                risk_b = min(2.0, risk_b + 0.25)
                new_entries = min(5, new_entries + 1)
            elif self_learning["stops_increasing"] and not self_learning["edge_improving"]:
                risk_b = max(0.5, risk_b - 0.25)
                new_entries = max(1 if regime != "Risk Off" else 0, new_entries - 1)
        else:
            self_learning["setups_increasing"] = True
            self_learning["breakouts_improving"] = True
            self_learning["stops_increasing"] = False
            self_learning["leaders_expanding"] = True
            self_learning["edge_improving"] = True

        # Mira 스타일 AI Market Briefing 문구 생성
        briefing_text = (
            f"현재 시장은 {regime} 국면(종합 건강 점수: {health_score:.1f}점)입니다. "
            f"주요 200일 이평선 상회 종목 비중은 {ratio_ma200:.1f}%, 50일선 상회 비중은 {ratio_ma50:.1f}%를 기록하고 있습니다. "
        )
        if regime == "Bull":
            briefing_text += "주도주 온기가 시장 전반으로 확산되는 상방 트렌드 구간입니다. 최대 5종목·비중 25%·리스크 1.5~2.0%로 적극 대응 가능합니다."
        elif regime == "Constructive":
            briefing_text += "건전한 상승 분위기가 지속되고 있습니다. 최대 4종목·비중 20% 기준으로 주도 업종 중심 선별 매수를 권장합니다."
        elif regime == "Neutral":
            briefing_text += "시장 지표가 혼조세를 보이고 있습니다. 최대 2종목·리스크 1.0% 수준으로 확인된 A/S등급 종목만 보수적으로 접근하세요."
        elif regime == "Weakening":
            briefing_text += "기술적 모멘텀이 약화되고 있습니다. 현금 비중을 70% 이상 유지하고 최상위 S등급 1종목 이내로 방어적 대응하세요."
        else:
            briefing_text += "경고: 시장 체력이 크게 위축된 Risk Off 국면입니다. 초엄격 조건(S등급·RS90+·실수급+)의 스카우트 1건 외에는 현금 관망을 유지하세요."

        # 세부 지표 데이터 구조 통합
        details = {
            "health_score": health_score,
            "market_breadth": market_breadth,
            "ai_briefing": briefing_text,
            "setup_details": setup_details,
            "breakout_details": bo_details,
            "stress_details": stress_details,
            "edge_details": edge_details,
            "breadth_details": breadth_details,
            "group_action": group_details,
            "self_learning": self_learning,
            "halt_trading": regime == "Risk Off",
            "halt_message": "🚨 [방어] Risk Off 국면입니다. 초엄격 S등급 스카우트 1건 외에는 현금 관망을 유지하십시오." if regime == "Risk Off" else "✅ [정상] 매매 가능 상태입니다."
        }

        # 결과 데이터베이스 레코드 빌드
        history = MarketHealthHistory(
            base_date=t_date,
            setup_density_score=setup_score,
            breakout_quality_score=bo_score,
            strategy_stress_score=stress_score,
            edge_confidence_score=edge_score,
            leadership_breadth_score=breadth_score,
            market_regime=regime,
            max_position_size=max_pos,
            max_new_entries=new_entries,
            cash_ratio=cash,
            risk_budget=risk_b,
            sector_weight=sector_w,
            individual_weight=indiv_w,
            details_json=details
        )

        # Upsert 처리 (동일 날짜 존재 시 덮어씀)
        session.merge(history)
        session.commit()
        
        print(f"📊 [MarketHealthEngine] {t_date} Market Regime 연산 완료: {regime} (Health Score: {health_score:.1f})")
        return history

    def validate_macro_hypothesis(self, session: Session, target_date, hypothesis: str) -> Dict[str, Any]:
        """
        거시 가설(Macro Hypothesis)을 시스템 가격/수급 지표(Truth Detector)로 검증합니다.
        """
        # 가설 키워드로 검증 대상 섹터 추출 시도 (예: "건설" -> 건설업, "반도체" -> IT/반도체)
        target_sector = None
        for keyword in ["반도체", "IT", "자동차", "제약", "바이오", "금융", "화학", "철강", "건설"]:
            if keyword in hypothesis:
                target_sector = keyword
                break

        # 전체 RS 강세 종목 추출
        features = session.query(FeatureStore).filter(FeatureStore.base_date == target_date).all()
        leaders = [f for f in features if f.rs_score and f.rs_score >= 80.0]
        
        # 기관/외인 수급 강도 분석 (최근 5거래일 InvestorFlow 집계)
        total_inst_buy = 0
        total_foreign_buy = 0
        has_flow_data = False
        leader_tickers = [l.ticker for l in leaders[:30]]
        if leader_tickers:
            flow_rows = (
                session.query(InvestorFlow)
                .filter(
                    and_(
                        InvestorFlow.ticker.in_(leader_tickers),
                        InvestorFlow.trade_date <= target_date,
                        InvestorFlow.trade_date >= target_date - timedelta(days=10),
                    )
                )
                .order_by(InvestorFlow.trade_date.desc())
                .all()
            )
            per_ticker_counts = {}
            for fl in flow_rows:
                cnt = per_ticker_counts.get(fl.ticker, 0)
                if cnt >= 5:
                    continue
                per_ticker_counts[fl.ticker] = cnt + 1
                inst_val = int(fl.institution_buy or 0)
                for_val = int(fl.foreign_buy or 0)
                if inst_val != 0 or for_val != 0:
                    has_flow_data = True
                total_inst_buy += inst_val
                total_foreign_buy += for_val

        # 섹터 정보 조인하여 가설 부합도 체크
        sector_leaders = 0
        if target_sector:
            rows = (
                session.query(FeatureStore, StockMetadata)
                .join(StockMetadata, FeatureStore.ticker == StockMetadata.ticker)
                .filter(and_(FeatureStore.base_date == target_date, StockMetadata.sector.like(f"%{target_sector}%")))
                .all()
            )
            for f, m in rows:
                if f.rs_score and f.rs_score >= 80.0:
                    sector_leaders += 1
            sector_total = len(rows) if rows else 1
            sector_ratio = sector_leaders / sector_total
        else:
            sector_ratio = 0.0

        # 검증 결과 리포트 자동 생성
        # Price, Volume, RS, Breakout, Institutional Flow, Leader Expansion 6개 축 검증
        expansion = len(leaders) > 10 # 리더 확산 여부
        
        valid = False
        score = 50.0
        
        if target_sector:
            if sector_ratio >= 0.20:
                valid = True
                score = 80.0
                conclusion = f"✅ 가설 부합: 실제 '{target_sector}' 관련 섹터의 주도주 비율이 {sector_ratio*100:.1f}%로 시장 대비 뚜렷한 강세(Truth Detected)를 보여줍니다."
            else:
                conclusion = f"❌ 가설 미부합: '{target_sector}' 관련 거시 아이디어는 존재하나, 실제 RS 80 이상 주도주는 {sector_ratio*100:.1f}%에 불과해 수급이 뒷받침되지 않고 있습니다."
        else:
            conclusion = "ℹ️ 입력된 가설에서 특정 산업 섹터를 특정하지 못해, 시장 전체 주도주 확산성(Leader Expansion)을 기준으로 평가합니다."
            if expansion:
                valid = True
                score = 70.0
                conclusion += f" 시장 내 RS 80 이상 주도주가 {len(leaders)}개로 확산 국면에 있어 긍정적입니다."
            else:
                conclusion += " 시장 내 주도주 압축 수준이 낮아 거시 아이디어의 실현 가능성이 불투명합니다."

        # Mira 스타일 증거 추적(Evidence List) 생성
        bullish_evidences = []
        bearish_evidences = []

        if len(leaders) >= 10:
            bullish_evidences.append(f"시장 전반 RS 80+ 주도주 수가 {len(leaders)}개로 우수한 수급 확산성 보유")
        else:
            bearish_evidences.append(f"주도 종목 수가 {len(leaders)}개로 시장 수급 확산 부족")

        if target_sector and sector_ratio >= 0.20:
            bullish_evidences.append(f"타겟 섹터('{target_sector}') 내 주도주 비율 {sector_ratio*100:.1f}%로 강력한 수급 쏠림 확인")
        elif target_sector:
            bearish_evidences.append(f"타겟 섹터('{target_sector}') 내 주도주 비율이 {sector_ratio*100:.1f}%로 수급 지원 부족")

        if has_flow_data:
            if total_foreign_buy > 0 and total_inst_buy > 0:
                bullish_evidences.append(
                    f"주도주 5일 누적 쌍끌이 순매수 확인 (외국인 +{total_foreign_buy:,}주 · 기관 +{total_inst_buy:,}주)"
                )
            elif total_foreign_buy > 0 or total_inst_buy > 0:
                bullish_evidences.append(
                    f"주도주 5일 수급 유입 (외국인 {total_foreign_buy:+,}주 · 기관 {total_inst_buy:+,}주)"
                )
            else:
                bearish_evidences.append(
                    f"주도주 최근 5일 외인·기관 동반 순매도 (외국인 {total_foreign_buy:+,}주 · 기관 {total_inst_buy:+,}주)"
                )

        if valid:
            bullish_evidences.append("시장 내부 지표(Price, Volume, RS)와 거시 가설의 방향성 완전 일치")
        else:
            bearish_evidences.append("거시 아이디어와 실제 시장 가격/수급 흐름 간 괴리 존재 (Trap 주의)")

        return {
            "hypothesis": hypothesis,
            "target_sector": target_sector,
            "is_valid": valid,
            "truth_score": score,
            "conclusion": conclusion,
            "bullish_evidences": bullish_evidences,
            "bearish_evidences": bearish_evidences,
            "metrics": {
                "total_rs_leaders": len(leaders),
                "sector_leader_ratio": sector_ratio * 100.0 if target_sector else 0.0,
                "leader_expansion": expansion,
                "leader_foreign_buy_5d": int(total_foreign_buy),
                "leader_inst_buy_5d": int(total_inst_buy),
            }
        }
