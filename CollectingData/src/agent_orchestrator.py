import os
import json
from typing import TypedDict, List, Dict, Any
from langgraph.graph import StateGraph, END

# Define the state schema shared between all nodes
class AgentState(TypedDict):
    base_date: str
    candidates: List[Dict[str, Any]]
    research_data: Dict[str, Any]
    reasoning_data: Dict[str, Any]
    execution_data: Dict[str, Any]
    learning_data: Dict[str, Any]
    policy: Dict[str, Any]

# --- 1. RESEARCH AGENT NODE ---
def research_node(state: AgentState) -> Dict[str, Any]:
    print("🔍 [Research Agent] Scanning and enriching quantitative statistics...")
    candidates = state.get("candidates", [])
    policy = state.get("policy", {})
    
    # Enrich candidates with basic weights/stats
    research_results = {}
    for cand in candidates:
        ticker = cand["Ticker"]
        # Score the technical strength based on RS and Tightness
        tech_weight = float(policy.get("decision_weights", {}).get("technical_structure", 0.35))
        tech_score = cand["RS_Score"] * (1.0 - cand["Tightness"] / 2.0)
        
        research_results[ticker] = {
            "Ticker": ticker,
            "Close": cand["Close"],
            "RS_Score": cand["RS_Score"],
            "Tightness": cand["Tightness"],
            "Stage_Status": cand["Stage_Status"],
            "ATR": cand["ATR"],
            "TechScore": round(tech_score, 1),
            "TechnicalWeight": tech_weight
        }
        
    return {"research_data": research_results}

# --- 2. REASONING AGENT NODE ---
def reasoning_node(state: AgentState) -> Dict[str, Any]:
    print("🧠 [Reasoning Agent] Evaluating live catalyst news & generating counter-arguments...")
    research_data = state.get("research_data", {})
    
    # Import scraper and RAG service
    from strategy_metascore import fetch_naver_news_titles, analyze_catalyst
    from rag_service import RAGService
    
    rag = RAGService()
    reasoning_results = {}
    
    for ticker, res in research_data.items():
        # Fetch RAG Context (Sector name, description, peers)
        rag_context = rag.get_sector_context(ticker)
        sector_name = rag_context.get("sector_name", "기타")
        peers = rag_context.get("peers", [])
        total_peers = rag_context.get("total_peers", 0)
        
        # Live news scrap
        titles = fetch_naver_news_titles(ticker)
        # Live analyze
        catalyst = analyze_catalyst(ticker, titles)
        
        # Dialectical Tool: Thesis vs Antithesis (Counter-evidence) with RAG context
        score = catalyst["score"]
        peer_sample_str = ", ".join(peers[:3]) if peers else "N/A"
        
        if score >= 75:
            thesis = f"Strong operational breakout with positive catalyst triggers in the '{sector_name}' sector. Shows high relative strength compared to {total_peers} peers."
            antithesis = f"Overextended breakout. Sector risk for '{sector_name}' remains high. Check index correlation with peers: {peer_sample_str}."
        elif score >= 50:
            thesis = f"Moderate momentum in '{sector_name}' sector. Stabilizing indicators."
            antithesis = f"Lacks heavy volume breakout momentum. Sector peers ({peer_sample_str}) are showing mixed direction; rotation risk is high."
        else:
            thesis = f"Weak news momentum for '{sector_name}' stock."
            antithesis = f"Underlying trend is stagnant; peer stocks ({peer_sample_str}) show negative correlation, suggesting potential breakdown."
            
        reasoning_results[ticker] = {
            "Sector": sector_name,
            "Peers": peers,
            "TotalPeers": total_peers,
            "CatalystScore": score,
            "CatalystSummary": catalyst["summary"],
            "CatalystStars": catalyst["star_rating"],
            "Thesis": thesis,
            "Antithesis": antithesis
        }
        
    return {"reasoning_data": reasoning_results}

# --- 3. EXECUTION AGENT NODE ---
def execution_node(state: AgentState) -> Dict[str, Any]:
    print("⚡ [Execution Agent] Sizing positions and calculating ATR risk stop-loss...")
    research_data = state.get("research_data", {})
    policy = state.get("policy", {})
    
    risk_mgmt = policy.get("risk_management", {})
    max_alloc = float(risk_mgmt.get("max_portfolio_allocation", 0.20))
    atr_mult = float(risk_mgmt.get("default_stop_loss_atr_multiplier", 1.5))
    
    execution_results = {}
    for ticker, r_data in research_data.items():
        close = r_data["Close"]
        atr = r_data["ATR"]
        
        # Calculate ATR Stop & Sizing
        if atr > 0 and close > 0:
            stop_loss = round(close - (atr * atr_mult))
            target = round(close + (atr * atr_mult * 2.0)) # RRR 2:1
            stop_pct = ((close - stop_loss) / close) * 100
            
            # Position Sizing = 1% total capital risk / stop_pct
            # Example: 1% risk limit. If stop is 8%, position is 1/8 = 12.5% of account size
            raw_size = 1.0 / (stop_pct / 100.0) if stop_pct > 0 else 10.0
            position_size_pct = round(min(raw_size, max_alloc * 100.0), 1)
        else:
            stop_loss = round(close * 0.92) # 8% default stop
            target = round(close * 1.16)     # 16% default target
            stop_pct = 8.0
            position_size_pct = round(max_alloc * 100.0, 1)
            
        # Determine signal based on ATR risk profile
        signal = "BUY" if stop_pct <= 10.0 else "HOLD" # Refuse buy if risk is too high
        
        # --- PROPOSED TRADE LOGGING & JOURNAL INTEGRATION ---
        order_status = "PROPOSED"
        order_id = "N/A"
        if signal == "BUY":
            try:
                # Sizing quantity: Assume a simulated account size of 10,000,000 KRW
                simulated_account_size = 10000000.0
                allocated_funds = simulated_account_size * (position_size_pct / 100.0)
                quantity = max(1, int(allocated_funds / close))
                
                print(f"💡 [Execution proposal] BUY recommendation for {ticker}: {quantity} shares @ {close} KRW...")
                
                # Log transaction to PostgreSQL trade_journal as a draft/proposed trade
                from database_manager import get_connection, release_connection
                conn = None
                try:
                    conn = get_connection()
                    cursor = conn.cursor()
                    
                    # Fetch first policy_id
                    cursor.execute("SELECT policy_id FROM decision_weights LIMIT 1;")
                    policy_row = cursor.fetchone()
                    policy_id = policy_row[0] if policy_row else None
                    
                    # Insert into trade_journal
                    cursor.execute("""
                        INSERT INTO trade_journal (
                            ticker, policy_id, entry_date, entry_price, position_size_pct,
                            technical_score_at_buy, fundamental_score_at_buy, supply_demand_score_at_buy,
                            user_notes
                        ) VALUES (%s, %s, CURRENT_DATE, %s, %s, %s, 0, 0, %s);
                    """, (ticker, policy_id, close, position_size_pct, int(r_data.get("TechScore", 80)), "Proposed trade candidate. Auto-trading disabled."))
                    conn.commit()
                    print(f"📝 [Trade Journal] Logged proposed buy transaction in PostgreSQL for {ticker}.")
                except Exception as db_err:
                    print(f"⚠️ [Trade Journal] Skipped database logging (DB offline): {db_err}")
                finally:
                    if conn:
                        release_connection(conn)
            except Exception as trade_err:
                print(f"❌ [Execution] Proposal calculation failed: {trade_err}")
        
        execution_results[ticker] = {
            "Signal": signal,
            "EntryPrice": close,
            "StopLoss": stop_loss,
            "TargetPrice": target,
            "StopLossPct": round(stop_pct, 1),
            "PositionSizePct": position_size_pct,
            "TossOrderId": order_id,
            "TossOrderStatus": order_status
        }
        
    return {"execution_data": execution_results}

# --- 4. LEARNING AGENT NODE ---
def learning_node(state: AgentState) -> Dict[str, Any]:
    print("📈 [Learning Agent] Inspecting error logs and logging weight adjustments...")
    policy = state.get("policy", {})
    
    # Mocking learning recommendation - checks current weights and outputs recommendations
    weights = policy.get("decision_weights", {})
    
    learning_results = {
        "status": "Audit Complete",
        "current_weights": weights,
        "recommendation": "Technical Structure remains top factor. Keep current policy weights."
    }
    
    return {"learning_data": learning_results}

# --- COMPILE STATE GRAPH ---
def build_agent_graph():
    workflow = StateGraph(AgentState)
    
    # Register Nodes
    workflow.add_node("research", research_node)
    workflow.add_node("reasoning", reasoning_node)
    workflow.add_node("execution", execution_node)
    workflow.add_node("learning", learning_node)
    
    # Establish Edges (Linear Decision Pipeline)
    workflow.set_entry_point("research")
    workflow.add_edge("research", "reasoning")
    workflow.add_edge("reasoning", "execution")
    workflow.add_edge("execution", "learning")
    workflow.add_edge("learning", END)
    
    # Compile
    app = workflow.compile()
    print("✅ LangGraph Core Agents StateGraph compiled successfully.")
    return app

class AgentOrchestrator:
    def __init__(self, policy=None):
        self.policy = policy
        self.graph = build_agent_graph()
        
    def run_pipeline(self, base_date: str, candidates: list) -> dict:
        initial_state = {
            "base_date": base_date,
            "candidates": candidates,
            "research_data": {},
            "reasoning_data": {},
            "execution_data": {},
            "learning_data": {},
            "policy": self.policy or {}
        }
        
        # Execute LangGraph
        result = self.graph.invoke(initial_state)
        return result
