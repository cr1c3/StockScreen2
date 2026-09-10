import sys
import os
import polars as pl

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from config import DATA_DIR, SAVE_FORMAT
from database_manager import seed_sector_value_chain
from rag_service import RAGService
from agent_orchestrator import AgentOrchestrator

def test_rag():
    print("=" * 60)
    print(" 🕸️ RAG Context & Dialectical Reasoning Verification")
    print("=" * 60)
    
    # 1. Load sectors and attempt database seed (fails gracefully if DB is offline)
    sector_file = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if os.path.exists(sector_file):
        try:
            print("🌱 Loading sector list and seeding PostgreSQL...")
            df_s = pl.read_parquet(sector_file)
            seed_sector_value_chain(df_s)
        except Exception as e:
            print(f"⚠️ Seeding skipped: {e} (RAG fallback to local files will be tested)")
    else:
        print("⚠️ Sector Parquet file not found. Running tests on fallback mock dataset.")
        
    # 2. Test RAG Service
    print("\n🔗 Querying RAG Service for target stock (005930 - Samsung Electronics)...")
    rag = RAGService()
    ctx = rag.get_sector_context("005930")
    
    print("\n🔍 RETRIEVED RAG CONTEXT:")
    print(f"  Sector Name: {ctx['sector_name']}")
    print(f"  Description: {ctx['description']}")
    print(f"  Total Peers: {ctx['total_peers']}")
    print(f"  Peers (10) : {ctx['peers']}")
    
    # 3. Test Agent Pipeline execution
    print("\n🚀 Executing LangGraph Orchestrator with RAG enrichment...")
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
    print(" 📊 PEER-AWARE REASONING RESULTS")
    print("=" * 60)
    
    r_data = result.get("reasoning_data", {}).get("005930", {})
    print(f"Ticker: 005930")
    print(f"  Sector          : {r_data.get('Sector')}")
    print(f"  Total Peers     : {r_data.get('TotalPeers')}")
    print(f"  Peers Sample    : {r_data.get('Peers')[:3]}")
    print(f"  Catalyst Stars  : {'★' * r_data.get('CatalystStars', 3)}{'☆' * (5 - r_data.get('CatalystStars', 3))}")
    print(f"  Thesis Thesis   : {r_data.get('Thesis')}")
    print(f"  Antithesis Rebut: {r_data.get('Antithesis')}")
    print("=" * 60)

if __name__ == "__main__":
    test_rag()
