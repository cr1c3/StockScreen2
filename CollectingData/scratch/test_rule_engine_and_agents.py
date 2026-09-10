import sys
import os

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from rule_engine import RuleEngine
from agent_orchestrator import AgentOrchestrator

def test_pipeline():
    print("=" * 60)
    print(" 🤖 Adaptive Investment OS v5.0 Pipeline Verification")
    print("=" * 60)
    
    # 1. Initialize Rule Engine
    engine = RuleEngine()
    
    # 2. Filter Candidates for a test date
    # Based on the dataset, '2026-06-05' is the latest date
    test_date = "2026-06-05"
    print(f"\n⏳ Filtering candidates for Date: {test_date}...")
    candidates = engine.filter_candidates(test_date)
    
    if not candidates:
        print("⚠️ No candidates matched the policy filters or data was missing.")
        print("   Proceeding with a mock candidate to test the Agent orchestrator...")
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
        
    print(f"✅ Found {len(candidates)} candidates.")
    for cand in candidates[:3]:
        print(f"  → Ticker: {cand['Ticker']} (RS: {cand['RS_Score']}, Stage: {cand['Stage_Status']})")
        
    # 3. Initialize Agent Orchestrator
    print("\n🕸️ Initializing LangGraph Orchestrator...")
    orchestrator = AgentOrchestrator(policy=engine.policy)
    
    # 4. Execute Multi-Agent Pipeline
    print("🚀 Running LangGraph Core Agent state machine...")
    result = orchestrator.run_pipeline(test_date, candidates)
    
    # 5. Report results
    print("\n" + "=" * 60)
    print(" 📈 FINAL DECISION BOARD (Execution & Reasoning Audit)")
    print("=" * 60)
    
    exec_data = result.get("execution_data", {})
    reasoning_data = result.get("reasoning_data", {})
    
    for ticker, exec_res in exec_data.items():
        reason = reasoning_data.get(ticker, {})
        print(f"\nStock Ticker: {ticker}")
        print(f"  Action Signal : {exec_res['Signal']} (Entry: {exec_res['EntryPrice']:,} 원)")
        print(f"  Stop Loss     : {exec_res['StopLoss']:,} 원 ({exec_res['StopLossPct']:.1f}%)")
        print(f"  Target Price  : {exec_res['TargetPrice']:,} 원")
        print(f"  Position Sizing: {exec_res['PositionSizePct']}% of total account")
        print(f"  Catalyst Stars: {'★' * reason.get('CatalystStars', 3)}{'☆' * (5 - reason.get('CatalystStars', 3))} (Score: {reason.get('CatalystScore')})")
        print(f"  Reason Summary: {reason.get('CatalystSummary')}")
        print(f"  Thesis        : {reason.get('Thesis')}")
        print(f"  Antithesis    : {reason.get('Antithesis')}")
        print("-" * 50)
        
    print("\n🧠 LEARNING ENGINE AUDIT LOG:")
    print(f"  Status: {result.get('learning_data', {}).get('status')}")
    print(f"  Log: {result.get('learning_data', {}).get('recommendation')}")
    print("=" * 60)

if __name__ == "__main__":
    test_pipeline()
