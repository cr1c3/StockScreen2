"""
AIOS vNext Router (Capital Flow, Kelly Position, Thesis Lifecycle, Meta Prompt API)
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.database import get_db
from app.capital_flow.capital_flow_engine import CapitalFlowEngine
from app.capital_flow.knowledge_graph import BottleneckEngine, ConstraintKnowledgeGraph
from app.models.qas import (
    BAEEngine, HardwareAlphaParams, LogisticsAlphaParams, IndustryDomainEnum,
    BAEAlphaVector, PriceLagStageEnum
)
from app.portfolio.thesis_lifecycle import ThesisLifecycleManager, ThesisStage
from app.portfolio.kelly_position_engine import KellyPositionEngine
from app.agents.aios_vnext_prompt import AIOSVNextOrchestrator, AIOS_VNEXT_SYSTEM_PROMPT

router = APIRouter(prefix="/api/vnext", tags=["vnext"])

flow_engine = CapitalFlowEngine()
bottleneck_engine = BottleneckEngine()
constraint_graph = ConstraintKnowledgeGraph()
thesis_manager = ThesisLifecycleManager()
kelly_engine = KellyPositionEngine()
aios_orchestrator = AIOSVNextOrchestrator()


class VNextAnalyzeRequest(BaseModel):
    ticker: str
    target_date: Optional[str] = "2026-07-20"


class KellySizingRequest(BaseModel):
    win_rate: float # 0.0 ~ 1.0
    win_loss_ratio: float # e.g. 2.0
    volatility: float # e.g. 0.25 (25%)
    correlation: Optional[float] = 0.20


class ThesisCreateRequest(BaseModel):
    thesis_id: str
    ticker: str
    title: str
    hypothesis: str
    leading_indicators: List[str]
    confirmation_criteria: List[str]
    invalidation_rules: List[str]


class ThesisUpdateStageRequest(BaseModel):
    new_stage: str
    reason: str


@router.post("/analyze")
def analyze_vnext_endpoint(req: VNextAnalyzeRequest, db: Session = Depends(get_db)):
    """
    Run full 14-Step AIOS vNext Analysis for a given ticker & market state.
    """
    try:
        flow_res = flow_engine.evaluate_capital_flow(req.ticker)
        bottleneck_res = bottleneck_engine.calculate_bottleneck_score(req.ticker, {})
        kelly_res = kelly_engine.compute_position_sizing(0.58, 2.1, 0.22)
        harvest_res = kelly_engine.evaluate_volatility_harvest(0.18, 0.22)

        return {
            "ticker": req.ticker,
            "capital_flow": flow_res,
            "bottleneck": bottleneck_res,
            "kelly_sizing": kelly_res,
            "volatility_harvest": harvest_res,
            "aios_prompt_spec": AIOS_VNEXT_SYSTEM_PROMPT.strip()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AIOS vNext analysis failed: {e}")


@router.post("/kelly")
def calculate_kelly_endpoint(req: KellySizingRequest):
    """
    Computes Fractional Kelly Position Sizing and Volatility Harvesting Score.
    """
    try:
        sizing = kelly_engine.compute_position_sizing(req.win_rate, req.win_loss_ratio, req.volatility)
        harvest = kelly_engine.evaluate_volatility_harvest(req.correlation or 0.20, req.volatility)
        return {
            "sizing": sizing,
            "harvest": harvest
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Kelly calculation failed: {e}")


@router.post("/thesis")
def create_thesis_endpoint(req: ThesisCreateRequest):
    """
    Creates a new Investment Thesis in the Lifecycle Engine.
    """
    try:
        res = thesis_manager.create_thesis(
            req.thesis_id, req.ticker, req.title, req.hypothesis,
            req.leading_indicators, req.confirmation_criteria, req.invalidation_rules
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Thesis creation failed: {e}")


@router.get("/thesis")
def list_theses_endpoint():
    """
    Lists all Investment Theses and their current Lifecycle states.
    """
    return thesis_manager.list_all()


@router.patch("/thesis/{thesis_id}/stage")
def update_thesis_stage_endpoint(thesis_id: str, req: ThesisUpdateStageRequest):
    """
    Updates the stage of an Investment Thesis (Hypothesis -> Leading Indicators -> Confirmation -> Scaling -> Invalidation).
    """
    thesis = thesis_manager._theses.get(thesis_id)
    if not thesis:
        raise HTTPException(status_code=440, detail="Thesis not found")
    try:
        new_stage_enum = ThesisStage(req.new_stage)
        res = thesis.update_stage(new_stage_enum, req.reason)
        return res
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid stage: {req.new_stage}")


# ==========================================
# QAS v4.0 / BAE (Bottleneck Alpha Engine) APIs
# ==========================================

@router.get("/bae/graph")
def get_bae_knowledge_graph():
    """
    QAS v4.0 Constraint-Driven Knowledge Graph 노드 및 엣지 전체 데이터 반환
    """
    return constraint_graph.get_all_graph_data()


@router.get("/bae/path/{ticker}")
def get_bae_causal_path(ticker: str):
    """
    특정 종목 티커/이름 기준 Event -> Constraint -> Bottleneck -> Variable -> Company 인과 경로 추적
    """
    paths = constraint_graph.trace_event_to_company_paths(ticker)
    return {
        "ticker": ticker,
        "total_paths": len(paths),
        "paths": paths
    }


class BAESimulateRequest(BaseModel):
    scenario: str # "hbm_cube_prober", "power_transformer", "tanker_ton_mile"
    params: Optional[Dict[str, Any]] = None


@router.post("/bae/simulate")
def simulate_bae_alpha(req: BAESimulateRequest):
    """
    산업별 병목 및 톤마일 시나리오 실시간 시뮬레이션
    """
    p = req.params or {}
    if req.scenario == "hbm_cube_prober":
        hw_params = HardwareAlphaParams(
            delta_q=p.get("delta_q", 0.30),
            delta_intensity=p.get("delta_intensity", 0.25),
            time_multiplier=p.get("time_multiplier", 2.5),
            asp_capture=p.get("asp_capture", 0.40),
            market_share_gain=p.get("market_share_gain", 0.15),
            earnings_conversion=p.get("earnings_conversion", 0.85),
            price_lag=p.get("price_lag", 1.30)
        )
        res = BAEEngine.calculate_hardware_alpha(hw_params)
        res["ticker"] = "089030"
        res["company_name"] = "테크윙"
        res["scenario_title"] = "HBM4 16단 적층 테스트 타임 병목 & 큐브 프로버 독점 수혜"
        res["paths"] = constraint_graph.trace_event_to_company_paths("089030")
        dual = BAEEngine.compute_dual_axis(
            economic_capture=88.0,
            bottleneck_intensity=90.0,
            duration_score=80.0,
            market_disconnect=85.0,
            technical_state=80.0,
            earnings_conversion=85.0
        )
        veto = BAEEngine.evaluate_veto_conditions(88.0, 85.0, 85.0, 80.0, 60.0)
        res["dual_axis"] = dual.__dict__
        res["veto_result"] = veto.__dict__
        res["timeline"] = {
            "duration_type": "Structural (2~4Y)",
            "lead_time_months": 24.0,
            "debottleneck_year": 2027.0,
            "duration_score": 80.0
        }
        return res

    elif req.scenario == "power_transformer":
        hw_params = HardwareAlphaParams(
            delta_q=p.get("delta_q", 0.25),
            delta_intensity=p.get("delta_intensity", 0.30),
            time_multiplier=p.get("time_multiplier", 1.8),
            asp_capture=p.get("asp_capture", 0.50),
            market_share_gain=p.get("market_share_gain", 0.10),
            earnings_conversion=p.get("earnings_conversion", 0.90),
            price_lag=p.get("price_lag", 1.15)
        )
        res = BAEEngine.calculate_hardware_alpha(hw_params)
        res["ticker"] = "267260"
        res["company_name"] = "HD현대일렉트릭"
        res["scenario_title"] = "AI 데이터센터 초고압 변압기 4년 리드타임 & 판가 전가"
        res["paths"] = constraint_graph.trace_event_to_company_paths("267260")
        dual = BAEEngine.compute_dual_axis(
            economic_capture=95.0,
            bottleneck_intensity=96.0,
            duration_score=92.0,
            market_disconnect=42.0,
            technical_state=88.0,
            earnings_conversion=90.0
        )
        veto = BAEEngine.evaluate_veto_conditions(95.0, 90.0, 42.0, 88.0, 75.0)
        res["dual_axis"] = dual.__dict__
        res["veto_result"] = veto.__dict__
        res["timeline"] = {
            "duration_type": "Chronic (5Y+)",
            "lead_time_months": 48.0,
            "debottleneck_year": 2028.5,
            "duration_score": 92.0
        }
        return res

    elif req.scenario == "tanker_ton_mile":
        log_params = LogisticsAlphaParams(
            delta_demand=p.get("delta_demand", 0.10),
            ton_mile=p.get("ton_mile", 1.30),
            fleet_utilization=p.get("fleet_utilization", 0.95),
            capacity_constraint=p.get("capacity_constraint", 0.90),
            rate_elasticity=p.get("rate_elasticity", 2.5),
            operating_leverage=p.get("operating_leverage", 1.8),
            price_lag=p.get("price_lag", 1.30)
        )
        res = BAEEngine.calculate_logistics_alpha(log_params)
        res["ticker"] = "BWET"
        res["company_name"] = "BWET (BW Epic Kosan)"
        res["scenario_title"] = "홍해 수에즈 운하 우회에 따른 톤마일 +30% & 운임 탄력성 폭등"
        res["paths"] = constraint_graph.trace_event_to_company_paths("BWET")
        dual = BAEEngine.compute_dual_axis(
            economic_capture=72.0,
            bottleneck_intensity=82.0,
            duration_score=50.0,
            market_disconnect=75.0,
            technical_state=78.0,
            earnings_conversion=70.0
        )
        veto = BAEEngine.evaluate_veto_conditions(72.0, 70.0, 75.0, 78.0, 55.0)
        res["dual_axis"] = dual.__dict__
        res["veto_result"] = veto.__dict__
        res["timeline"] = {
            "duration_type": "Cyclical (1~2Y)",
            "lead_time_months": 12.0,
            "debottleneck_year": 2026.5,
            "duration_score": 50.0
        }
        return res

    else:
        raise HTTPException(status_code=400, detail=f"Unknown scenario: {req.scenario}")

