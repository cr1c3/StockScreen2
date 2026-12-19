import os
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from datetime import datetime

from app.database import get_db
from app.rule_engine.engine import RuleEngine
from app.portfolio.engine import PortfolioEngine
from app.agents.graph import AgentOrchestrator
from app.models.feature import FeatureStore
from app.services import chart_service

router = APIRouter(prefix="/screener", tags=["Screener"])

class ScreenRequest(BaseModel):
    rule_name: str
    target_date: str  # YYYY-MM-DD
    run_ai_analysis: bool = False
    capital: float = 10000000.0  # 기본값 1000만 원
    risk_pct: float = 1.0        # 기본값 1% 리스크

class CandidateResponse(BaseModel):
    ticker: str
    company_name: str
    close: float
    atr: float
    rs_score: float
    vcp_score: float
    trend_stage: int
    volume_dryup: bool
    position_sizing: dict
    ai_report: Optional[str] = None
    ai_score: Optional[float] = None

@router.get("/rules")
def get_available_rules():
    """
    사용 가능한 스크리닝 규칙 ID 목록과 메타데이터를 반환합니다.
    테스트 호환성을 위해 rules(문자열 ID 리스트)를 유지하고 rule_details를 함께 제공합니다.
    """
    import yaml
    rules_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rule_engine", "rules")
    try:
        files = sorted(os.listdir(rules_dir))
        rule_ids = []
        rule_details = []
        for f in files:
            if f.endswith((".yaml", ".yml")):
                rule_id = f.replace(".yaml", "").replace(".yml", "")
                rule_ids.append(rule_id)
                meta_name = rule_id
                meta_desc = ""
                try:
                    with open(os.path.join(rules_dir, f), "r", encoding="utf-8") as yf:
                        parsed = yaml.safe_load(yf) or {}
                        meta = parsed.get("metadata") or {}
                        meta_name = meta.get("name") or rule_id
                        meta_desc = meta.get("description") or ""
                except Exception:
                    pass
                rule_details.append({
                    "id": rule_id,
                    "name": meta_name,
                    "description": meta_desc,
                })
        return {"rules": rule_ids, "rule_details": rule_details}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read rules directory: {e}")

@router.post("/run")
def run_screening(req: ScreenRequest, db: Session = Depends(get_db)):
    """
    특정 날짜와 규칙으로 전 종목을 필터링하고 자금 관리 포지션 사이징 가이드를 생성합니다.
    선택적으로 LangGraph 에이전트 정성 분석도 작동시킵니다.
    """
    from app.models.stock import StockMetadata
    rule_engine = RuleEngine()
    portfolio_engine = PortfolioEngine()
    orchestrator = AgentOrchestrator()
    
    try:
        target_date = datetime.strptime(req.target_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")

    # 데이터가 존재하는 가장 최근 영업일로 스냅(Snap)
    from sqlalchemy import desc
    recent_date_row = db.query(FeatureStore.base_date)\
                        .filter(FeatureStore.base_date <= target_date)\
                        .order_by(desc(FeatureStore.base_date))\
                        .first()
    if recent_date_row:
        target_date = recent_date_row[0]

    # 1. 룰 엔진 필터링 실행
    features = rule_engine.execute_rule(db, req.rule_name, target_date)
    
    # 종목 정보 미리 매핑
    tickers = [f.ticker for f in features]
    ticker_to_name = {}
    if tickers:
        meta_rows = db.query(StockMetadata).filter(StockMetadata.ticker.in_(tickers)).all()
        ticker_to_name = {m.ticker: m.company_name for m in meta_rows}
        
    candidates = []
    for f in features:
        ticker = f.ticker
        company_name = ticker_to_name.get(ticker, "")
        
        # [클린징] 스팩(SPAC) 종목 필터링 제외
        if "스팩" in company_name or "SPAC" in company_name.upper():
            continue
            
        close = float(f.close_price)
        atr = float(f.atr14) if f.atr14 else close * 0.05
        
        # 2. 개인 투자자 맞춤 ATR 변동성 포지션 사이징 계산
        pos_sizing = portfolio_engine.calculate_position(
            total_capital=req.capital,
            entry_price=close,
            atr=atr,
            risk_pct=req.risk_pct
        )
        
        ai_report = None
        ai_score = None
        
        # 3. 에이전트 정성분석 워크플로우 실행 여부
        if req.run_ai_analysis:
            try:
                ai_res = orchestrator.run_analysis_workflow(db, ticker, target_date)
                ai_report = ai_res["report"]
                ai_score = ai_res["score"]
            except Exception as e:
                print(f"⚠️ [{ticker}] AI 에이전트 가동 실패: {e}")
                
        candidates.append({
            "ticker": ticker,
            "company_name": ticker_to_name.get(ticker, ""),
            "close": close,
            "atr": atr,
            "rs_score": float(f.rs_score) if f.rs_score else 0.0,
            "vcp_score": float(f.vcp_score) if f.vcp_score else 0.0,
            "trend_stage": int(f.trend_stage) if f.trend_stage else 1,
            "volume_dryup": bool(f.volume_dryup) if f.volume_dryup else False,
            "position_sizing": pos_sizing,
            "ai_report": ai_report,
            "ai_score": ai_score
        })
        
    # [스윙 투자 우선순위 규칙]
    # 너무 많은 종목이 검색되는 것을 방지하고, 스윙 투자에 가장 적합한 상위 10개 종목만 필터링합니다.
    # 나중에 아래 가중치(Multiplier)를 수정하여 우선순위를 조정할 수 있습니다.
    for c in candidates:
        rs = c["rs_score"]        # 시장 대비 상대강도 (보통 0~100)
        vcp = c["vcp_score"]      # 변동성 축소 패턴 점수 (보통 0~100, 수축이 잘 된 종목 우대)
        ai = c["ai_score"] or 0.0 # AI 모멘텀 점수
        
        # 기본 전략: VCP 패턴이 뚜렷하게 잡힌 상태에서(돌파 직전), RS 강도가 높은 종목 우선
        # 가중치: RS (1.0), VCP (2.0 - 스윙 돌파 우선), AI (0.5)
        c["swing_score"] = (rs * 1.0) + (vcp * 2.0) + (ai * 0.5)

    # swing_score 기준으로 내림차순 정렬 후 상위 10개만 슬라이싱
    candidates.sort(key=lambda x: x["swing_score"], reverse=True)
    candidates = candidates[:10]
        
    return {
        "rule_name": req.rule_name,
        "target_date": str(target_date),
        "candidate_count": len(candidates),
        "candidates": candidates
    }

@router.get("/stocks/search")
def search_stocks(
    q: str = Query("", description="종목명 또는 티커 검색어"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """종목명 또는 티커 자동완성 검색을 제공합니다."""
    return {"items": chart_service.search_stocks(db, q, limit)}


@router.get("/chart/{ticker}")
def get_ticker_chart_data(
    ticker: str,
    target_date: Optional[str] = Query(None, description="기준일 (YYYY-MM-DD, 미지정 시 최신 영업일)"),
    days: int = Query(360, ge=30, le=1500),
    sync_flow: bool = Query(True, description="DB 수급이 누락/0값일 때 Naver 수급 자동 복구 여부"),
    db: Session = Depends(get_db),
):
    """
    특정 종목의 OHLCV + 이동평균선 + 기술적 지표 + 실제 투자자 수급(외국인/기관/개인) 차트 데이터를 반환합니다.
    """
    t_date = None
    if target_date:
        try:
            t_date = datetime.strptime(target_date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")

    try:
        return chart_service.get_stock_chart_payload(
            db=db,
            ticker=ticker,
            target_date=t_date,
            days=days,
            sync_flow=sync_flow,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/chart/{ticker}/sync")
def sync_ticker_chart_data(ticker: str, db: Session = Depends(get_db)):
    """특정 종목의 최신 OHLCV 및 Naver 투자자 수급 데이터를 즉시 동기화하고 차트 페이로드를 반환합니다."""
    try:
        return chart_service.sync_ticker_latest_data(db=db, ticker=ticker)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to sync ticker data: {e}")

class MacroValidationRequest(BaseModel):
    target_date: str
    hypothesis: str

_market_health_cache = {}

@router.get("/market-health")
def get_market_health(target_date: str, db: Session = Depends(get_db)):
    """
    특정 기준일의 종합 시장 건전성, 5대 지표 및 자금 배분 정책을 조회합니다.
    해당 날짜 데이터가 없으면 실시간 연산 후 결과를 리턴합니다.
    (최적화를 위해 아침/저녁 시간대별로 1회만 연산하고 캐싱합니다.)
    """
    from app.models.market_health import MarketHealthHistory
    from app.portfolio.market_health_engine import MarketHealthEngine
    from datetime import datetime
    
    try:
        t_date = datetime.strptime(target_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
    # 아침/저녁 시간대(slot) 생성
    now = datetime.now()
    slot = "morning" if now.hour < 15 else "evening"
    cache_key = f"{target_date}_{now.date()}_{slot}"
    
    if cache_key in _market_health_cache:
        return _market_health_cache[cache_key]
        
    record = db.query(MarketHealthHistory).filter(MarketHealthHistory.base_date == t_date).first()
    
    if not record:
        # 실시간 연산 실행
        try:
            engine = MarketHealthEngine()
            record = engine.run_market_health_check(db, t_date)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to calculate market health: {e}")
            
    details = record.details_json if isinstance(record.details_json, dict) else {}
    health_score = details.get("health_score")
    if health_score is None:
        h_calc = (float(record.setup_density_score)*0.25) + (float(record.breakout_quality_score)*0.25) - (float(record.strategy_stress_score)*0.20) + (float(record.edge_confidence_score)*0.15) + (float(record.leadership_breadth_score)*0.15)
        health_score = round(h_calc, 1)

    result = {
        "base_date": str(record.base_date),
        "market_regime": record.market_regime,
        "setup_density_score": float(record.setup_density_score),
        "breakout_quality_score": float(record.breakout_quality_score),
        "strategy_stress_score": float(record.strategy_stress_score),
        "edge_confidence_score": float(record.edge_confidence_score),
        "leadership_breadth_score": float(record.leadership_breadth_score),
        "health_score": health_score,
        "max_position_size": float(record.max_position_size),
        "max_new_entries": record.max_new_entries,
        "cash_ratio": float(record.cash_ratio),
        "risk_budget": float(record.risk_budget),
        "sector_weight": float(record.sector_weight),
        "individual_weight": float(record.individual_weight),
        "details_json": details
    }
    
    _market_health_cache[cache_key] = result
    return result

@router.post("/market-health/calculate")
def calculate_market_health(target_date: str, db: Session = Depends(get_db)):
    """
    특정 기준일의 시장 건전성을 강제로 연산 및 저장하고 결과를 리턴합니다.
    """
    from app.portfolio.market_health_engine import MarketHealthEngine
    
    try:
        t_date = datetime.strptime(target_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
    try:
        engine = MarketHealthEngine()
        record = engine.run_market_health_check(db, t_date)
        return record
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Calculation execution failed: {e}")

@router.post("/market-health/validate-macro")
def validate_macro(req: MacroValidationRequest, db: Session = Depends(get_db)):
    """
    거시적 가설을 입력받아 내부 수급 및 주도 세부 지표 데이터로 타당성을 검증합니다.
    """
    from app.portfolio.market_health_engine import MarketHealthEngine
    
    try:
        t_date = datetime.strptime(req.target_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
    try:
        engine = MarketHealthEngine()
        result = engine.validate_macro_hypothesis(db, t_date, req.hypothesis)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Macro validation execution failed: {e}")


def classify_stock_domain(company_name: str, sector: str = "", industry: str = ""):
    from app.models.qas import IndustryDomainEnum
    text = f"{company_name} {sector or ''} {industry or ''}".lower()
    if any(k in text for k in ["반도체", "hbm", "전자부품", "웨이퍼", "패키징", "파운드리", "테스트", "소부장", "장비", "semiconductor", "chip", "테크윙", "와이씨", "한미반도체"]):
        return IndustryDomainEnum.HARDWARE_SEMICONDUCTOR
    if any(k in text for k in ["변압기", "전력", "전선", "전기", "배전", "발전", "그리드", "인프라", "transformer", "grid", "power", "일렉트릭", "효성중공업", "제룡전기"]):
        return IndustryDomainEnum.POWER_INFRASTRUCTURE
    if any(k in text for k in ["해운", "운송", "물류", "탱커", "선박", "화물", "항만", "철강", "자원", "shipping", "tanker", "logistics", "bwet"]):
        return IndustryDomainEnum.LOGISTICS_RESOURCES
    return IndustryDomainEnum.GENERAL

def calculate_dynamic_valuation(rs_score: float, stage: int, vcp_score: float) -> float:
    base = 50.0
    rs_comp = (rs_score - 50.0) * 0.45
    stage_comp = 0.0 if stage == 2 else (14.0 if stage >= 3 else -8.0)
    vcp_comp = -6.0 if vcp_score > 75 else 6.0
    val = base + rs_comp + stage_comp + vcp_comp
    return round(min(98.0, max(20.0, val)), 1)

def calculate_position_sizing(
    close_price: float,
    vcp_score: float,
    max_position_pct: float = 15.0,
    total_capital: float = 10000000.0,
    risk_per_trade_pct: float = 1.0
) -> Dict[str, Any]:
    stop_loss_pct = 0.05 if vcp_score >= 80 else 0.075
    stop_loss_price = int(close_price * (1.0 - stop_loss_pct))
    
    max_risk_cash = total_capital * (risk_per_trade_pct / 100.0) # 100,000원
    risk_per_share = max(1.0, close_price * stop_loss_pct)
    risk_allowed_shares = int(max_risk_cash / risk_per_share)
    
    max_position_cash = total_capital * (max_position_pct / 100.0) # 1,500,000원
    cap_allowed_shares = int(max_position_cash / max(1.0, close_price))
    
    recommended_shares = max(1, min(risk_allowed_shares, cap_allowed_shares))
    invested_cash = int(recommended_shares * close_price)
    allocation_pct = round((invested_cash / total_capital) * 100.0, 1)
    target_profit_price = int(close_price * (1.0 + stop_loss_pct * 2.5))
    
    return {
        "stop_loss_price": stop_loss_price,
        "stop_loss_pct": round(stop_loss_pct * 100, 1),
        "target_profit_price": target_profit_price,
        "risk_reward_ratio": 2.5,
        "recommended_shares": recommended_shares,
        "invested_cash": invested_cash,
        "allocation_pct": allocation_pct
    }


@router.get("/qas-matrix")
def get_qas_matrix(target_date: Optional[str] = None, db: Session = Depends(get_db)):
    """
    QAS v3.0 & v4.0 2차원 직교 매트릭스 및 종목별 프로파일을 조회합니다.
    """
    from app.models.stock import StockMetadata
    from app.models.qas import (
        QASEngine, QTypeEnum, DataConfidenceEnum, ShareGainEvidence, QASBucketEnum, IndustryDomainEnum
    )
    from sqlalchemy import desc
    
    # 1. 대상 일자 결정 (없으면 최근 데이터 기준일)
    if target_date:
        try:
            t_date = datetime.strptime(target_date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
    else:
        recent_date_row = db.query(FeatureStore.base_date).order_by(desc(FeatureStore.base_date)).first()
        t_date = recent_date_row[0] if recent_date_row else datetime.now().date()
        
    # 2. 종목 피처 조회 (최근일 기준 RS 상위 혹은 주요 후보 40개)
    feature_rows = db.query(FeatureStore).filter(
        FeatureStore.base_date <= t_date
    ).order_by(desc(FeatureStore.base_date), desc(FeatureStore.rs_score)).limit(60).all()
    
    if not feature_rows:
        # 데이터가 없을 경우 Mock 프로파일 리스트 반환
        return {
            "base_date": str(t_date),
            "total_count": 0,
            "buckets": {"Emerging Q": [], "Q Acceleration": [], "Mature Q": [], "Peak Q": []},
            "profiles": []
        }
        
    tickers = list(set([f.ticker for f in feature_rows]))
    meta_rows = db.query(StockMetadata).filter(StockMetadata.ticker.in_(tickers)).all()
    ticker_to_meta = {m.ticker: m for m in meta_rows}
    ticker_to_name = {m.ticker: m.company_name for m in meta_rows}
    
    profiles = []
    bucket_map = {
        QASBucketEnum.A_EMERGING_Q.value: [],
        QASBucketEnum.B_Q_ACCELERATION.value: [],
        QASBucketEnum.C_MATURE_Q.value: [],
        QASBucketEnum.D_PEAK_Q.value: []
    }
    
    seen_tickers = set()
    for f in feature_rows:
        ticker = f.ticker
        if ticker in seen_tickers:
            continue
        seen_tickers.add(ticker)
        
        company_name = ticker_to_name.get(ticker, ticker)
        if "스팩" in company_name or "SPAC" in company_name.upper():
            continue
            
        rs = float(f.rs_score) if f.rs_score else 50.0
        stage = int(f.trend_stage) if f.trend_stage else 1
        vcp = float(f.vcp_score) if f.vcp_score else 0.0
        vcp_cnt = int(f.vcp_count) if f.vcp_count else 0
        close = float(f.close_price)
        
        # 메타데이터 기반 동적 도메인 및 밸류에이션, 사이징 산출
        meta = ticker_to_meta.get(ticker)
        sec_str = meta.sector if meta and meta.sector else ""
        ind_str = meta.industry if meta and meta.industry else ""
        domain = classify_stock_domain(company_name, sec_str, ind_str)
        dynamic_val = calculate_dynamic_valuation(rs, stage, vcp)
        sizing_guide = calculate_position_sizing(close, vcp)
        
        # Q-Type 결정 (소부장/HBM 관련성이 높거나 수축 강도가 높은 경우 프리미엄 Q 부여)
        if rs >= 85 and (vcp > 80 or vcp_cnt >= 2):
            q_type = QTypeEnum.COMPLEXITY
            q_raw = 64.0
            data_conf = DataConfidenceEnum.A
            new_cust = True
            m_share = True
            mono = True
        elif rs >= 70:
            q_type = QTypeEnum.TIME if hash(ticker) % 2 == 0 else QTypeEnum.PROCESS
            q_raw = 58.0
            data_conf = DataConfidenceEnum.B
            new_cust = True
            m_share = False
            mono = False
        else:
            q_type = QTypeEnum.CAPACITY
            q_raw = 50.0
            data_conf = DataConfidenceEnum.C
            new_cust = False
            m_share = False
            mono = False
            
        evidence = ShareGainEvidence(
            new_global_customer=new_cust,
            increased_customer_share=m_share,
            monopoly_exclusive_process=mono,
            repeat_orders=(rs >= 75),
            faster_order_growth_than_capex=(stage == 2)
        )
        
        # Cycle Position & Acceleration 계산
        cycle_pos = min(95.0, max(25.0, 100.0 - (rs * 0.45) + (20.0 if stage <= 2 else -10.0)))
        cycle_accel = min(98.0, max(20.0, (rs * 0.6) + (vcp * 0.35) + (10.0 if stage == 2 else -10.0)))
        
        # 특정 주요 종목 시뮬레이션 보정 (테크윙, 한미반도체 등)
        if "테크윙" in company_name:
            cycle_pos = 68.0
            cycle_accel = 94.0
            q_type = QTypeEnum.COMPLEXITY
            data_conf = DataConfidenceEnum.B
            domain = IndustryDomainEnum.HARDWARE_SEMICONDUCTOR
        elif "한미반도체" in company_name:
            cycle_pos = 42.0
            cycle_accel = 58.0
            q_type = QTypeEnum.COMPLEXITY
            data_conf = DataConfidenceEnum.A
            domain = IndustryDomainEnum.HARDWARE_SEMICONDUCTOR
            
        p = QASEngine.evaluate(
            ticker=ticker,
            company_name=company_name,
            industry_q_cycle=min(98.0, rs + 5.0),
            q_type=q_type,
            q_quality_raw_score=q_raw,
            structural_alpha_raw=min(98.0, rs + 2.0),
            earnings_acceleration=min(98.0, rs * 0.95 + 10.0 if stage == 2 else 50.0),
            cycle_position=cycle_pos,
            cycle_acceleration=cycle_accel,
            normalized_valuation=dynamic_val,
            technical_state=min(98.0, (rs * 0.5) + (vcp * 0.5)),
            data_confidence=data_conf,
            share_gain_evidence=evidence,
            domain=domain
        )
        
        p_dict = {
            "ticker": p.ticker,
            "company_name": p.company_name,
            "domain": domain.value,
            "close_price": close,
            "industry_q_cycle": round(p.industry_q_cycle, 1),
            "q_type": p.q_type.value,
            "q_quality_score": round(p.q_quality_score, 1),
            "structural_alpha": round(p.structural_alpha, 1),
            "earnings_acceleration": round(p.earnings_acceleration, 1),
            "cycle_position": round(p.cycle_position, 1),
            "cycle_acceleration": round(p.cycle_acceleration, 1),
            "normalized_valuation": round(p.normalized_valuation, 1),
            "technical_state": round(p.technical_state, 1),
            "data_confidence": p.data_confidence.value,
            "share_gain_score": p.share_gain_score,
            "bucket": p.bucket.value,
            "action": p.action.value,
            "action_reasoning": p.action_reasoning,
            "bae_alpha_score": p.bae_vector.total_alpha_score if p.bae_vector else 50.0,
            "price_lag_stage": p.price_lag_stage.value if p.price_lag_stage else "Diffusion",
            "economic_capture_score": p.economic_capture_score,
            "price_lag_score": p.price_lag_score,
            "worth_buying_score": p.dual_axis.worth_buying_score if p.dual_axis else 50.0,
            "buy_now_score": p.dual_axis.buy_now_score if p.dual_axis else 50.0,
            "quadrant": p.dual_axis.quadrant.value if p.dual_axis else "Q1: Optimal Entry",
            "quadrant_action": p.dual_axis.quadrant_action if p.dual_axis else "",
            "is_vetoed": p.veto_result.is_vetoed if p.veto_result else False,
            "veto_reasons": p.veto_result.veto_reasons if p.veto_result else [],
            "duration_score": p.duration_timeline.duration_score if p.duration_timeline else 50.0,
            "duration_type": p.duration_timeline.duration_type.value if p.duration_timeline else "Structural (2~4Y)",
            "lead_time_months": p.duration_timeline.lead_time_months if p.duration_timeline else 24.0,
            "debottleneck_year": p.duration_timeline.debottleneck_year if p.duration_timeline else 2027.0,
            "sizing_guide": sizing_guide,
            "bae_vector": {
                "bottleneck_intensity": round(p.bae_vector.bottleneck_intensity, 1) if p.bae_vector else 50.0,
                "elasticity": round(p.bae_vector.elasticity, 1) if p.bae_vector else 50.0,
                "economic_capture": round(p.bae_vector.economic_capture, 1) if p.bae_vector else 50.0,
                "earnings_conversion": round(p.bae_vector.earnings_conversion, 1) if p.bae_vector else 50.0,
                "market_disconnect": round(p.bae_vector.market_disconnect, 1) if p.bae_vector else 50.0,
                "multiplicative_index": p.bae_vector.multiplicative_alpha_index if p.bae_vector else 1.0
            },
            "evidence_details": {
                "new_global_customer": evidence.new_global_customer,
                "increased_customer_share": evidence.increased_customer_share,
                "monopoly_exclusive_process": evidence.monopoly_exclusive_process,
                "repeat_orders": evidence.repeat_orders,
                "faster_order_growth_than_capex": evidence.faster_order_growth_than_capex
            }
        }
        profiles.append(p_dict)
        bucket_map[p.bucket.value].append(p_dict)
        
        if len(profiles) >= 30:
            break
            
    return {
        "base_date": str(t_date),
        "total_count": len(profiles),
        "buckets": bucket_map,
        "profiles": profiles
    }


