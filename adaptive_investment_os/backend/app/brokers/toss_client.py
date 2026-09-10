import httpx
import time
from typing import Dict, Any, List, Optional
import logging
from app.config import TOSS_CLIENT_ID, TOSS_CLIENT_SECRET, TOSS_ACCOUNT_SEQ

logger = logging.getLogger(__name__)

class TossClient:
    """Toss Securities Open API Client"""
    BASE_URL = "https://openapi.tossinvest.com"
    
    def __init__(self, client_id: str = None, client_secret: str = None, account_seq: str = None):
        self.client_id = client_id or TOSS_CLIENT_ID
        self.client_secret = client_secret or TOSS_CLIENT_SECRET
        self.account_seq = account_seq or TOSS_ACCOUNT_SEQ
        
        self._access_token: str = None
        self._token_expires_at: float = 0
        self.client = httpx.Client(base_url=self.BASE_URL, timeout=10.0)

    def _get_token(self) -> str:
        """Fetch or return cached OAuth 2.0 access token."""
        if self._access_token and time.time() < self._token_expires_at:
            return self._access_token

        logger.info("Requesting new Toss OAuth 2.0 token...")
        response = self.client.post(
            "/oauth2/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
        
        if response.status_code != 200:
            logger.error(f"Failed to get token: {response.text}")
            response.raise_for_status()

        data = response.json()
        self._access_token = data.get("access_token")
        expires_in = data.get("expires_in", 3600)
        # Refresh 5 minutes before expiry
        self._token_expires_at = time.time() + expires_in - 300
        
        logger.info("Successfully fetched new OAuth token.")
        return self._access_token

    def _get_headers(self, requires_account: bool = False) -> dict:
        headers = {
            "Authorization": f"Bearer {self._get_token()}",
            "Accept": "application/json"
        }
        if requires_account:
            if not self.account_seq:
                raise ValueError("X-Tossinvest-Account (account_seq) is required for this endpoint.")
            headers["X-Tossinvest-Account"] = str(self.account_seq)
        return headers

    def _handle_response(self, response: httpx.Response) -> Dict[str, Any]:
        """Handles HTTP responses and rate limiting (429)."""
        if response.status_code == 429:
            retry_after = int(response.headers.get("Retry-After", "1"))
            logger.warning(f"Rate limit exceeded (429). Retrying after {retry_after} seconds.")
            time.sleep(retry_after)
            # Raise exception to allow upper layer retries or let it bubble up
            response.raise_for_status()
            
        if response.status_code >= 400:
            logger.error(f"Toss API Error [{response.status_code}]: {response.text}")
            response.raise_for_status()
            
        return response.json()

    def get_accounts(self) -> Dict[str, Any]:
        """GET /api/v1/accounts"""
        response = self.client.get("/api/v1/accounts", headers=self._get_headers(requires_account=False))
        return self._handle_response(response)

    def get_holdings(self) -> Dict[str, Any]:
        """GET /api/v1/holdings"""
        response = self.client.get("/api/v1/holdings", headers=self._get_headers(requires_account=True))
        return self._handle_response(response)

    def get_prices(self, symbols: List[str]) -> Dict[str, Any]:
        """GET /api/v1/prices"""
        symbols_str = ",".join(symbols)
        response = self.client.get(f"/api/v1/prices?symbols={symbols_str}", headers=self._get_headers())
        return self._handle_response(response)
        
    def get_buying_power(self) -> Dict[str, Any]:
        """GET /api/v1/buying-power"""
        response = self.client.get("/api/v1/buying-power", headers=self._get_headers(requires_account=True))
        return self._handle_response(response)
