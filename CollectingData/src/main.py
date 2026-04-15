import sys
import os

# 내부 모듈 임포트를 위해 src 경로 추가
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sector_fetcher import fetch_and_save_sectors
from market_fetcher import fetch_and_save_market_data
from fundamental_fetcher import fetch_and_save_fundamentals

def main():
    print("="*60)
    print(" 📈 주식 종합 데이터 수집 파이프라인 (3-Years) 시작")
    print("="*60)
    
    # 1단계: 마켓 종목 및 섹터 정보 최신화
    print("\n[Step 1/3] KOSPI/KOSDAQ 종목 목록 및 테마/섹터 정보 수집")
    fetch_and_save_sectors()
    
    # 2단계: 최근 3년 일별 시장 데이터 수집 (가격/거래량/수급)
    print("\n[Step 2/3] 최근 3년 주가 시세(OHLCV) 일괄 수집")
    fetch_and_save_market_data()
    
    # 3단계: 최근 주요 재무제표 (매출/영업이익)
    print("\n[Step 3/3] 최근 주요 재무제표 수집 (DART API)")
    try:
        fetch_and_save_fundamentals()
    except Exception as e:
        print(f"[Skipped] 재무 데이터 수집 오류 또는 설정 누락: {e}")
        
    print("\n" + "="*60)
    print(" 🎉 파이프라인 전체 구동이 완료되었습니다! 데이터는 data/ 에 저장됨.")
    print("="*60)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run the data collection pipeline.")
    parser.add_argument("--test", action="store_true", help="Run in test mode (faster)")
    args = parser.parse_args()
    
    # market_fetcher 내부에서 sys.argv를 읽기 때문에 넘길 수 있습니다.
    main()
