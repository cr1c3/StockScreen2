from lib.data_manager import DataManager
import time
import sys
from datetime import datetime

def bulk_collect():
    dm = DataManager()
    
    print("종목 리스트 수집 중...")
    stocks = dm.get_stock_list()
    total = len(stocks)
    
    if total == 0:
        print("종목 리스트를 가져오지 못했습니다. 인터넷 연결이나 날짜 설정을 확인하세요.")
        return

    # 2024년 1월 1일부터 현재까지의 일수 계산 (약 800일 이상)
    start_date = datetime(2024, 1, 1)
    days_diff = (datetime.now() - start_date).days + 30 # 여유분 포함
    
    print(f"총 {total}개 종목에 대해 2024년부터의 데이터를 수집합니다. (예상 일수: {days_diff}일)")
    print("-" * 50)
    
    success_count = 0
    fail_count = 0
    start_time = time.time()
    
    for i, row in stocks.iterrows():
        symbol = row['Symbol']
        name = row['Name']
        
        try:
            # 데이터 수집 (내부적으로 data/ 폴더에 CSV 저장됨)
            # use_cache=False를 사용하여 2024년부터의 전체 데이터를 강제 업데이트 가능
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
        
        # 한 줄에 실시간 업데이트
        sys.stdout.write(f"\r진행: [{i+1}/{total}] {progress:.2f}% | 성공: {success_count} | 실패: {fail_count} | 현재: {name} ({symbol})")
        sys.stdout.flush()
        
        # API 부하 분산을 위한 미세 지연
        time.sleep(0.1)

    print("\n" + "-" * 50)
    print(f"데이터 수집 완료! (소요 시간: {elapsed_time/60:.1f}분)")
    print(f"최종 결과 - 성공: {success_count}, 실패: {fail_count}")

if __name__ == "__main__":
    bulk_collect()
