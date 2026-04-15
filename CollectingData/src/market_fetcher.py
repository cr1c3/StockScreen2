import os
import time
import random
import pandas as pd
import polars as pl
from pykrx import stock
from tqdm import tqdm
from config import DATA_DIR, SAVE_FORMAT, START_DATE_STR, END_DATE_STR
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

# 몽키패치: pykrx의 내부 requests 호출이 무한 대기(hang)에 빠지는 것을 방지하기 위해 기본 타임아웃 10초 설정
_original_get = requests.get
def _timeout_get(*args, **kwargs):
    if 'timeout' not in kwargs:
        kwargs['timeout'] = 10
    return _original_get(*args, **kwargs)
requests.get = _timeout_get
# 중단 시 이어받기를 위한 캐시 디렉토리
CACHE_DIR = os.path.join(DATA_DIR, "market_cache")

def fetch_and_save_market_data():
    print(f"🚀 [Market Fetcher] 개별 종목 주가 수집 시작...")
    print(f"기간: {START_DATE_STR} ~ {END_DATE_STR}")
    
    os.makedirs(CACHE_DIR, exist_ok=True)
    
    # 1. 섹터 데이터(종목 리스트) 로드
    sector_file = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if not os.path.exists(sector_file):
        print("❌ [오류] 먼저 Step 1 (sector_fetcher)을 실행하여 종목 목록을 만들어 주세요.")
        return
        
    if SAVE_FORMAT == "parquet":
        sectors_df = pl.read_parquet(sector_file)
    else:
        sectors_df = pl.read_csv(sector_file)
        
    all_tickers = sectors_df["Code"].to_list()
    
    if "--test" in sys.argv:
        print("⚠️ [Test] 테스트 모드: 삼성전자, SK하이닉스, NAVER 3종목만 수집합니다.")
        all_tickers = ["005930", "000660", "035420"]
        
    print(f"전체 대상 종목 수: {len(all_tickers)}개")

    # 2. Checkpoint (이어받기) 및 증분 업데이트 로직
    tasks = [] # (ticker, start_date_str, df_cache)
    
    print("⏳ 로컬 캐시 스캔 및 업데이트 대상 판단 중...")
    for ticker in all_tickers:
        cache_path = os.path.join(CACHE_DIR, f"{ticker}.{SAVE_FORMAT}")
        if os.path.exists(cache_path):
            try:
                if SAVE_FORMAT == "parquet":
                    df_cache = pl.read_parquet(cache_path)
                else:
                    df_cache = pl.read_csv(cache_path)
                
                if df_cache.height > 0:
                    max_date = df_cache.select(pl.col("Date").max()).item()
                    # 날짜 형식 파싱 (datetime object or string)
                    max_date_pd = pd.to_datetime(max_date)
                    next_date = max_date_pd + pd.Timedelta(days=1)
                    
                    if next_date.strftime("%Y%m%d") <= END_DATE_STR:
                        tasks.append((ticker, next_date.strftime("%Y%m%d"), df_cache))
                else:
                    tasks.append((ticker, START_DATE_STR, None))
            except Exception as e:
                tasks.append((ticker, START_DATE_STR, None))
        else:
            tasks.append((ticker, START_DATE_STR, None))
            
    if not tasks:
        print(f"✅ 모든 종목이 최신 상태({END_DATE_STR})입니다. 수집을 건너뜜.")
        return
    
    print(f"🔄 총 {len(tasks)}개 종목에 대해 20개 스레드로 병렬 수집을 진행합니다.")

    # 3. 개별 종목 수집 함수
    def _fetch_single_ticker(task):
        ticker, fetch_start_str, df_cache = task
        retries = 3
        for attempt in range(retries):
            try:
                # pykrx 호출
                df = stock.get_market_ohlcv(fetch_start_str, END_DATE_STR, ticker)
                
                if not df.empty:
                    df = df.reset_index()
                    df['Ticker'] = ticker
                    df = df.rename(columns={
                        "날짜": "Date", "시가": "Open", "고가": "High", "저가": "Low",
                        "종가": "Close", "거래량": "Volume", "거래대금": "Value", "등락률": "Change"
                    })
                    
                    df_pl = pl.from_pandas(df)
                    cache_path = os.path.join(CACHE_DIR, f"{ticker}.{SAVE_FORMAT}")
                    
                    if df_cache is not None:
                        df_pl = pl.concat([df_cache, df_pl], how="vertical").unique(subset=["Date", "Ticker"], keep="last")
                        df_pl = df_pl.sort("Date")
                        
                    if SAVE_FORMAT == "parquet":
                        df_pl.write_parquet(cache_path)
                    else:
                        df_pl.write_csv(cache_path)
                return True
            except Exception:
                wait_time = 2 * (attempt + 1)
                time.sleep(wait_time)
        return False

    # 4. 병렬 실행 (ThreadPoolExecutor)
    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = {executor.submit(_fetch_single_ticker, task): task[0] for task in tasks}
        for _ in tqdm(as_completed(futures), total=len(futures), desc="병렬 시세 수집"):
            pass
    print("💾 수집 완료. 흩어진 캐시 데이터 블록들을 단일 데이터프레임으로 압축 병합 중...")
    cache_files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(f".{SAVE_FORMAT}")]
    
    if not cache_files:
        print("❌ 수집된 시장 데이터가 전혀 없습니다.")
        return
        
    # Polars를 이용한 초고속 병합
    if SAVE_FORMAT == "parquet":
        final_df = pl.scan_parquet(cache_files).collect()
    else:
        final_df = pl.scan_csv(cache_files).collect()

    if "Volume" in final_df.columns:
        final_df = final_df.filter(pl.col("Volume") > 0)

    save_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    if SAVE_FORMAT == "parquet":
        final_df.write_parquet(save_path)
    else:
        final_df.write_csv(save_path)
        
    print(f"✅ 주가 정보 수집 및 병합방어 완벽 수행. 최종 병합본(총 {len(final_df)}행)")
    print(f"👉 최종 파일: {save_path}")

if __name__ == "__main__":
    fetch_and_save_market_data()
