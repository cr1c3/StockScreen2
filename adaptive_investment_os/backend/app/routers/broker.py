from fastapi import APIRouter, HTTPException, Depends
from typing import Dict, Any
import logging

from app.brokers.toss_client import TossClient

router = APIRouter(prefix="/api/broker", tags=["broker"])
logger = logging.getLogger(__name__)

# Dependency to get TossClient instance
def get_toss_client():
    try:
        return TossClient()
    except Exception as e:
        logger.error(f"Failed to initialize TossClient: {e}")
        raise HTTPException(status_code=500, detail="Failed to initialize broker client")

@router.get("/accounts", response_model=Dict[str, Any])
async def get_accounts(client: TossClient = Depends(get_toss_client)):
    """Fetch all accounts for the user."""
    try:
        return client.get_accounts()
    except Exception as e:
        logger.error(f"Error fetching accounts: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/holdings", response_model=Dict[str, Any])
async def get_holdings(client: TossClient = Depends(get_toss_client)):
    """Fetch holdings for the default account."""
    try:
        return client.get_holdings()
    except Exception as e:
        logger.error(f"Error fetching holdings: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/buying-power", response_model=Dict[str, Any])
async def get_buying_power(client: TossClient = Depends(get_toss_client)):
    """Fetch buying power for the default account."""
    try:
        return client.get_buying_power()
    except Exception as e:
        logger.error(f"Error fetching buying power: {e}")
        raise HTTPException(status_code=500, detail=str(e))
