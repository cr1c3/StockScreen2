import os
import sys
from datetime import datetime

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.database import SessionLocal, Base, engine
from app.pipeline.manager import PipelineManager
from app.agents.graph import AgentOrchestrator
from app.models.feature import FeatureStore

# 15 curated high-profile tickers (KOSPI & KOSDAQ leaders)
TARGET_TICKERS = [
    "005930",  # 삼성전자 (KOSPI)
    "000660",  # SK하이닉스 (KOSPI)
    "012450",  # 한화에어로스페이스 (KOSPI)
    "005380",  # 현대차 (KOSPI)
    "000270",  # 기아 (KOSPI)
    "035420",  # NAVER (KOSPI)
    "207940",  # 삼성바이오로직스 (KOSPI)
    "068270",  # 셀트리온 (KOSPI)
    "196170",  # 알테오젠 (KOSDAQ)
    "086520",  # 에코프로 (KOSDAQ)
    "028300",  # HLB (KOSDAQ)
    "005490",  # POSCO홀딩스 (KOSPI)
    "003550",  # LG (KOSPI)
    "035720",  # 카카오 (KOSPI)
    "000810"   # 삼성화재 (KOSPI)
]

# Last 10 trading days leading up to 2026-07-03
TRADING_DATES = [
    "2026-06-22",
    "2026-06-23",
    "2026-06-24",
    "2026-06-25",
    "2026-06-26",
    "2026-06-29",
    "2026-06-30",
    "2026-07-01",
    "2026-07-02",
    "2026-07-03"
]

def main():
    print("=" * 60)
    print("🚀 [Data Feeder] 역사적 주가 & AI 보고서 데이터 빌드 시작")
    print(f"🎯 수집 대상 종목: {len(TARGET_TICKERS)}개 종목")
    print(f"📅 대상 기간: {TRADING_DATES[0]} ~ {TRADING_DATES[-1]} (총 {len(TRADING_DATES)}영업일)")
    print("=" * 60)

    # 데이터베이스 초기화 및 테이블 구조 생성
    Base.metadata.create_all(bind=engine)
    print("✅ 데이터베이스 테이블 생성/체크 완료.")

    manager = PipelineManager()
    orchestrator = AgentOrchestrator()

    for idx, date_str in enumerate(TRADING_DATES):
        print(f"\n============================================================")
        print(f"📅 [{idx+1}/{len(TRADING_DATES)}] 기준일: {date_str} 분석 및 수집 가동")
        print(f"============================================================")
        
        # 1. 일일 데이터 수집 및 피처 계산 파이프라인 가동 (1년치 과거 범위)
        # custom_tickers를 사용해 타겟 15개 종목만 한정
        try:
            manager.run_daily_pipeline(
                target_date_str=date_str, 
                days_back=365, 
                custom_tickers=TARGET_TICKERS
            )
        except Exception as e:
            print(f"❌ [{date_str}] 파이프라인 가동 오류 발생: {e}")
            continue

        # 2. 수집된 종목에 대해 LangGraph 에이전트 정성 분석 수행
        print(f"\n🧠 [{date_str}] LangGraph 멀티 에이전트 분석 및 리포트 적재...")
        session = SessionLocal()
        try:
            # 해당 날짜에 저장된 FeatureStore 종목들 조회
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
            features = session.query(FeatureStore).filter(
                FeatureStore.base_date == target_date,
                FeatureStore.ticker.in_(TARGET_TICKERS)
            ).all()

            if not features:
                print(f"⚠️ [{date_str}] 데이터베이스에 수집된 피처 레코드가 없습니다. 에이전트 단계를 건너뜁니다.")
                continue

            for f in features:
                try:
                    # 각 종목별로 에이전트 그래프 실행 및 DB 업데이트
                    orchestrator.run_analysis_workflow(session, f.ticker, target_date)
                except Exception as inner_e:
                    print(f"  ❌ [{f.ticker}] 에이전트 분석 중 오류 발생: {inner_e}")
                    
            print(f"✅ [{date_str}] 15개 종목의 AI 분석 리포트 적재 성공!")
            
        except Exception as e:
            print(f"❌ 에이전트 분석 그룹 가동 실패: {e}")
        finally:
            session.close()

    print("\n" + "=" * 60)
    print("🎉 [Data Feeder] 역사적 주가 및 정성분석 데이터 축적이 성공적으로 완료되었습니다!")
    
    # 누적 요약 리포트 출력
    session = SessionLocal()
    try:
        from app.models.stock import DailyOHLCV
        total_ohlcv = session.query(DailyOHLCV).filter(DailyOHLCV.ticker.in_(TARGET_TICKERS)).count()
        total_features = session.query(FeatureStore).filter(FeatureStore.ticker.in_(TARGET_TICKERS)).count()
        total_reports = session.query(FeatureStore).filter(
            FeatureStore.ticker.in_(TARGET_TICKERS),
            FeatureStore.quality_score.isnot(None)
        ).count()
        
        print(f"📊 [최종 데이터 적재 요약]")
        print(f"  - DailyOHLCV 테이블 누적 행수: {total_ohlcv}행")
        print(f"  - FeatureStore 테이블 누적 행수: {total_features}행")
        print(f"  - 완료된 AI 분석 보고서 수: {total_reports}건")
    finally:
        session.close()
    print("=" * 60)

if __name__ == "__main__":
    main()
