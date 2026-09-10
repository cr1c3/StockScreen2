import os
import sys
import time
import socket

# 모든 네트워크 소켓 연결 및 수신에 10초 타임아웃 적용 (교착상태 방지)
socket.setdefaulttimeout(10.0)

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.pipeline.manager import PipelineManager
from app.database import SessionLocal
from app.models.stock import DailyOHLCV
from app.models.feature import FeatureStore

# KOSPI & KOSDAQ 시가총액/거래대금 최상위 104개 주도주 목록
TOP_MARKET_TICKERS = [
    # KOSPI 우량 대장주 (반도체, 자동차, 바이오, 이차전지 등)
    "005930", "000660", "207940", "005380", "068270", "000270", "005490", "051910", 
    "035420", "006400", "003670", "035720", "012450", "010950", "000100", "012330",
    "015760", "090430", "000720", "086280", "003490", "010130", "011200", "017670",
    "032830", "051900", "009150", "047050", "010060", "009540", "000810", "034730",
    "003550", "096770", "000880", "000150", "030200", "011780", "004020", "161390",
    "028050", "001800", "007070", "008770", "035250", "002710", "004370", "009240",
    "010780", "052690", "000080", "023530", "001740", "005935", "001040", "000240",
    "316140", "086790", "055550", "105560", "005940", "000030", "006800", "024110",
    # KOSDAQ 주요 우량주 및 바이오/테크 주도주
    "196170", "086520", "028300", "247540", "091990", "272210", "066970", "039200",
    "035900", "145020", "214150", "064550", "041510", "005290", "192080", "022100",
    "036830", "054090", "088390", "036490", "036810", "121600", "046890", "058470",
    "110790", "067160", "042700", "036930", "033780", "032500", "035600", "084370",
    "098300", "049080", "122640", "060250", "060720", "048260", "041960", "053800",
    # VCP 후보군 추가 수집 대상 (동적 검증용)
    "000590", "001065", "025530", "036560", "039570", "058860", "108675", "950170",
    "467930", "486630"
]

def main():
    start_time = time.time()
    print("==============================================================")
    print("🚀 [Market Ingestion] KOSPI/KOSDAQ TOP 100 대장주 집중 DB 구축 시작...")
    print("==============================================================")
    
    manager = PipelineManager()
    
    # 2026-07-03 기준으로 400일(1년치 260 영업일 이상 확보) 백데이터 수집
    target_date = "2026-07-03"
    days_back = 400
    
    try:
        manager.run_daily_pipeline(
            target_date_str=target_date,
            days_back=days_back,
            custom_tickers=TOP_MARKET_TICKERS
        )
        
        # 완료 상태 확인용 카운트 조회
        session = SessionLocal()
        ohlcv_count = session.query(DailyOHLCV).count()
        feature_count = session.query(FeatureStore).count()
        session.close()
        
        elapsed = time.time() - start_time
        print("==============================================================")
        print("🎉 [Market Ingestion] TOP 100 대장주 데이터베이스 적재 완료!")
        print(f"   - DB 누적 주가(OHLCV) 수: {ohlcv_count}행")
        print(f"   - DB 누적 피처(FeatureStore) 수: {feature_count}행")
        print(f"⏱️ 총 소요 시간: {elapsed:.1f}초")
        print("==============================================================")
        
    except Exception as e:
        print(f"❌ [Market Ingestion] 처리 중 에러 발생: {e}")

if __name__ == "__main__":
    main()
