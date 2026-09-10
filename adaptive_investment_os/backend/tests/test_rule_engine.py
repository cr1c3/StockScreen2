import os
import sys
import unittest
from datetime import datetime

# backend 디렉토리를 파이썬 패스로 추가
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Conflicting PYTHONPATH cleanup
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.database import engine, Base, SessionLocal
from app.rule_engine.engine import RuleEngine
from app.models.feature import FeatureStore

class TestRuleEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 테스트용 데이터가 이미 적재되어 있으므로 스키마만 재확인
        Base.metadata.create_all(bind=engine)
        cls.session = SessionLocal()
        cls.engine = RuleEngine()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def test_minervini_rule_parsing_and_execution(self):
        print("\n🚀 [Test] Minervini 룰 파싱 및 쿼리 빌드 테스트 시작...")
        target_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        # 1. 쿼리 빌드 테스트
        stmt = self.engine.build_query("stage2_minervini", target_date)
        print("  → Compiled SQL:")
        # SQLite dialect로 컴파일된 SQL문 출력
        print(stmt.compile(bind=engine))
        
        # 2. 룰 실행 테스트
        results = self.engine.execute_rule(self.session, "stage2_minervini", target_date)
        self.assertIsNotNone(results, "결과가 None입니다.")
        print(f"  → 발굴된 종목 수: {len(results)}개")
        for f in results:
            print(f"    - 종목코드: {f.ticker}, RS Score: {f.rs_score}, Trend Stage: {f.trend_stage}")

    def test_vcp_rule_parsing_and_execution(self):
        print("\n🚀 [Test] VCP 룰 파싱 및 쿼리 빌드 테스트 시작...")
        target_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        # 1. 쿼리 빌드 테스트
        stmt = self.engine.build_query("vcp_setup", target_date)
        print("  → Compiled SQL:")
        print(stmt.compile(bind=engine))
        
        # 2. 룰 실행 테스트
        results = self.engine.execute_rule(self.session, "vcp_setup", target_date)
        self.assertIsNotNone(results, "결과가 None입니다.")
        print(f"  → 발굴된 종목 수: {len(results)}개")
        for f in results:
            print(f"    - 종목코드: {f.ticker}, VCP Score: {f.vcp_score}, Volume Dryup: {f.volume_dryup}")

if __name__ == "__main__":
    unittest.main()
