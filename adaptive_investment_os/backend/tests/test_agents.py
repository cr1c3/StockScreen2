import os
import sys
import unittest
from datetime import datetime

# backend 디렉토리를 파이썬 패스로 추가
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Conflicting PYTHONPATH cleanup
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.database import engine, SessionLocal, Base
from app.agents.graph import AgentOrchestrator
from app.models.feature import FeatureStore, FeatureSnapshot

class TestAgentWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.session = SessionLocal()
        cls.orchestrator = AgentOrchestrator()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def test_agent_workflow_execution(self):
        print("\n🚀 [Test] LangGraph Agent Workflow 테스트 시작...")
        target_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        # 1. 테스트 대상 종목 조회 (Daily pipeline에 의해 5개 종목이 들어가있음)
        # 예: 006840
        ticker = "006840"
        
        # 선행 확인
        res = self.session.query(FeatureStore).filter(
            FeatureStore.ticker == ticker,
            FeatureStore.base_date == target_date
        ).first()
        
        if not res:
            self.skipTest(f"FeatureStore에 {ticker} 종목 데이터가 없어 테스트를 건너뜁니다.")
            
        print(f"  → 대상 종목: {ticker}, 기준일: {target_date}")
        
        # 2. 워크플로우 실행
        result = self.orchestrator.run_analysis_workflow(self.session, ticker, target_date)
        
        self.assertIsNotNone(result, "워크플로우 실행 결과가 None입니다.")
        self.assertEqual(result["ticker"], ticker, "결과 ticker가 일치하지 않습니다.")
        self.assertGreater(result["score"], 0, "최종 점수가 0 이하입니다.")
        self.assertTrue(len(result["report"]) > 0, "최종 보고서가 비어 있습니다.")
        
        # 3. 데이터베이스 업데이트 검증
        # FeatureStore 확인
        fs_record = self.session.query(FeatureStore).filter(
            FeatureStore.ticker == ticker,
            FeatureStore.base_date == target_date
        ).first()
        self.assertIsNotNone(fs_record.quality_score, "quality_score가 업데이트되지 않았습니다.")
        self.assertIsNotNone(fs_record.confidence, "confidence가 업데이트되지 않았습니다.")
        print(f"  → DB 확인 성공. Quality Score: {fs_record.quality_score}, Confidence: {fs_record.confidence}")
        
        # FeatureSnapshot 확인
        snap_record = self.session.query(FeatureSnapshot).filter(
            FeatureSnapshot.ticker == ticker,
            FeatureSnapshot.snapshot_date == target_date,
            FeatureSnapshot.feature_version == "v6.0"
        ).first()
        self.assertIsNotNone(snap_record, "FeatureSnapshot 레코드를 찾을 수 없습니다.")
        self.assertIn("ai_report", snap_record.feature_json, "feature_json 내부에 ai_report 키가 없습니다.")
        self.assertEqual(snap_record.feature_json["ai_report"], result["report"], "저장된 리포트가 일치하지 않습니다.")
        print("  → DB 확인 성공. Snapshot feature_json 내부에 ai_report가 바르게 저장되었습니다.")

if __name__ == "__main__":
    unittest.main()
