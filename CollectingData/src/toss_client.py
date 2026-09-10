import time
import requests
import json
from config import TOSS_CLIENT_ID, TOSS_CLIENT_SECRET, TOSS_ACCOUNT_SEQ

class TossClient:
    def __init__(self, client_id=TOSS_CLIENT_ID, client_secret=TOSS_CLIENT_SECRET, account_seq=TOSS_ACCOUNT_SEQ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.account_seq = account_seq
        self.base_url = "https://openapi.tossinvest.com"
        
        # Token cache
        self.access_token = None
        self.token_expiry = 0
        
        # Determine if running in mock mode
        self.is_mock = (self.client_id == "mock_id" or self.client_secret == "mock_secret")
        if self.is_mock:
            print("⚠️ [TossClient] Running in MOCK mode. Real API requests will be simulated.")
            
    def _get_headers(self, requires_account=False):
        """Helper to generate headers for Toss OpenAPI calls."""
        if self.is_mock:
            return {}
            
        token = self.get_access_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json"
        }
        if requires_account:
            headers["X-Tossinvest-Account"] = str(self.account_seq)
            
        return headers

    def get_access_token(self):
        """
        Retrieves OAuth2 access token.
        Caches the token and automatically requests a new one if expired.
        """
        if self.is_mock:
            return "mock_access_token"
            
        # Return cached token if valid (using 60s buffer)
        if self.access_token and time.time() < self.token_expiry - 60:
            return self.access_token
            
        url = f"{self.base_url}/oauth2/token"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded"
        }
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }
        
        try:
            print("🔄 [TossClient] Requesting new OAuth2 Access Token...")
            response = requests.post(url, headers=headers, data=data)
            
            # Handle rate limit
            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 5))
                print(f"⚠️ [TossClient] Rate limit hit. Retrying token request after {retry_after}s...")
                time.sleep(retry_after)
                return self.get_access_token()
                
            response.raise_for_status()
            res_data = response.json()
            
            self.access_token = res_data.get("access_token")
            # Expires in seconds
            expires_in = int(res_data.get("expires_in", 3600))
            self.token_expiry = time.time() + expires_in
            
            print("✅ [TossClient] OAuth2 Token issued successfully.")
            return self.access_token
            
        except Exception as e:
            print(f"❌ [TossClient] Token issuance failed: {e}")
            raise e

    def get_accounts(self):
        """Retrieves list of user accounts."""
        if self.is_mock:
            return [{
                "accountSeq": 1,
                "accountNo": "123-456-7890",
                "accountType": "GENERAL",
                "nickname": "Toss Mock Account"
            }]
            
        url = f"{self.base_url}/api/v1/accounts"
        try:
            response = requests.get(url, headers=self._get_headers(requires_account=False))
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"❌ [TossClient] Failed to retrieve accounts: {e}")
            return []

    def get_holdings(self):
        """Retrieves currently held stocks and asset valuation."""
        if self.is_mock:
            return {
                "overview": {
                    "totalEvaluationAmount": 15000000.0,
                    "totalProfitLoss": 450000.0,
                    "totalProfitLossRate": 3.09
                },
                "items": [
                    {
                        "symbol": "005930",
                        "stockName": "삼성전자",
                        "quantity": 100,
                        "purchasePrice": 72500.0,
                        "currentPrice": 73000.0,
                        "evaluationAmount": 7300000.0,
                        "profitLoss": 50000.0,
                        "profitLossRate": 0.69
                    },
                    {
                        "symbol": "000660",
                        "stockName": "SK하이닉스",
                        "quantity": 50,
                        "purchasePrice": 142000.0,
                        "currentPrice": 150000.0,
                        "evaluationAmount": 7500000.0,
                        "profitLoss": 400000.0,
                        "profitLossRate": 5.63
                    }
                ]
            }
            
        url = f"{self.base_url}/api/v1/holdings"
        try:
            response = requests.get(url, headers=self._get_headers(requires_account=True))
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"❌ [TossClient] Failed to retrieve holdings: {e}")
            return {"overview": {}, "items": []}

    def get_buying_power(self):
        """Retrieves buying power details."""
        if self.is_mock:
            return {
                "krwBuyingPower": 5000000.0,
                "usdBuyingPower": 3500.0
            }
            
        url = f"{self.base_url}/api/v1/buying-power"
        try:
            response = requests.get(url, headers=self._get_headers(requires_account=True))
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"❌ [TossClient] Failed to retrieve buying power: {e}")
            return {"krwBuyingPower": 0.0, "usdBuyingPower": 0.0}

    def create_order(self, symbol: str, side: str, order_type: str, quantity: float, price: float = None):
        """
        Places a buy/sell stock order.
        - symbol: Stock ticker (e.g. "005930" or "AAPL")
        - side: "BUY" or "SELL"
        - order_type: "LIMIT" or "MARKET"
        - quantity: Number of shares
        - price: Limit price (required if order_type is "LIMIT")
        """
        if self.is_mock:
            order_id = f"mock-order-{int(time.time())}"
            print(f"🛒 [TossClient] Mock Order Sent: {side} {quantity} shares of {symbol} at {price or 'MARKET'} price.")
            return {
                "orderId": order_id,
                "clientOrderId": f"client-{order_id}",
                "status": "FILLED" if order_type == "MARKET" else "ACCEPTED",
                "symbol": symbol,
                "side": side,
                "orderType": order_type,
                "quantity": quantity,
                "price": price
            }
            
        url = f"{self.base_url}/api/v1/orders"
        
        # Build payload
        payload = {
            "symbol": symbol,
            "side": side,
            "orderType": order_type,
            "quantity": float(quantity),
            "clientOrderId": f"cli-{int(time.time() * 1000)}"
        }
        if order_type == "LIMIT":
            if price is None:
                raise ValueError("Price is required for LIMIT orders.")
            payload["price"] = float(price)
            
        try:
            headers = self._get_headers(requires_account=True)
            headers["Content-Type"] = "application/json"
            
            response = requests.post(url, headers=headers, json=payload)
            
            # Handle rate limits
            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 3))
                print(f"⚠️ [TossClient] Order rate limit hit. Retrying in {retry_after}s...")
                time.sleep(retry_after)
                return self.create_order(symbol, side, order_type, quantity, price)
                
            response.raise_for_status()
            return response.json()
            
        except Exception as e:
            print(f"❌ [TossClient] Order placement failed: {e}")
            if hasattr(e, 'response') and e.response is not None:
                print(f"  → Server Error Details: {e.response.text}")
            raise e
            
    def get_prices(self, symbols: list) -> dict:
        """
        Fetches current price for list of symbols.
        - symbols: List of ticker strings.
        """
        if self.is_mock:
            # Simulated pricing
            prices = {}
            for sym in symbols:
                prices[sym] = {"currentPrice": 73000.0 if sym == "005930" else 150000.0}
            return prices
            
        symbols_str = ",".join(symbols)
        url = f"{self.base_url}/api/v1/prices?symbols={symbols_str}"
        
        try:
            response = requests.get(url, headers=self._get_headers(requires_account=False))
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"❌ [TossClient] Failed to retrieve current prices: {e}")
            return {}
