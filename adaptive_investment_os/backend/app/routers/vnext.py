"""
AIOS vNext Router (Capital Flow, Kelly Position, Thesis Lifecycle, Meta Prompt API)
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.database import get_db
from app.capital_flow.capital_flow_engine import CapitalFlowEngine
from app.capital_flow.knowledge_graph import BottleneckEngine
from app.portfolio.thesis_lifecycle import ThesisLifecycleManager, ThesisStage
from app.portfolio.kelly_position_engine import KellyPositionEngine
from app.agents.aios_vnext_prompt import AIOSVNextOrchestrator, AIOS_VNEXT_SYSTEM_PROMPT

router = APIRouter(prefix="/api/vnext", tags=["vnext"])

flow_engine = CapitalFlowEngine()
bottleneck_engine = BottleneckEngine()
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
