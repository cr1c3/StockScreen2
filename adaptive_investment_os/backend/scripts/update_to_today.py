import os
import sys
import time
import socket
from datetime import datetime, timedelta

# 모든 네트워크 소켓 연결 및 수신에 10초 타임아웃 적용 (교착상태 방지)
socket.setdefaulttimeout(10.0)

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from sqlalchemy import text
from app.pipeline.manager import PipelineManager
from app.database import SessionLocal
from app.models.stock import DailyOHLCV
from app.models.feature import FeatureStore
from scripts.populate_top_market import TOP_MARKET_TICKERS

def get_latest_trading_date():
    """
    최신 영업일을 계산합니다.
    주말이거나 평일 16:00 이전이면 직전 영업일을 반환합니다.
    """
    now = datetime.now()
    # 평일이고 16시 이후면 오늘로 설정
    if now.weekday() < 5:
        if now.hour >= 16:
            return now.strftime("%Y-%m-%d")
        else:
            # 16시 전이면 어제로 설정 (월요일인 경우 직전 금요일 처리)
            prev_day = now - timedelta(days=1)
            while prev_day.weekday() >= 5:
                prev_day -= timedelta(days=1)
            return prev_day.strftime("%Y-%m-%d")
    else:
        # 주말이면 금요일로 설정
        prev_day = now - timedelta(days=1)
        while prev_day.weekday() >= 5:
            prev_day -= timedelta(days=1)
        return prev_day.strftime("%Y-%m-%d")

def main():
    start_time = time.time()
    target_date = get_latest_trading_date()
    print("==============================================================")
    print(f"🚀 [Market Ingestion] 최신 영업일({target_date}) 데이터 동기화 시작...")
    print("==============================================================")
    
    manager = PipelineManager()
    days_back = 400
    
    try:
        # Delete today's features, snapshots, and market health records to force a clean recalculation
        session = SessionLocal()
        t_date = datetime.strptime(target_date, "%Y-%m-%d").date()
        session.execute(text("DELETE FROM feature_store WHERE base_date = :d"), {"d": t_date})
        session.execute(text("DELETE FROM feature_snapshot WHERE snapshot_date = :d"), {"d": t_date})
        session.execute(text("DELETE FROM market_health_history WHERE base_date = :d"), {"d": t_date})
        session.commit()
        session.close()

        manager.run_daily_pipeline(
            target_date_str=target_date,
            days_back=days_back,
            custom_tickers=TOP_MARKET_TICKERS
        )
        
        session = SessionLocal()
        ohlcv_count = session.query(DailyOHLCV).count()
        feature_count = session.query(FeatureStore).count()
        session.close()
        
        elapsed = time.time() - start_time
        print("==============================================================")
        print(f"🎉 [Market Ingestion] {target_date} 데이터 동기화 완료!")
        print(f"   - DB 누적 주가(OHLCV) 수: {ohlcv_count}행")
        print(f"   - DB 누적 피처(FeatureStore) 수: {feature_count}행")
        print(f"⏱️ 총 소요 시간: {elapsed:.1f}초")
        print("==============================================================")
        
    except Exception as e:
        print(f"❌ [Market Ingestion] 처리 중 에러 발생: {e}")

if __name__ == "__main__":
    main()
