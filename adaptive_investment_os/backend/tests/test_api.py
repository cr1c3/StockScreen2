import os
import sys
import unittest
from fastapi.testclient import TestClient

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.main import app

class TestAPIEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_root_endpoint(self):
        print("\n🚀 [Test] API 루트 엔드포인트 테스트...")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Adaptive Investment OS", response.text)
        print("  → 루트 엔드포인트 HTML 응답 확인 성공.")

    def test_get_rules(self):
        print("\n🚀 [Test] 규칙 목록 조회 API 테스트...")
        response = self.client.get("/api/screener/rules")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("rules", data)
        self.assertIn("stage2_minervini", data["rules"])
        self.assertIn("vcp_setup", data["rules"])
        print(f"  → 등록된 규칙들: {data['rules']}")

    def test_run_screener(self):
        print("\n🚀 [Test] 스크리너 실행 API 테스트...")
        payload = {
            "rule_name": "vcp_setup",
            "target_date": "2026-07-03",
            "run_ai_analysis": False,
            "capital": 10000000.0
        }
        response = self.client.post("/api/screener/run", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["rule_name"], "vcp_setup")
        self.assertEqual(data["target_date"], "2026-07-03")
        self.assertIn("candidates", data)
        print(f"  → 발굴된 후보군 수: {data['candidate_count']}개")

    def test_run_backtest(self):
        print("\n🚀 [Test] 백테스터 실행 API 테스트...")
        payload = {
            "rule_name": "vcp_setup",
            "start_date": "2026-06-22",
            "end_date": "2026-07-03",
            "holding_days": 5,
            "capital": 10000000.0
        }
        response = self.client.post("/api/backtest/run", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("summary", data)
        self.assertIn("trades", data)
        print(f"  → 백테스트 수행 요약: {data['summary']}")

if __name__ == "__main__":
    unittest.main()
