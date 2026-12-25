"""
Unified Decision Engine (v1.3)
"Simple 5-Minute Action Front-End + Hardened Multi-Factor Back-End"

Pipeline:
- Stage 0: Data freshness check + Recalibrated MarketHealthEngine regime + Portfolio & Drawdown Brake
- Stage 1: Liquidity/Overheat Veto + Continuous Trend Funnel (2,600+ -> top 40)
- Stage 2: On-demand parallel Naver flow sync for top 40 + 4-Axis 100pt Scoring (Trend 35 / Flow 30 / Sector 15 / Setup 20)
- Stage 3: Regime caps + Risk Off Scout gate + Sector 3-slot / 3.5% open-risk cap + Rust position sizing
- Stage 4: Plain-Korean 3-line reasons & 1-line caution
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import and_, desc, func
from sqlalchemy.orm import Session

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.models.feature import FeatureStore
from app.models.stock import DailyOHLCV, InvestorFlow, StockMetadata
from app.pipeline.collector import Collector
from app.portfolio.engine import PortfolioEngine
from app.portfolio.market_health_engine import MarketHealthEngine, apply_bear_market_regime_cap
from app.services.chart_service import _is_real_flow_row, _upsert_rows
from app.services.portfolio_tracker import get_portfolio_overview

EXCLUDED_NAME_KEYWORDS = ("스팩", "SPAC", "ETF", "ETN", "리츠", "REIT", "인버스", "레버리지")
MIN_AVG_VALUE_20D = 3_000_000_000.0  # 30억 원
MAX_DISPARITY_20D = 18.0             # 추격매수 과열 Veto
MAX_RETURN_5D = 25.0                 # 단기 급등 과열 Veto
MAX_SECTOR_POSITIONS = 3
MAX_SECTOR_OPEN_RISK_PCT = 3.5

REGIME_CONFIG = {
    "Bull": {
        "max_slots": 5,
        "max_weight_pct": 25.0,
        "base_risk_pct": 1.5,
        "min_score": 70.0,
        "traffic_light": "green",
        "label": "적극 매수",
        "headline": "상승 확산 구간 — 주도주 중심 적극 대응 가능",
        "guidance": "최대 5종목 · 비중 25% · 기본 리스크 1.5% (S등급 2.0%)",
    },
    "Constructive": {
        "max_slots": 4,
        "max_weight_pct": 20.0,
        "base_risk_pct": 1.5,
        "min_score": 72.0,
        "traffic_light": "green",
        "label": "선별 매수",
        "headline": "건전한 추세 구간 — 상위 주도 업종 선별 매수",
        "guidance": "최대 4종목 · 비중 20% · 기본 리스크 1.5%",
    },
    "Neutral": {
        "max_slots": 2,
        "max_weight_pct": 15.0,
        "base_risk_pct": 1.0,
        "min_score": 76.0,
        "traffic_light": "yellow",
        "label": "보수적 선별",
        "headline": "혼조 구간 — 최상위 확인 종목만 소수 진입",
        "guidance": "최대 2종목 · 비중 15% · 리스크 1.0%",
    },
    "Weakening": {
        "max_slots": 1,
        "max_weight_pct": 12.0,
        "base_risk_pct": 0.75,
        "min_score": 80.0,
        "traffic_light": "orange",
        "label": "축소 · 방어",
        "headline": "약화 구간 — 현금 비중 확대 및 S등급 1종목 제한",
        "guidance": "최대 1종목 · 비중 12% · 리스크 0.75%",
    },
    "Risk Off": {
        "max_slots": 1,
        "max_weight_pct": 10.0,
        "base_risk_pct": 0.75,
        "min_score": 82.0,
        "traffic_light": "red",
        "label": "관망 · 스카우트",
        "headline": "위축 구간 — 초엄격 S등급 1건 외 현금 관망",
        "guidance": "S등급·RS90+·실수급+·이격≤10%·손절≤6% 충족 시만 1건(10%)",
    },
}


def _get_latest_full_feature_date(
    db: Session,
    target_date: Optional[date] = None,
    min_stocks: int = 500,
) -> Optional[date]:
    q_full = db.query(FeatureStore.base_date)
    if target_date is not None:
        q_full = q_full.filter(FeatureStore.base_date <= target_date)
    full_date = (
        q_full.group_by(FeatureStore.base_date)
        .having(func.count(FeatureStore.ticker) >= min_stocks)
        .order_by(desc(FeatureStore.base_date))
        .limit(1)
        .scalar()
    )
    if full_date is not None:
        return full_date
    q_any = db.query(func.max(FeatureStore.base_date))
    if target_date is not None:
        q_any = q_any.filter(FeatureStore.base_date <= target_date)
    return q_any.scalar()


def get_data_freshness(db: Session) -> Dict[str, Any]:
    ohlcv_latest = (
        db.query(DailyOHLCV.trade_date)
        .group_by(DailyOHLCV.trade_date)
        .having(func.count(DailyOHLCV.ticker) >= 500)
        .order_by(desc(DailyOHLCV.trade_date))
        .limit(1)
        .scalar()
    ) or db.query(func.max(DailyOHLCV.trade_date)).scalar()
    feature_latest = _get_latest_full_feature_date(db)
    lag_days = 0
    is_stale = False
    if ohlcv_latest and feature_latest:
        lag_days = (ohlcv_latest - feature_latest).days
        is_stale = ohlcv_latest > feature_latest
    return {
        "ohlcv_latest_date": ohlcv_latest.isoformat() if ohlcv_latest else None,
        "feature_latest_date": feature_latest.isoformat() if feature_latest else None,
        "is_feature_stale": is_stale,
        "lag_days": max(0, lag_days),
    }


def _evaluate_sector_cap(
    sector_open_risk_pct: float,
    sector_count: int,
    proposed_risk_pct: float,
) -> Dict[str, Any]:
    if HAS_RUST_CORE:
        return dict(
            aios_core.evaluate_sector_risk_cap(
                float(sector_open_risk_pct),
                int(sector_count),
                float(proposed_risk_pct),
                MAX_SECTOR_POSITIONS,
                MAX_SECTOR_OPEN_RISK_PCT,
            )
        )
    if sector_count >= MAX_SECTOR_POSITIONS:
        return {"allowed": False, "allowed_risk_pct": 0.0, "remaining_risk_pct": 0.0, "reason": "position_cap"}
    rem = max(0.0, MAX_SECTOR_OPEN_RISK_PCT - sector_open_risk_pct)
    if rem < 0.25 or proposed_risk_pct <= 0:
        return {"allowed": False, "allowed_risk_pct": 0.0, "remaining_risk_pct": round(rem, 2), "reason": "risk_cap"}
    return {
        "allowed": True,
        "allowed_risk_pct": min(proposed_risk_pct, rem),
        "remaining_risk_pct": round(rem, 2),
        "reason": "ok",
    }


def _is_excluded_name(name: str) -> bool:
    upper = (name or "").upper()
    return any(k in upper for k in EXCLUDED_NAME_KEYWORDS)


def _sync_missing_flows_parallel(db: Session, tickers: List[str], effective_date: date) -> Dict[str, List[InvestorFlow]]:
    start_dt = effective_date - timedelta(days=45)
    existing = (
        db.query(InvestorFlow)
        .filter(
            and_(
                InvestorFlow.ticker.in_(tickers),
                InvestorFlow.trade_date >= start_dt,
                InvestorFlow.trade_date <= effective_date,
            )
        )
        .order_by(InvestorFlow.trade_date.asc())
        .all()
    )
    flow_by_ticker: Dict[str, List[InvestorFlow]] = {t: [] for t in tickers}
    for row in existing:
        flow_by_ticker.setdefault(row.ticker, []).append(row)

    missing_tickers = []
    for t in tickers:
        rows = flow_by_ticker.get(t, [])
        real_cnt = sum(1 for r in rows if _is_real_flow_row(r))
        if real_cnt < 10:
            missing_tickers.append(t)

    if missing_tickers:
        collector = Collector()
        start_str = start_dt.isoformat()
        end_str = effective_date.isoformat()
        fetched_records: List[Dict[str, Any]] = []

        def _fetch_one(tkr: str) -> List[Dict[str, Any]]:
            try:
                df = collector.fetch_investor_flow(tkr, start_str, end_str, max_pages=2)
                if df is not None and not df.empty:
                    return df.where(pd.notnull(df), None).to_dict(orient="records")
            except Exception:
                pass
            return []

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(_fetch_one, t): t for t in missing_tickers}
            for fut in as_completed(futures):
                recs = fut.result()
                if recs:
                    fetched_records.extend(recs)

        if fetched_records:
            _upsert_rows(db, InvestorFlow, fetched_records, ["ticker", "trade_date"])
            refreshed = (
                db.query(InvestorFlow)
                .filter(
                    and_(
                        InvestorFlow.ticker.in_(missing_tickers),
                        InvestorFlow.trade_date >= start_dt,
                        InvestorFlow.trade_date <= effective_date,
                    )
                )
                .order_by(InvestorFlow.trade_date.asc())
                .all()
            )
            for t in missing_tickers:
                flow_by_ticker[t] = []
            for row in refreshed:
                flow_by_ticker.setdefault(row.ticker, []).append(row)

    return flow_by_ticker


def _score_candidate(
    feat: FeatureStore,
    meta: Optional[StockMetadata],
    avg_val_20d: float,
    ret_5d: float,
    sector_pct_rank: float,
    flow_rows: List[InvestorFlow],
) -> Dict[str, Any]:
    close = float(feat.close_price or 0.0)
    ma20 = float(feat.ma20 or close)
    ma50 = float(feat.ma50 or close)
    rs = float(feat.rs_score or 0.0)
    trend_score = float(feat.trend_score or 0.0)
    vcp_score = float(feat.vcp_score or 0.0)
    pivot_price = float(feat.pivot_price or 0.0)
    atr14 = float(feat.atr14 or close * 0.04)
    atr_pct = (atr14 / close * 100.0) if close > 0 else 4.0
    disparity_20d = ((close - ma20) / ma20 * 100.0) if ma20 > 0 else 0.0

    # 1. Trend & Structure (0..35)
    t_pts = min(14.0, (trend_score / 10.0) * 14.0)
    rs_pts = min(12.0, (rs / 100.0) * 12.0)
    pivot_bonus = 0.0
    if pivot_price > 0:
        piv_gap = ((close - pivot_price) / pivot_price) * 100.0
        if -3.0 <= piv_gap <= 5.0:
            pivot_bonus = 4.5
        elif -6.0 <= piv_gap < -3.0:
            pivot_bonus = 3.0
        elif 5.0 < piv_gap <= 10.0:
            pivot_bonus = 1.5
    vcp_pts = min(4.5, (vcp_score / 100.0) * 4.5)
    trend_axis = round(min(35.0, t_pts + rs_pts + vcp_pts + pivot_bonus), 1)

    # 2. Supply & Demand (0..30)
    real_rows = [r for r in flow_rows if _is_real_flow_row(r)]
    flow_unverified = len(real_rows) < 5
    retail_crowding = False
    dual_buy_days_20d = 0
    f5_val = i5_val = p5_val = 0.0
    f20_val = i20_val = p20_val = 0.0
    hold_delta = 0.0

    if flow_unverified:
        flow_axis = 15.0
    else:
        sub20 = real_rows[-20:]
        sub5 = real_rows[-5:]
        f20 = sum(int(r.foreign_buy or 0) for r in sub20)
        i20 = sum(int(r.institution_buy or 0) for r in sub20)
        p20 = sum(int(r.individual_buy or 0) for r in sub20)
        f5 = sum(int(r.foreign_buy or 0) for r in sub5)
        i5 = sum(int(r.institution_buy or 0) for r in sub5)
        p5 = sum(int(r.individual_buy or 0) for r in sub5)

        f20_val = f20 * close
        i20_val = i20 * close
        p20_val = p20 * close
        f5_val = f5 * close
        i5_val = i5 * close
        p5_val = p5 * close
        dual_buy_days_20d = sum(1 for r in sub20 if int(r.foreign_buy or 0) > 0 and int(r.institution_buy or 0) > 0)

        ratios = [float(r.foreign_hold_ratio) for r in sub20 if r.foreign_hold_ratio is not None]
        if len(ratios) >= 2:
            hold_delta = ratios[-1] - ratios[0]

        denom = max(avg_val_20d, 1.0)
        major_ratio_5 = (f5_val + i5_val) / (denom * 5.0)
        major_ratio_20 = (f20_val + i20_val) / (denom * 20.0)

        raw_flow = 15.0
        raw_flow += max(-10.0, min(10.0, major_ratio_20 * 120.0))
        raw_flow += max(-6.0, min(6.0, major_ratio_5 * 80.0))
        raw_flow += min(6.0, dual_buy_days_20d * 1.0)
        raw_flow += max(-3.0, min(3.0, hold_delta * 3.0))

        # Retail crowding penalty when smart money exits while retail absorbs
        if (f5 < 0 and i5 < 0 and p5 > 0) or (f20 < 0 and i20 < 0 and p20 > 0):
            retail_crowding = True
            raw_flow -= 15.0

        flow_axis = round(max(0.0, min(30.0, raw_flow)), 1)

    # 3. Sector Leadership (0..15)
    sector_axis = round(max(0.0, min(15.0, sector_pct_rank * 15.0)), 1)

    # 4. Risk/Reward Setup (0..20)
    disp_pts = 8.0 if 0.0 <= disparity_20d <= 8.0 else (5.0 if -2.0 <= disparity_20d <= 12.0 else 2.0)
    vol_pts = 6.0 if atr_pct <= 4.5 else (4.0 if atr_pct <= 6.5 else 1.5)
    dryup_pts = 6.0 if bool(feat.volume_dryup) else 3.0
    setup_axis = round(min(20.0, disp_pts + vol_pts + dryup_pts), 1)

    total_score = round(trend_axis + flow_axis + sector_axis + setup_axis, 1)

    if total_score >= 80.0 and not flow_unverified and not retail_crowding:
        grade = "S"
    elif total_score >= 70.0 and not flow_unverified:
        grade = "A"
    elif total_score >= 60.0:
        grade = "B"
    else:
        grade = "C"

    sector_name = ((meta.sector if meta else "") or "기타").strip() or "기타"
    reasons: List[str] = []
    if trend_score >= 8:
        reasons.append(f"강한 상승 추세 유지 (추세 {int(trend_score)}/10 · 상대강도 RS {rs:.0f})")
    else:
        reasons.append(f"추세 회복 진행 중 (추세 {int(trend_score)}/10 · 상대강도 RS {rs:.0f})")

    if flow_unverified:
        reasons.append("수급 데이터 미확인으로 중립 점수 적용 (최대 B등급 제한)")
    elif dual_buy_days_20d >= 4:
        reasons.append(f"최근 20일 외인·기관 동반 순매수(쌍끌이) {dual_buy_days_20d}일 확인")
    elif (f5_val + i5_val) > 0:
        reasons.append("최근 5일 외국인·기관 합산 순매수 유입")
    elif retail_crowding:
        reasons.append("기술적 추세는 강하나 최근 외인·기관 매도 우위")

    if 0.0 <= disparity_20d <= 8.0:
        reasons.append(f"20일선 이격 {disparity_20d:+.1f}%로 추격 매수 부담이 낮은 자리")
    elif sector_pct_rank >= 0.70:
        reasons.append(f"주도 업종({sector_name}) 상위권 동반 강세")
    else:
        reasons.append(f"20일 평균 거래대금 {avg_val_20d / 1e8:,.0f}억 원 · 유동성 양호")

    if retail_crowding:
        caution = "⚠️ 개인 수급 쏠림 경고: 외인·기관 순매도 지속 시 추격 주의"
    elif flow_unverified:
        caution = "수급 확인 전이므로 소량 분할 대응 권장"
    elif disparity_20d > 10.0:
        caution = f"단기 이격({disparity_20d:+.1f}%) 확대 구간 — 시가 +5% 이상 갭상승 시 진입 보류"
    else:
        caution = f"익일 시가가 +5%({round(close * 1.05):,}원) 이상 과갭상승 시 추격 금지"

    return {
        "ticker": feat.ticker,
        "company_name": meta.company_name if meta else feat.ticker,
        "market": meta.market if meta else "",
        "sector": sector_name,
        "close": round(close, 2),
        "atr14": round(atr14, 2),
        "atr_pct": round(atr_pct, 2),
        "rs_score": round(rs, 1),
        "trend_score": trend_score,
        "vcp_score": round(vcp_score, 1),
        "disparity_20d": round(disparity_20d, 2),
        "ret_5d": round(ret_5d, 2),
        "avg_value_20d_eok": round(avg_val_20d / 1e8, 1),
        "scores": {
            "total": total_score,
            "trend": trend_axis,
            "flow": flow_axis,
            "sector": sector_axis,
            "setup": setup_axis,
        },
        "grade": grade,
        "flow_unverified": flow_unverified,
        "retail_crowding": retail_crowding,
        "dual_buy_days_20d": dual_buy_days_20d,
        "major_net_5d_eok": round((f5_val + i5_val) / 1e8, 1),
        "major_net_20d_eok": round((f20_val + i20_val) / 1e8, 1),
        "foreign_hold_delta_20d": round(hold_delta, 2),
        "reasons": reasons[:3],
        "caution": caution,
    }


def get_daily_decision_brief(
    db: Session,
    capital: float = 100_000_000.0,
    target_date: Optional[date] = None,
    sync_flow: bool = True,
) -> Dict[str, Any]:
    cap = max(1_000_000.0, float(capital or 100_000_000.0))
    freshness = get_data_freshness(db)

    effective_date = _get_latest_full_feature_date(db, target_date=target_date)
    if effective_date is None:
        raise ValueError("No feature data found in feature_store")

    # Stage 0: Recalibrated Market Regime + Portfolio & Drawdown Brake
    health_engine = MarketHealthEngine()
    health_rec = health_engine.run_market_health_check(db, effective_date)
    regime = health_rec.market_regime if health_rec else "Neutral"
    regime_cfg = REGIME_CONFIG.get(regime, REGIME_CONFIG["Neutral"])
    health_details = health_rec.details_json if health_rec and isinstance(health_rec.details_json, dict) else {}

    portfolio = get_portfolio_overview(db, cap, effective_date, base_risk_pct=regime_cfg["base_risk_pct"])
    brake = portfolio["drawdown_brake"]

    # Stage 1: Bulk funnel query + Hard Veto
    feats_today = db.query(FeatureStore).filter(FeatureStore.base_date == effective_date).all()
    meta_rows = db.query(StockMetadata).filter(StockMetadata.is_active == True).all()
    meta_map = {m.ticker: m for m in meta_rows}

    # Sector RS average across all stocks
    sec_rs_acc: Dict[str, List[float]] = {}
    for f in feats_today:
        m = meta_map.get(f.ticker)
        if not m or _is_excluded_name(m.company_name):
            continue
        sec = (m.sector or "기타").strip() or "기타"
        sec_rs_acc.setdefault(sec, []).append(float(f.rs_score or 0.0))
    sec_avg_rs = {s: (sum(vals) / len(vals)) for s, vals in sec_rs_acc.items() if vals}
    sorted_secs = sorted(sec_avg_rs.items(), key=lambda x: x[1])
    sec_rank_map = {
        s: (idx / max(1, len(sorted_secs) - 1)) if len(sorted_secs) > 1 else 0.5
        for idx, (s, _) in enumerate(sorted_secs)
    }

    # 20D avg trading value & 5D return via single range query
    recent_dates = [
        r[0]
        for r in db.query(DailyOHLCV.trade_date)
        .filter(DailyOHLCV.trade_date <= effective_date)
        .distinct()
        .order_by(desc(DailyOHLCV.trade_date))
        .limit(20)
        .all()
    ]
    d_start = recent_dates[-1] if recent_dates else effective_date
    d_5ago = recent_dates[5] if len(recent_dates) > 5 else d_start

    val_rows = (
        db.query(DailyOHLCV.ticker, func.avg(DailyOHLCV.value))
        .filter(and_(DailyOHLCV.trade_date >= d_start, DailyOHLCV.trade_date <= effective_date))
        .group_by(DailyOHLCV.ticker)
        .all()
    )
    avg_val_map = {t: float(v or 0.0) for t, v in val_rows}

    close_5d_rows = (
        db.query(DailyOHLCV.ticker, DailyOHLCV.close)
        .filter(DailyOHLCV.trade_date == d_5ago)
        .all()
    )
    close_5d_map = {t: float(c or 0.0) for t, c in close_5d_rows}

    veto_counts = {
        "excluded_type": 0,
        "low_liquidity": 0,
        "weak_trend": 0,
        "overheat_disparity": 0,
        "overheat_5d_spike": 0,
    }
    stage1_pool: List[Tuple[float, FeatureStore, Optional[StockMetadata], float, float]] = []

    for f in feats_today:
        m = meta_map.get(f.ticker)
        if not m or _is_excluded_name(m.company_name):
            veto_counts["excluded_type"] += 1
            continue
        avg_val = avg_val_map.get(f.ticker, 0.0)
        if avg_val < MIN_AVG_VALUE_20D:
            veto_counts["low_liquidity"] += 1
            continue
        close = float(f.close_price or 0.0)
        ma20 = float(f.ma20 or 0.0)
        ma50 = float(f.ma50 or 0.0)
        t_score = float(f.trend_score or 0.0)
        if close <= 0 or ma50 <= 0 or close <= ma50 or t_score < 6.0:
            veto_counts["weak_trend"] += 1
            continue
        disp20 = ((close - ma20) / ma20 * 100.0) if ma20 > 0 else 0.0
        if disp20 > MAX_DISPARITY_20D:
            veto_counts["overheat_disparity"] += 1
            continue
        c5 = close_5d_map.get(f.ticker, 0.0)
        ret5 = ((close - c5) / c5 * 100.0) if c5 > 0 else 0.0
        if ret5 > MAX_RETURN_5D:
            veto_counts["overheat_5d_spike"] += 1
            continue

        prelim = t_score * 3.0 + float(f.rs_score or 0.0) * 0.6 + float(f.vcp_score or 0.0) * 0.3
        stage1_pool.append((prelim, f, m, avg_val, ret5))

    stage1_pool.sort(key=lambda x: x[0], reverse=True)
    top40 = stage1_pool[:40]

    # Stage 2: Parallel Naver flow sync (only for top 40!) + 4-Axis scoring
    top_tickers = [item[1].ticker for item in top40]
    if sync_flow and top_tickers:
        flow_map = _sync_missing_flows_parallel(db, top_tickers, effective_date)
    else:
        start_dt = effective_date - timedelta(days=45)
        existing = (
            db.query(InvestorFlow)
            .filter(
                and_(
                    InvestorFlow.ticker.in_(top_tickers),
                    InvestorFlow.trade_date >= start_dt,
                    InvestorFlow.trade_date <= effective_date,
                )
            )
            .order_by(InvestorFlow.trade_date.asc())
            .all()
        )
        flow_map = {t: [] for t in top_tickers}
        for r in existing:
            flow_map.setdefault(r.ticker, []).append(r)

    scored_candidates: List[Dict[str, Any]] = []
    for _, f, m, avg_val, ret5 in top40:
        sec_name = (m.sector if m else "") or "기타"
        sec_rank = sec_rank_map.get(sec_name, 0.5)
        scored_candidates.append(_score_candidate(f, m, avg_val, ret5, sec_rank, flow_map.get(f.ticker, [])))

    scored_candidates.sort(key=lambda c: c["scores"]["total"], reverse=True)

    # Stage 3: Regime caps + Drawdown Brake + Sector 3/3.5% cap + Rust position sizing
    held_tickers = {p["ticker"] for p in portfolio["positions"]}
    open_slots_remaining = max(0, regime_cfg["max_slots"] - portfolio["open_count"])
    sec_counts = dict(portfolio["sector_counts"])
    sec_risks = dict(portfolio["sector_open_risk_pct"])
    pe = PortfolioEngine(max_allocation_pct=regime_cfg["max_weight_pct"])

    recommendations: List[Dict[str, Any]] = []
    rejected_for_regime = 0

    for c in scored_candidates:
        if len(recommendations) >= open_slots_remaining:
            break
        if c["ticker"] in held_tickers:
            continue

        max_stop_pct = 6.0 if regime == "Risk Off" else 8.0
        natural_stop_pct = max(3.0, c["atr_pct"] * 1.5)
        raw_stop_pct = min(max_stop_pct, natural_stop_pct)

        if regime == "Risk Off":
            scout_ok = (
                brake["allow_risk_off_scout"]
                and c["grade"] == "S"
                and c["scores"]["total"] >= 82.0
                and c["rs_score"] >= 90.0
                and not c["retail_crowding"]
                and not c["flow_unverified"]
                and c["disparity_20d"] <= 10.0
                and natural_stop_pct <= 6.0
            )
            if not scout_ok:
                rejected_for_regime += 1
                continue
        else:
            if c["scores"]["total"] < regime_cfg["min_score"] or c["grade"] == "C":
                rejected_for_regime += 1
                continue

        target_risk = brake["effective_risk_pct"]
        if regime == "Bull" and c["grade"] == "S" and brake["mode"] == "normal":
            target_risk = 2.0

        sec_check = _evaluate_sector_cap(
            sec_risks.get(c["sector"], 0.0),
            sec_counts.get(c["sector"], 0),
            target_risk,
        )
        if not sec_check["allowed"]:
            continue

        close = c["close"]
        stop_dist = close * (raw_stop_pct / 100.0)
        stop_loss = round(close - stop_dist, 0)
        atr_equiv = stop_dist / 2.0
        sizing = pe.calculate_position(
            total_capital=cap,
            entry_price=close,
            atr=atr_equiv,
            risk_pct=sec_check["allowed_risk_pct"],
            atr_multiplier=2.0,
        )
        if sizing["shares"] <= 0:
            continue

        first_target = round(close * 1.10, 0)
        max_entry_price = round(close * 1.05, 0)
        actual_risk_pct = (sizing["shares"] * (close - stop_loss) / cap) * 100.0
        sec_counts[c["sector"]] = sec_counts.get(c["sector"], 0) + 1
        sec_risks[c["sector"]] = sec_risks.get(c["sector"], 0.0) + actual_risk_pct

        recommendations.append({
            **c,
            "is_scout": regime == "Risk Off",
            "entry_price": close,
            "max_entry_price": max_entry_price,
            "stop_loss": stop_loss,
            "stop_loss_pct": round(raw_stop_pct, 2),
            "first_target": first_target,
            "shares": sizing["shares"],
            "position_value": sizing["position_value"],
            "allocation_pct": round(sizing["allocation_pct"], 2),
            "risk_pct_applied": round(actual_risk_pct, 2),
        })

    return {
        "effective_date": effective_date.isoformat(),
        "capital": cap,
        "freshness": freshness,
        "market_signal": {
            "regime": regime,
            "raw_regime": health_details.get("raw_regime", regime),
            "regime_capped": bool(health_details.get("regime_capped", False)),
            "regime_cap_reason": health_details.get("regime_cap_reason"),
            "index_trend": health_details.get("index_trend", {}),
            "health_score": round(float(health_details.get("health_score", 50.0)), 1),
            "market_breadth": health_details.get("market_breadth", {}),
            "traffic_light": regime_cfg["traffic_light"],
            "label": regime_cfg["label"],
            "headline": regime_cfg["headline"],
            "guidance": regime_cfg["guidance"],
            "max_slots": regime_cfg["max_slots"],
            "open_slots_remaining": open_slots_remaining,
            "effective_risk_pct": brake["effective_risk_pct"],
            "brake_mode": brake["mode"],
        },
        "funnel_summary": {
            "universe_count": len(feats_today),
            "vetoed": veto_counts,
            "stage1_passed": len(stage1_pool),
            "stage2_evaluated": len(scored_candidates),
            "rejected_for_regime": rejected_for_regime,
            "recommended_count": len(recommendations),
        },
        "recommendations": recommendations,
        "watchlist_top": scored_candidates[:8],
        "portfolio": portfolio,
    }


def _recalibrate_regime_from_breadth(
    ratio_ma50: float,
    ratio_ma200: float,
    ad_ratio: float,
    index_trend: Optional[Dict[str, Any]] = None,
) -> str:
    breadth_comp = min(100.0, max(0.0, ratio_ma200 * 0.50 + ratio_ma50 * 0.35 + ad_ratio * 0.15))
    idx_score = index_trend.get("score") if index_trend and index_trend.get("available") else None
    if idx_score is not None:
        health = idx_score * 0.35 + breadth_comp * 0.40 + 45.0 * 0.25
    else:
        health = breadth_comp * 0.65 + 45.0 * 0.35

    if health >= 65.0:
        raw_regime = "Bull"
    elif health >= 52.0:
        raw_regime = "Constructive"
    elif health >= 42.0:
        raw_regime = "Neutral"
    elif health >= 30.0:
        raw_regime = "Weakening"
    else:
        raw_regime = "Risk Off"

    capped_regime, _, _ = apply_bear_market_regime_cap(
        raw_regime=raw_regime,
        ratio_ma50=ratio_ma50,
        ratio_ma200=ratio_ma200,
        index_trend=index_trend,
    )
    return capped_regime


def run_walkforward_validation(db: Session, capital: float = 100_000_000.0) -> Dict[str, Any]:
    """
    Runs honest In-Sample (2023-08~2025-07) and Out-of-Sample (2025-08~2026-07)
    comparisons between:
    - baseline: legacy stage2_minervini + fixed -7%/+21%/10D exit (t+1 open + 30bps)
    - v13_decision: hardened v1.3 scoring + recalibrated regimes + +10% half TP + MA10 trailing + 20D + +5% gap skip + 3.5% sector cap + Drawdown Brake
    """
    if not HAS_RUST_CORE:
        raise RuntimeError("Rust aios_core v0.2 is required for Walk-Forward validation")

    full_start = date(2023, 8, 1)
    split_date = date(2025, 7, 31)
    full_end = date(2026, 7, 20)

    meta_rows = db.query(StockMetadata.ticker, StockMetadata.company_name, StockMetadata.sector).all()
    meta_map = {t: (n or "", s or "기타") for t, n, s in meta_rows}
    excluded = {t for t, (n, _) in meta_map.items() if _is_excluded_name(n)}

    feat_rows = (
        db.query(
            FeatureStore.base_date,
            FeatureStore.ticker,
            FeatureStore.close_price,
            FeatureStore.ma10,
            FeatureStore.ma20,
            FeatureStore.ma50,
            FeatureStore.ma150,
            FeatureStore.ma200,
            FeatureStore.rs_score,
            FeatureStore.trend_score,
            FeatureStore.trend_stage,
            FeatureStore.vcp_score,
            FeatureStore.atr14,
            FeatureStore.volume_dryup,
            FeatureStore.change_pct,
        )
        .filter(and_(FeatureStore.base_date >= full_start, FeatureStore.base_date <= full_end))
        .order_by(FeatureStore.base_date.asc())
        .all()
    )
    if not feat_rows:
        raise ValueError("No feature_store rows available for Walk-Forward validation")

    ohlcv_rows = (
        db.query(DailyOHLCV.trade_date, DailyOHLCV.ticker, DailyOHLCV.open, DailyOHLCV.high, DailyOHLCV.low, DailyOHLCV.close, DailyOHLCV.value)
        .filter(and_(DailyOHLCV.trade_date >= full_start, DailyOHLCV.trade_date <= full_end))
        .order_by(DailyOHLCV.trade_date.asc())
        .all()
    )

    all_dates = sorted({r[0] for r in feat_rows})
    date_to_idx = {d: i for i, d in enumerate(all_dates)}
    date_strs = [d.isoformat() for d in all_dates]

    # Group per-day features to compute breadth, regimes, baseline candidates, and v13 candidates
    feats_by_day: Dict[date, List[Any]] = {}
    for r in feat_rows:
        if r[1] in excluded:
            continue
        feats_by_day.setdefault(r[0], []).append(r)

    # Precompute daily turnover map from OHLCV (rolling proxy via daily value)
    day_val_map: Dict[Tuple[date, str], float] = {}
    for r in ohlcv_rows:
        day_val_map[(r[0], r[1])] = float(r[6] or 0.0)

    regimes: List[str] = []
    baseline_cands_by_day: List[List[Tuple[str, float, float, float, bool]]] = []
    v13_cands_by_day: List[List[Tuple[str, float, float, float, bool]]] = []
    used_tickers = set()
    health_helper = MarketHealthEngine()

    for d in all_dates:
        rows = feats_by_day.get(d, [])
        denom = len(rows) or 1
        above50 = sum(1 for r in rows if r[2] and r[5] and float(r[2]) >= float(r[5]))
        above200 = sum(1 for r in rows if r[2] and r[7] and float(r[2]) >= float(r[7]))
        pos_chg = sum(1 for r in rows if r[14] and float(r[14]) > 0)
        idx_snap = health_helper.get_index_trend_snapshot(d)
        reg = _recalibrate_regime_from_breadth(
            above50 / denom * 100.0,
            above200 / denom * 100.0,
            pos_chg / denom * 100.0,
            index_trend=idx_snap,
        )
        regimes.append(reg)

        sec_rs_acc: Dict[str, List[float]] = {}
        for r in rows:
            sec = meta_map.get(r[1], ("", "기타"))[1]
            sec_rs_acc.setdefault(sec, []).append(float(r[8] or 0.0))
        sec_avg = {s: sum(v) / len(v) for s, v in sec_rs_acc.items() if v}
        sorted_secs = sorted(sec_avg.items(), key=lambda x: x[1])
        sec_rank = {s: (i / max(1, len(sorted_secs) - 1)) if len(sorted_secs) > 1 else 0.5 for i, (s, _) in enumerate(sorted_secs)}

        b_day = []
        v_day = []
        for r in rows:
            _, tkr, c, m10, m20, m50, m150, m200, rs, ts, stage, vcp, atr, dry, chg = r
            cf = float(c or 0.0)
            if cf <= 0:
                continue
            rsf = float(rs or 0.0)
            m50f = float(m50 or 0.0)
            m150f = float(m150 or 0.0)
            m200f = float(m200 or 0.0)
            m20f = float(m20 or 0.0)
            tsf = float(ts or 0.0)
            vcpf = float(vcp or 0.0)
            atrf = float(atr or cf * 0.04)
            atr_pct = (atrf / cf) * 100.0
            stop_pct = max(3.0, min(8.0, atr_pct * 1.5))

            # Baseline: legacy stage2_minervini template
            if int(stage or 1) == 2 and rsf >= 70.0 and cf > m50f > m150f > m200f > 0:
                b_day.append((tkr, cf, rsf, 7.0, False))
                used_tickers.add(tkr)

            # v1.3 DecisionEngine candidate scoring (price/structure/liquidity/sector proxy)
            val_today = day_val_map.get((d, tkr), 0.0)
            disp20 = ((cf - m20f) / m20f * 100.0) if m20f > 0 else 0.0
            if val_today >= MIN_AVG_VALUE_20D and m50f > 0 and cf > m50f and tsf >= 6.0 and disp20 <= MAX_DISPARITY_20D:
                s_name = meta_map.get(tkr, ("", "기타"))[1]
                s_rank = sec_rank.get(s_name, 0.5)
                score = (
                    min(35.0, (tsf / 10.0) * 19.0 + (rsf / 100.0) * 16.0)
                    + (15.0 + min(8.0, vcpf * 0.08))  # neutral flow base + contraction quality
                    + s_rank * 15.0
                    + (8.0 if 0.0 <= disp20 <= 8.0 else 4.0)
                    + (6.0 if atr_pct <= 4.5 else 3.0)
                    + (5.0 if bool(dry) else 2.5)
                )
                scout_ok = score >= 82.0 and rsf >= 90.0 and disp20 <= 10.0 and stop_pct <= 6.0
                v_day.append((tkr, cf, round(score, 1), stop_pct, scout_ok))

        b_day.sort(key=lambda x: x[2], reverse=True)
        b_day = b_day[:10]
        v_day.sort(key=lambda x: x[2], reverse=True)
        v_day = v_day[:12]
        for x in v_day:
            used_tickers.add(x[0])
        baseline_cands_by_day.append(b_day)
        v13_cands_by_day.append(v_day)

    ticker_names = sorted(used_tickers)
    t_to_idx = {t: i for i, t in enumerate(ticker_names)}
    sec_list = sorted({meta_map.get(t, ("", "기타"))[1] for t in ticker_names})
    sec_to_idx = {s: i for i, s in enumerate(sec_list)}
    ticker_sectors = [sec_to_idx[meta_map.get(t, ("", "기타"))[1]] for t in ticker_names]

    num_days = len(all_dates)
    num_tickers = len(ticker_names)
    prices_flat: List[Optional[Tuple[float, float, float, float]]] = [None] * (num_tickers * num_days)
    ma10_flat: List[Optional[float]] = [None] * (num_tickers * num_days)

    for r in ohlcv_rows:
        tid = t_to_idx.get(r[1])
        did = date_to_idx.get(r[0])
        if tid is not None and did is not None:
            prices_flat[tid * num_days + did] = (float(r[2]), float(r[3]), float(r[4]), float(r[5]))

    for r in feat_rows:
        tid = t_to_idx.get(r[1])
        did = date_to_idx.get(r[0])
        if tid is not None and did is not None and r[3] is not None:
            ma10_flat[tid * num_days + did] = float(r[3])

    b_indexed = [[(t_to_idx[t], cf, sc, sp, fl) for t, cf, sc, sp, fl in day] for day in baseline_cands_by_day]
    v_indexed = [[(t_to_idx[t], cf, sc, sp, fl) for t, cf, sc, sp, fl in day] for day in v13_cands_by_day]

    def _slice_and_run(start_d: date, end_d: date, cands_idx, is_v13: bool) -> Dict[str, Any]:
        entry_active = [start_d <= d <= end_d for d in all_dates]
        # Pass only the sub-range of days (+25 trading days buffer for clean exit)
        indices = [i for i, d in enumerate(all_dates) if d >= start_d and d <= end_d + timedelta(days=40)]
        if not indices:
            return {}
        i0, i1 = indices[0], indices[-1] + 1
        sub_len = i1 - i0
        sub_dates = date_strs[i0:i1]
        sub_active = entry_active[i0:i1]
        sub_regimes = regimes[i0:i1]
        sub_cands = cands_idx[i0:i1]
        sub_prices = []
        sub_ma10 = []
        for tid in range(num_tickers):
            row_start = tid * num_days
            sub_prices.extend(prices_flat[row_start + i0 : row_start + i1])
            sub_ma10.extend(ma10_flat[row_start + i0 : row_start + i1])

        out = dict(
            aios_core.simulate_backtest_v2(
                sub_dates,
                ticker_names,
                ticker_sectors,
                sub_active,
                sub_regimes,
                sub_prices,
                sub_ma10,
                sub_cands,
                float(capital),
                20 if is_v13 else 10,
                30.0,           # 0.30% round-trip cost
                5.0 if is_v13 else 999.0,
                10.0 if is_v13 else 999.0,
                999.0 if is_v13 else 21.0,
                0.5,
                is_v13,         # use_ma10_trailing
                True,           # t+1 open execution
                is_v13,         # drawdown brake
                is_v13,         # regime caps
                3 if is_v13 else 99,
                3.5 if is_v13 else 99.0,
                70.0,
                72.0,
                76.0,
                80.0,
            )
        )
        return {
            "total_trades": out["total_trades"],
            "win_rate": round(out["win_rate"], 2),
            "avg_return_pct": round(out["avg_return_pct"], 2),
            "profit_factor": round(out["profit_factor"], 2),
            "strategy_return_pct": round(out["strategy_return_pct"], 2),
            "max_drawdown_pct": out["max_drawdown_pct"],
            "sharpe_ratio": out["sharpe_ratio"],
            "skipped_gap_entries": out["skipped_gap_entries"],
            "partial_tp_count": out["partial_tp_count"],
        }

    regime_counts: Dict[str, int] = {}
    for rg in regimes:
        regime_counts[rg] = regime_counts.get(rg, 0) + 1

    return {
        "round_trip_cost_bps": 30.0,
        "execution_model": "t+1 open",
        "regime_distribution": regime_counts,
        "in_sample": {
            "period": f"{full_start.isoformat()} ~ {split_date.isoformat()}",
            "baseline": _slice_and_run(full_start, split_date, b_indexed, False),
            "v13_decision": _slice_and_run(full_start, split_date, v_indexed, True),
        },
        "out_of_sample": {
            "period": f"{(split_date + timedelta(days=1)).isoformat()} ~ {full_end.isoformat()}",
            "baseline": _slice_and_run(split_date + timedelta(days=1), full_end, b_indexed, False),
            "v13_decision": _slice_and_run(split_date + timedelta(days=1), full_end, v_indexed, True),
        },
    }


def refresh_missing_features(db: Session, max_days: int = 120) -> Dict[str, Any]:
    """Calculates missing feature_store dates using existing daily_ohlcv rows."""
    from app.pipeline.calculator import Calculator
    from app.services.chart_service import _upsert_rows

    freshness = get_data_freshness(db)
    if not freshness["is_feature_stale"]:
        return {"status": "up_to_date", "freshness": freshness, "updated_days": 0}

    ohlcv_latest = date.fromisoformat(freshness["ohlcv_latest_date"])
    feat_latest = date.fromisoformat(freshness["feature_latest_date"])
    target_dates = [
        r[0]
        for r in db.query(DailyOHLCV.trade_date)
        .filter(and_(DailyOHLCV.trade_date > feat_latest, DailyOHLCV.trade_date <= ohlcv_latest))
        .distinct()
        .order_by(DailyOHLCV.trade_date.asc())
        .all()
    ][:max_days]
    if not target_dates:
        return {"status": "up_to_date", "freshness": freshness, "updated_days": 0}

    warmup_start = feat_latest - timedelta(days=380)
    ohlcv_rows = (
        db.query(DailyOHLCV)
        .filter(and_(DailyOHLCV.trade_date >= warmup_start, DailyOHLCV.trade_date <= target_dates[-1]))
        .all()
    )
    if not ohlcv_rows:
        return {"status": "no_ohlcv", "freshness": freshness, "updated_days": 0}

    df_ohlcv = pd.DataFrame([
        {
            "ticker": r.ticker,
            "trade_date": r.trade_date,
            "open": float(r.open),
            "high": float(r.high),
            "low": float(r.low),
            "close": float(r.close),
            "volume": int(r.volume),
            "value": int(r.value) if r.value is not None else int(float(r.close) * int(r.volume)),
        }
        for r in ohlcv_rows
    ])
    df_feat = Calculator().calculate_features(df_ohlcv)
    if df_feat is None or df_feat.empty:
        return {"status": "empty", "freshness": get_data_freshness(db), "updated_days": 0}

    df_feat = df_feat.copy()
    df_feat["trade_date"] = pd.to_datetime(df_feat["trade_date"]).dt.date
    target_date_set = {d.date() if isinstance(d, datetime) else d for d in target_dates}
    new_df = df_feat[df_feat["trade_date"].isin(target_date_set)].copy()
    if new_df.empty:
        return {"status": "empty", "freshness": get_data_freshness(db), "updated_days": 0}

    new_df = new_df.rename(columns={"trade_date": "base_date"})
    allowed_cols = {c.name for c in FeatureStore.__table__.columns}
    keep_cols = [c for c in new_df.columns if c in allowed_cols]
    clean_df = new_df[keep_cols].astype(object)
    records = clean_df.where(pd.notnull(clean_df), None).to_dict(orient="records")
    _upsert_rows(db, FeatureStore, records, ["base_date", "ticker"])

    return {
        "status": "updated",
        "updated_days": len(target_dates),
        "updated_rows": len(records),
        "freshness": get_data_freshness(db),
    }
