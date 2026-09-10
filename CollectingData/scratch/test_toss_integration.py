import sys
import os

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from toss_client import TossClient
from agent_orchestrator import AgentOrchestrator

def test_toss_integration():
    print("=" * 60)
    print(" 🛒 Toss Securities Open API Integration Verification")
    print("=" * 60)
    
    # 1. Initialize Toss Client
    print("🔌 Initializing TossClient...")
    toss = TossClient()
    
    # 2. Test token retrieval
    print("🔑 Fetching Access Token...")
    token = toss.get_access_token()
    print(f"  → Access Token: {token[:12]}...")
    
    # 3. Test Account listing
    print("📂 Retrieving Account List...")
    accounts = toss.get_accounts()
    print(f"  → Accounts Found: {len(accounts)}")
    for acc in accounts:
        print(f"    - Seq: {acc.get('accountSeq')} | No: {acc.get('accountNo')} | Nickname: {acc.get('nickname')}")
        
    # 4. Test Holdings
    print("💼 Retrieving Holdings...")
    holdings = toss.get_holdings()
    overview = holdings.get("overview", {})
    items = holdings.get("items", [])
    print(f"  → Valuation: {overview.get('totalEvaluationAmount', 0.0):,} 원")
    print(f"  → Holdings Count: {len(items)}")
    for it in items:
        print(f"    - {it.get('stockName')} ({it.get('symbol')}): {it.get('quantity')} shares (Buy Price: {it.get('purchasePrice'):,} 원)")
        
    # 5. Test buying power
    print("💵 Retrieving Buying Power...")
    power = toss.get_buying_power()
    print(f"  → KRW Buying Power: {power.get('krwBuyingPower', 0.0):,} 원")
    
    # 6. Test direct order placement
    print("🛒 Placing Simulated Order...")
    order_res = toss.create_order(symbol="005930", side="BUY", order_type="MARKET", quantity=10)
    print(f"  → Order Response: ID={order_res.get('orderId')} | Status={order_res.get('status')}")
    
    # 7. Test integration via AgentOrchestrator
    print("\n🚀 Executing AgentOrchestrator pipeline (which triggers automatic order routing)...")
    orchestrator = AgentOrchestrator(policy={
        "decision_weights": {
            "technical_structure": 0.35
        },
        "risk_management": {
            "max_portfolio_allocation": 0.20,
            "default_stop_loss_atr_multiplier": 1.5
        }
    })
    
    candidates = [{
        "Ticker": "005930",
        "Close": 73000.0,
        "Change": 2.5,
        "Volume": 12000000,
        "Value": 876000000000,
        "RS_Score": 95,
        "Tightness": 0.82,
        "Volume_Dry_Up": True,
        "Stage_Status": 2,
        "ATR": 1800.0
    }]
    
    result = orchestrator.run_pipeline("2026-06-05", candidates)
    
    print("\n" + "=" * 60)
    print(" 📊 ORCHESTRATOR TRADING EXECUTION AUDIT")
    print("=" * 60)
    
    exec_data = result.get("execution_data", {}).get("005930", {})
    print(f"Ticker          : 005930")
    print(f"  Signal        : {exec_data.get('Signal')}")
    print(f"  Entry Price   : {exec_data.get('EntryPrice'):,} 원")
    print(f"  Stop Loss     : {exec_data.get('StopLoss'):,} 원")
    print(f"  Position Size : {exec_data.get('PositionSizePct')}%")
    print(f"  Toss Order ID : {exec_data.get('TossOrderId')}")
    print(f"  Toss Status   : {exec_data.get('TossOrderStatus')}")
    print("=" * 60)

if __name__ == "__main__":
    test_toss_integration()
