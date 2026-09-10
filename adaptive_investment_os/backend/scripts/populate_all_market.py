import os
import sys
import time
import socket

# 모든 네트워크 소켓 연결 및 수신에 10초 타임아웃 적용 (교착상태/행방불명 방지)
socket.setdefaulttimeout(10.0)

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.pipeline.manager import PipelineManager
from app.pipeline.collector import Collector
from app.database import SessionLocal
from app.models.stock import StockMetadata, DailyOHLCV, InvestorFlow
from app.models.feature import FeatureStore

def chunk_list(lst, n):
    """Yield successive n-sized chunks from lst."""
    for i in range(0, len(lst), n):
        yield lst[i:i + n]

def main():
    start_time = time.time()
    print("==============================================================")
    print("🚀 [Market Ingestion] KOSPI & KOSDAQ 전 종목 분할 DB 구축 시작...")
    print("==============================================================")
    
    collector = Collector()
    manager = PipelineManager()
    
    # 1. 상장된 모든 KOSPI & KOSDAQ 종목 코드 조회
    print("🔍 거래소 상장 전 종목 코드 수집 중...")
    meta_df = collector.fetch_stock_metadata()
    all_tickers = meta_df["ticker"].tolist()
    print(f"📊 수집된 대상 종목: 총 {len(all_tickers)}개")
    
    # 2026-07-03 기준으로 400일(1년치 260 영업일 이상 확보) 백데이터 수집 및 적재
    target_date = "2026-07-03"
    days_back = 400
    chunk_size = 300  # 300종목씩 끊어서 DB 트랜잭션 커밋
    
    ticker_chunks = list(chunk_list(all_tickers, chunk_size))
    total_chunks = len(ticker_chunks)
    
    for idx, chunk in enumerate(ticker_chunks):
        chunk_start = time.time()
        print(f"\n📦 [Chunk {idx+1}/{total_chunks}] {len(chunk)}개 종목 처리 시작...")
        
        try:
            # 커스텀 대상 종목군으로 지정하여 파이프라인 수행
            manager.run_daily_pipeline(
                target_date_str=target_date,
                days_back=days_back,
                custom_tickers=chunk
            )
            
            # 진행 상태 체크용 카운트 조회
            session = SessionLocal()
            ohlcv_count = session.query(DailyOHLCV).count()
            feature_count = session.query(FeatureStore).count()
            session.close()
            
            chunk_elapsed = time.time() - chunk_start
            print(f"✅ [Chunk {idx+1}/{total_chunks}] 완료! (소요 시간: {chunk_elapsed:.1f}초)")
            print(f"   - DB 누적 주가(OHLCV) 수: {ohlcv_count}행")
            print(f"   - DB 누적 피처(FeatureStore) 수: {feature_count}행")
            
            # API 서버 부하 및 차단 방지를 위한 짧은 휴식
            time.sleep(1.0)
            
        except Exception as e:
            print(f"⚠️ [Chunk {idx+1}/{total_chunks}] 처리 중 에러 발생 (건너뜀): {e}")
            continue
            
    elapsed = time.time() - start_time
    print("\n==============================================================")
    print("🎉 [Market Ingestion] KOSPI & KOSDAQ 전 시장 데이터베이스 구축 완료!")
    print(f"⏱️ 총 소요 시간: {elapsed/60:.1f}분")
    print("==============================================================")

if __name__ == "__main__":
    main()
