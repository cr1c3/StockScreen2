from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from datetime import datetime
from typing import List

from app.database import get_db
from app.portfolio.backtester import BacktestEngine

router = APIRouter(prefix="/backtest", tags=["Backtester"])

class BacktestRequest(BaseModel):
    rule_name: str
    start_date: str  # YYYY-MM-DD
    end_date: str    # YYYY-MM-DD
    holding_days: int = 5
    capital: float = 100000000.0

@router.post("/run")
def run_backtest(req: BacktestRequest, db: Session = Depends(get_db)):
    """
    특정 기간 동안 특정 규칙으로 매매 시뮬레이션을 실행하고 성과 보고서를 리턴합니다.
    """
    backtester = BacktestEngine()
    
    try:
        start_date = datetime.strptime(req.start_date, "%Y-%m-%d").date()
        end_date = datetime.strptime(req.end_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
    if start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date must be before or equal to end_date")
        
    try:
        report = backtester.run_backtest(
            session=db,
            rule_name=req.rule_name,
            start_date=start_date,
            end_date=end_date,
            holding_days=req.holding_days,
            capital=req.capital
        )
        return report
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backtest execution failed: {e}")

class CompareRequest(BaseModel):
    rule_names: list[str]
    start_date: str
    end_date: str
    holding_days: int = 10
    capital: float = 100000000.0

@router.post("/compare")
def run_compare_backtest(req: CompareRequest, db: Session = Depends(get_db)):
    """
    여러 규칙(전략)을 동시에 백테스트하여 결과를 리턴합니다.
    (Beta Tracking을 위해 is_fallback=True 적용)
    """
    backtester = BacktestEngine()
    
    try:
        start_date = datetime.strptime(req.start_date, "%Y-%m-%d").date()
        end_date = datetime.strptime(req.end_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")
        
    if start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date must be before or equal to end_date")
        
    results = {}
    for rule in req.rule_names:
        try:
            report = backtester.run_backtest(
                session=db,
                rule_name=rule,
                start_date=start_date,
                end_date=end_date,
                holding_days=req.holding_days,
                capital=req.capital,
                is_fallback=True  # 헬스체크 제약 무시 (A/B 테스트용)
            )
            results[rule] = report
        except Exception as e:
            print(f"⚠️ [Compare API] {rule} failed: {e}")
            results[rule] = {"error": str(e), "summary": {}}
            
    return results


class SweepRequest(BaseModel):
    rule_name: str
    start_date: str
    end_date: str
    holding_days_list: List[int] = [5, 10, 15, 20]
    stop_loss_scales: List[float] = [0.75, 1.0, 1.25]
    target_scales: List[float] = [0.75, 1.0, 1.25]
    capital: float = 100000000.0
    is_fallback: bool = True


@router.post("/sweep")
def run_parameter_sweep(req: SweepRequest, db: Session = Depends(get_db)):
    """
    Rust Rayon 병렬 백테스트 엔진으로 다수 파라미터 조합을 동시 시뮬레이션해 순위표를 반환합니다.
    """
    if not req.holding_days_list or not req.stop_loss_scales or not req.target_scales:
        raise HTTPException(status_code=400, detail="Parameter grid lists must be non-empty")

    try:
        start_date = datetime.strptime(req.start_date, "%Y-%m-%d").date()
        end_date = datetime.strptime(req.end_date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")

    if start_date > end_date:
        raise HTTPException(status_code=400, detail="start_date must be before or equal to end_date")

    backtester = BacktestEngine()
    try:
        return backtester.sweep_parameters(
            session=db,
            rule_name=req.rule_name,
            start_date=start_date,
            end_date=end_date,
            holding_days_list=req.holding_days_list,
            stop_loss_scales=req.stop_loss_scales,
            target_scales=req.target_scales,
            capital=req.capital,
            is_fallback=req.is_fallback,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Sweep execution failed: {e}")
