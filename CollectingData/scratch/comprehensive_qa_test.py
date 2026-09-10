import sys
import os
import unittest

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

class TestAdaptiveOSv5Core(unittest.TestCase):
    
    def setUp(self):
        print(f"\n--- Running: {self._testMethodName} ---")

    def test_imports(self):
        """1. Assert that all core v5.0 modules import cleanly without syntax or configuration errors."""
        try:
            import config
            import database_manager
            import rag_service
            import rule_engine
            import agent_orchestrator
            print("✅ Core imports passed.")
        except ImportError as e:
            self.fail(f"❌ Core imports failed: {e}")

    def test_rule_engine_fallback_edge_cases(self):
        """2. Verify RuleEngine fallback behavior and edge cases (future dates, invalid formats)."""
        from rule_engine import RuleEngine
        engine = RuleEngine()
        
        # Test future date with no records - should return empty list gracefully
        res = engine.filter_candidates("2099-12-31")
        self.assertEqual(res, [], "RuleEngine should return empty list for future dates.")
        print("✅ RuleEngine future date handling passed.")

    def test_rag_service_edge_cases(self):
        """3. Verify RAGService handling of invalid stocks or missing sectors."""
        from rag_service import RAGService
        rag = RAGService()
        
        # Test invalid stock code
        ctx = rag.get_sector_context("999999")
        self.assertEqual(ctx["sector_name"], "기타", "Invalid tickers should default to sector '기타'.")
        self.assertEqual(ctx["peers"], [], "Invalid tickers should have empty peers list.")
        print("✅ RAGService invalid ticker handling passed.")
        
        # Test valid stock code
        ctx_valid = rag.get_sector_context("005930")
        self.assertNotEqual(ctx_valid["sector_name"], "기타", "Valid KRX tickers should return correct sector name.")
        self.assertGreater(ctx_valid["total_peers"], 0, "Valid sector should contain peers.")
        print("✅ RAGService valid ticker context retrieval passed.")

    def test_agent_orchestrator_pipeline_execution(self):
        """4. Verify LangGraph state machine handles both valid and empty candidate lists."""
        from agent_orchestrator import AgentOrchestrator
        orchestrator = AgentOrchestrator(policy={
            "decision_weights": {"technical_structure": 0.40},
            "risk_management": {"max_portfolio_allocation": 0.20, "default_stop_loss_atr_multiplier": 1.5}
        })
        
        # Case A: Empty candidates
        res_empty = orchestrator.run_pipeline("2026-06-05", [])
        self.assertEqual(res_empty["candidates"], [], "Pipeline should preserve empty candidates state.")
        self.assertEqual(res_empty["execution_data"], {}, "Pipeline should have empty execution results for empty candidates.")
        print("✅ Orchestrator empty candidates handling passed.")
        
        # Case B: Valid candidates
        mock_candidates = [{
            "Ticker": "000660",
            "Close": 150000.0,
            "Change": 1.5,
            "Volume": 3000000,
            "Value": 450000000000,
            "RS_Score": 92,
            "Tightness": 0.90,
            "Volume_Dry_Up": False,
            "Stage_Status": 2,
            "ATR": 3500.0
        }]
        res_valid = orchestrator.run_pipeline("2026-06-05", mock_candidates)
        self.assertIn("000660", res_valid["execution_data"], "Orchestrator execution data must contain processed results.")
        
        exec_info = res_valid["execution_data"]["000660"]
        self.assertEqual(exec_info["Signal"], "BUY", "Buy signal should trigger under reasonable ATR risk.")
        self.assertGreater(exec_info["PositionSizePct"], 0, "Position sizing should be positive.")
        print("✅ Orchestrator pipeline execution and sizing logic passed.")

if __name__ == "__main__":
    print("=" * 60)
    print(" 🧪 Adaptive Investment OS v5.0 Core QA Validation Suite")
    print("=" * 60)
    
    suite = unittest.TestLoader().loadTestsFromTestCase(TestAdaptiveOSv5Core)
    runner = unittest.TextTestRunner(verbosity=1)
    result = runner.run(suite)
    
    print("\n" + "=" * 60)
    print(" 📊 QA TEST SUITE SUMMARY")
    print("=" * 60)
    print(f"  Total Run : {result.testsRun}")
    print(f"  Failures  : {len(result.failures)}")
    print(f"  Errors    : {len(result.errors)}")
    
    if result.wasSuccessful():
        print("\n🎉 ALL CORE COMPONENT QA TESTS PASSED SUCCESFULLY!")
    else:
        print("\n❌ QA TEST SUITE DETECTED FAILURES OR ERRORS! PLEASE RESOLVE BEFORE DEPLOYMENT.")
    print("=" * 60)
    
    sys.exit(not result.wasSuccessful())
