import os
import sys
import unittest

# Remove conflicting PYTHONPATH entry for StockScreen (sibling directory) to prevent importing its app.py
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

# backend 디렉토리를 파이썬 패스로 추가
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from app.database import engine, Base, init_db_extensions, create_timescale_hypertable, is_sqlite
from app.models.stock import StockMetadata, DailyOHLCV, InvestorFlow, CorporateActions
from app.models.feature import FeatureStore, FeatureSnapshot
from app.models.portfolio import DecisionWeights, TradeJournal, PortfolioState

from app.pipeline.manager import PipelineManager
from sqlalchemy.orm import sessionmaker

class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print("\n🔧 [Test] 데이터베이스 초기화 및 테이블 생성 중...")
        # 1. pgvector/TimescaleDB 확장 활성화 시도 (PostgreSQL 환경인 경우)
        init_db_extensions()
        
        # 2. 모든 ORM 모델 기반 테이블 생성 (SQLite/PG 대응)
        Base.metadata.create_all(bind=engine)
        print("✅ 데이터베이스 스키마 생성 성공.")
        
        # 3. 하이퍼테이블 변환 시도 (PostgreSQL 환경인 경우)
        create_timescale_hypertable()

    def test_pipeline_execution(self):
        print("\n🚀 [Test] 데이터 파이프라인(Phase 1) 통합 테스트 실행...")
        
        # sys.argv에 '--quick-test'를 주입하여 5개 종목만 수집하도록 제어
        sys.argv.append("--quick-test")
        
        manager = PipelineManager()
        
        # 금요일 영업일 데이터 수집 시뮬레이션
        target_date_str = "2026-07-03"
        print(f"🎯 수집 대상일: {target_date_str}")
        
        # 30일치 데이터를 대상으로 수집 및 피처 계산 테스트 (빠른 테스트를 위해 기간 단축)
        manager.run_daily_pipeline(target_date_str, days_back=30)
        
        # DB 세션 열어 적재 결과 검증
        Session = sessionmaker(bind=engine)
        session = Session()
        
        try:
            # 1. 종목 메타데이터 검증
            stocks = session.query(StockMetadata).all()
            print(f"📊 [Result] StockMetadata 테이블 레코드 수: {len(stocks)}개")
            self.assertGreater(len(stocks), 0, "StockMetadata 테이블에 데이터가 적재되지 않았습니다.")
            for s in stocks[:2]:
                print(f"  → Ticker: {s.ticker}, Name: {s.company_name}, Market: {s.market}")
                
            # 2. OHLCV 데이터 검증
            ohlcv_count = session.query(DailyOHLCV).count()
            print(f"📊 [Result] DailyOHLCV 테이블 레코드 수: {ohlcv_count}개")
            self.assertGreater(ohlcv_count, 0, "DailyOHLCV 테이블에 데이터가 적재되지 않았습니다.")
            
            # 3. 수급 데이터 검증
            flow_count = session.query(InvestorFlow).count()
            print(f"📊 [Result] InvestorFlow 테이블 레코드 수: {flow_count}개")
            self.assertGreater(flow_count, 0, "InvestorFlow 테이블에 데이터가 적재되지 않았습니다.")
            
            # 4. Feature Store 검증
            features = session.query(FeatureStore).filter(FeatureStore.base_date == target_date_str).all()
            print(f"📊 [Result] {target_date_str} 기준 FeatureStore 레코드 수: {len(features)}개")
            self.assertGreater(len(features), 0, "FeatureStore 테이블에 피처 데이터가 적재되지 않았습니다.")
            
            for f in features[:2]:
                print(f"  → Ticker: {f.ticker}, Close: {f.close_price}, MA20: {f.ma20}, RS Score: {f.rs_score}, VCP Score: {f.vcp_score}, Trend Stage: {f.trend_stage}")
                self.assertIsNotNone(f.ma20, f"Ticker {f.ticker}의 MA20 계산 결과가 None입니다.")
                self.assertIsNotNone(f.rs_score, f"Ticker {f.ticker}의 RS Score 계산 결과가 None입니다.")
                
            # 5. Feature Snapshot 검증
            snapshots = session.query(FeatureSnapshot).filter(FeatureSnapshot.snapshot_date == target_date_str).all()
            print(f"📊 [Result] {target_date_str} 기준 FeatureSnapshot 레코드 수: {len(snapshots)}개")
            self.assertGreater(len(snapshots), 0, "FeatureSnapshot 테이블에 스냅샷 데이터가 적재되지 않았습니다.")
            self.assertTrue(isinstance(snapshots[0].feature_json, dict), "feature_json이 딕셔너리 형태로 역직렬화되지 않았습니다.")
            print(f"  → JSON Sample keys for {snapshots[0].ticker}: {list(snapshots[0].feature_json.keys())[:8]}")

        finally:
            session.close()

if __name__ == "__main__":
    unittest.main()
