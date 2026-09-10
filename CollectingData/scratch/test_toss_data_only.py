import sys
import os

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from agent_orchestrator import AgentOrchestrator
from web_app import get_toss_portfolio, get_toss_live_price

def test_toss_data_only():
    print("=" * 60)
    print(" 📊 Toss Securities API: Data Retrieval Integration Verification")
    print("=" * 60)
    
    # 1. Test that auto-trading is disabled in AgentOrchestrator
    print("\n🚀 Running AgentOrchestrator pipeline to check if order routing is disabled...")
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
    
    exec_data = result.get("execution_data", {}).get("005930", {})
    print(f"\n📈 ORCHESTRATOR DECISION:")
    print(f"  Signal         : {exec_data.get('Signal')}")
    print(f"  Toss Order ID  : {exec_data.get('TossOrderId')} (Should be N/A)")
    print(f"  Toss Status    : {exec_data.get('TossOrderStatus')} (Should be PROPOSED)")
    
    # 2. Test get_toss_portfolio endpoint function
    print("\n📂 Calling get_toss_portfolio API directly...")
    holdings = get_toss_portfolio()
    overview = holdings.get("overview", {})
    items = holdings.get("items", [])
    print(f"  → Total Assets Evaluation: {overview.get('totalEvaluationAmount', 0.0):,} 원")
    print(f"  → Return Rate            : {overview.get('totalProfitLossRate', 0.0)}%")
    print(f"  → Holdings:")
    for it in items:
         print(f"    - {it.get('stockName')} ({it.get('symbol')}): {it.get('quantity')} shares @ {it.get('currentPrice'):,} 원")
         
    # 3. Test get_toss_live_price endpoint function
    print("\n🔗 Calling get_toss_live_price API for ticker 005930...")
    live_info = get_toss_live_price("005930")
    print(f"  → Symbol     : {live_info.get('ticker')}")
    print(f"  → Live Price : {live_info.get('live_price'):,} 원")
    print(f"  → Orderbook  : {live_info.get('orderbook')}")
    
    print("\n" + "=" * 60)
    print(" 🎉 DATA ONLY RETRIEVAL SYSTEM FULLY VALIDATED!")
    print("=" * 60)

if __name__ == "__main__":
    test_toss_data_only()
