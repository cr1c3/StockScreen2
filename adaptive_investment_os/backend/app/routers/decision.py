from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import decision_engine, portfolio_tracker

router = APIRouter(prefix="/api/decision", tags=["Decision"])


class BuyPositionRequest(BaseModel):
    ticker: str
    quantity: int
    entry_price: float
    stop_loss: float
    first_target: Optional[float] = None
    entry_date: Optional[str] = None
    sector: Optional[str] = None
    capital: float = 100_000_000.0


class PartialExitRequest(BaseModel):
    exit_price: float
    exit_date: Optional[str] = None
    capital: float = 100_000_000.0
    notes: str = ""


class ClosePositionRequest(BaseModel):
    exit_price: float
    exit_date: Optional[str] = None
    capital: float = 100_000_000.0
    reason: str = ""


class WalkForwardRequest(BaseModel):
    capital: float = 100_000_000.0


def _parse_date(date_str: Optional[str]):
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")


@router.get("/today")
def get_today_decision(
    capital: float = Query(100_000_000.0, ge=1_000_000.0),
    target_date: Optional[str] = Query(None),
    sync_flow: bool = Query(True),
    db: Session = Depends(get_db),
):
    t_date = _parse_date(target_date)
    try:
        return decision_engine.get_daily_decision_brief(
            db=db,
            capital=capital,
            target_date=t_date,
            sync_flow=sync_flow,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Decision engine failed: {e}")


@router.get("/positions")
def get_positions(
    capital: float = Query(100_000_000.0, ge=1_000_000.0),
    target_date: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    t_date = _parse_date(target_date)
    return portfolio_tracker.get_portfolio_overview(db=db, total_capital=capital, target_date=t_date)


@router.post("/positions")
def add_position(req: BuyPositionRequest, db: Session = Depends(get_db)):
    e_date = _parse_date(req.entry_date)
    try:
        return portfolio_tracker.record_buy(
            db=db,
            ticker=req.ticker,
            quantity=req.quantity,
            entry_price=req.entry_price,
            stop_loss=req.stop_loss,
            first_target=req.first_target,
            entry_date=e_date,
            sector=req.sector,
            total_capital=req.capital,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/positions/{ticker}/partial-exit")
def partial_exit_position(ticker: str, req: PartialExitRequest, db: Session = Depends(get_db)):
    e_date = _parse_date(req.exit_date)
    try:
        return portfolio_tracker.record_partial_exit(
            db=db,
            ticker=ticker,
            exit_price=req.exit_price,
            exit_date=e_date,
            total_capital=req.capital,
            notes=req.notes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/positions/{ticker}/close")
def close_open_position(ticker: str, req: ClosePositionRequest, db: Session = Depends(get_db)):
    e_date = _parse_date(req.exit_date)
    try:
        return portfolio_tracker.close_position(
            db=db,
            ticker=ticker,
            exit_price=req.exit_price,
            exit_date=e_date,
            total_capital=req.capital,
            reason=req.reason,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/validate-walkforward")
def validate_walkforward(req: WalkForwardRequest, db: Session = Depends(get_db)):
    try:
        return decision_engine.run_walkforward_validation(db=db, capital=req.capital)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Walk-forward validation failed: {e}")


@router.post("/refresh-features")
def refresh_features(db: Session = Depends(get_db)):
    try:
        return decision_engine.refresh_missing_features(db=db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Feature refresh failed: {e}")
