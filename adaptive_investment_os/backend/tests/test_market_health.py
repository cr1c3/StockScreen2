import os
import sys
import unittest
from datetime import datetime

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.database import engine, SessionLocal, Base
from app.models.market_health import MarketHealthHistory
from app.portfolio.market_health_engine import MarketHealthEngine

class TestMarketHealthEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.session = SessionLocal()
        cls.engine = MarketHealthEngine()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def test_market_health_calculation(self):
        print("\n🚀 [Test] MarketHealthEngine 종합 시장 분석 계산 및 저장 검증...")
        
        target_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        # 1. 시장 건전성 지표 계산 실행
        record = self.engine.run_market_health_check(self.session, target_date)
        
        # 2. 결과 검증
        self.assertIsNotNone(record, "MarketHealthHistory 레코드가 반환되지 않았습니다.")
        self.assertEqual(record.base_date, target_date)
        self.assertIn(record.market_regime, ["Bull", "Constructive", "Neutral", "Weakening", "Risk Off"])
        
        print(f"  → 계산된 Market Regime: {record.market_regime}")
        print(f"  - Setup Density: {record.setup_density_score}")
        print(f"  - Breakout Quality: {record.breakout_quality_score}")
        print(f"  - Strategy Stress: {record.strategy_stress_score}")
        print(f"  - Edge Confidence: {record.edge_confidence_score}")
        print(f"  - Leadership Breadth: {record.leadership_breadth_score}")
        print(f"  - Max Position Size: {record.max_position_size}%")
        print(f"  - Risk Budget: {record.risk_budget}%")
        
        # DB에서 다시 조회해 잘 저장되었는지 검증
        db_record = self.session.query(MarketHealthHistory).filter(MarketHealthHistory.base_date == target_date).first()
        self.assertIsNotNone(db_record, "DB에 데이터가 저장되지 않았습니다.")
        self.assertEqual(db_record.market_regime, record.market_regime)

    def test_macro_hypothesis_validation(self):
        print("\n🚀 [Test] 거시경제 가설 검증 (Macro to Truth Detector) 검증...")
        target_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        # 반도체 업종 가설 입력
        hypothesis = "반도체 공급망 확장 및 수요 폭증으로 IT 섹터 주도세 지속"
        
        result = self.engine.validate_macro_hypothesis(self.session, target_date, hypothesis)
        
        self.assertIsNotNone(result)
        self.assertEqual(result["hypothesis"], hypothesis)
        self.assertEqual(result["target_sector"], "반도체")
        self.assertIn("conclusion", result)
        self.assertIn("truth_score", result)
        
        print(f"  → 가설: '{hypothesis}'")
        print(f"  - 검증 대상 섹터: {result['target_sector']}")
        print(f"  - 가설 부합 여부: {result['is_valid']}")
        print(f"  - Truth Detector 점수: {result['truth_score']}")
        print(f"  - 결론: {result['conclusion']}")

if __name__ == "__main__":
    unittest.main()
