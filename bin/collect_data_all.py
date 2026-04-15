from lib.data_manager import DataManager
import pandas as pd
import time
import sys
from datetime import datetime
import os

def bulk_collect_all():
    dm = DataManager()
    
    # 크롤링한 전 종목 리스트 로드
    if not os.path.exists("data/all_tickers_naver.csv"):
        print("data/all_tickers_naver.csv 파일이 없습니다. 리스트 수집을 먼저 실행하세요.")
        return
        
    stocks = pd.read_csv("data/all_tickers_naver.csv")
    total = len(stocks)
    
    start_date = datetime(2024, 1, 1)
    days_diff = (datetime.now() - start_date).days + 30
    
    print(f"총 {total}개 종목에 대해 2024년부터의 데이터를 수집합니다. (예상 일수: {days_diff}일)")
    print("-" * 50)
    
    success_count = 0
    fail_count = 0
    start_time = time.time()
    
    for i, row in stocks.iterrows():
        symbol = str(row['Symbol']).zfill(6) # 6자리 패딩
        name = row['Name']
        
        try:
            # 데이터 수집 (내부적으로 data/ 폴더에 CSV 저장됨)
            df = dm.get_ohlcv(symbol, days=days_diff, use_cache=True)
            
            if df is not None and not df.empty:
                success_count += 1
            else:
                fail_count += 1
        except Exception as e:
            fail_count += 1
            
        # 진도율 및 상태 출력
        progress = (i + 1) / total * 100
        elapsed_time = time.time() - start_time
        avg_time = elapsed_time / (i + 1)
        remaining_time = avg_time * (total - (i + 1))
        
        # 한 줄에 실시간 업데이트 (남은 예상 시간 포함)
        sys.stdout.write(f"\r[{i+1}/{total}] {progress:.1f}% | 성공: {success_count} | 실패: {fail_count} | 예상 남음: {remaining_time/60:.1f}분 | 현재: {name}")
        sys.stdout.flush()
        
        # API 부하 분산을 위한 미세 지연 (전체 수천 개이므로 조심스럽게)
        time.sleep(0.05)

    print("\n" + "-" * 50)
    print(f"전 종목 데이터 축적 완료! (총 소요 시간: {elapsed_time/60:.1f}분)")
    print(f"최종 결과 - 성공: {success_count}, 실패: {fail_count}")

if __name__ == "__main__":
    bulk_collect_all()
