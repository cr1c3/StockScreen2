import os
import time
import random
import pandas as pd
import polars as pl
import io
import requests
from pykrx import stock
from tqdm import tqdm
from datetime import datetime
from config import DATA_DIR, SAVE_FORMAT

CACHE_DIR = os.path.join(DATA_DIR, "naver_cache")

def load_tickers():
    """1단계에서 수집된 섹터 파일로부터 종목코드(티커) 목록을 불러옵니다."""
    sector_file = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if os.path.exists(sector_file):
        if SAVE_FORMAT == "parquet":
            df = pl.read_parquet(sector_file)
        else:
            df = pl.read_csv(sector_file)
        return df["Code"].to_list()
    else:
        # 파일이 없을 시 KOSPI+KOSDAQ 직접 로깅
        df_kospi = stock.get_market_ticker_list(market="KOSPI")
        df_kosdaq = stock.get_market_ticker_list(market="KOSDAQ")
        return df_kospi + df_kosdaq

def parse_naver_finance(ticker):
    """
    네이버 증권 상세페이지를 스크래핑하여 '기업실적분석' 표의 최신 연간 데이터를 추출합니다.
    """
    url = f"https://finance.naver.com/item/main.naver?code={ticker}"
    headers = {'User-agent': 'Mozilla/5.0'}
    
    try:
        res = requests.get(url, headers=headers, timeout=5)
        if res.status_code != 200:
            return None
        
        tables = pd.read_html(io.StringIO(res.text), encoding='euc-kr')
    except Exception as e:
        # 상장폐지, 일시적 트래픽 차단, 혹은 예기치 못한 에러
        return None

    for t in tables:
        if isinstance(t.columns, pd.MultiIndex):
            col0_vals = t.iloc[:, 0].astype(str).values
            if any("매출액" in str(v) for v in col0_vals):
                # 4th column is typically the latest Annual Actual or Estimate (e.g. 2024.12(E))
                # 3rd column is the last closed Actual. We will prefer the 4th, if NaN, fallback to 3rd.
                latest_annual_col = t.columns[4]
                fallback_annual_col = t.columns[3]
                
                results = {"Ticker": ticker, "Year": latest_annual_col[1]}
                has_data = False
                
                for _, row in t.iterrows():
                    indicator = str(row.iloc[0]).strip()
                    val = row[latest_annual_col]
                    
                    # Fallback logic if Estimate is missing (e.g., small cap stocks don't have (E))
                    if pd.isna(val) or val == '-' or val == 'NaN' or str(val).strip() == '':
                        val = row[fallback_annual_col]
                        results["Year"] = fallback_annual_col[1] # fallback year
                    
                    if pd.isna(val) or val == '-':
                        val = None
                    else:
                        try:
                            val = float(str(val).replace(',', ''))
                        except:
                            val = None
                            
                    if indicator == "매출액": results["Revenue"] = val
                    elif indicator == "영업이익": results["Operating_Income"] = val
                    elif indicator == "당기순이익": results["Net_Income"] = val
                    elif indicator == "ROE(지배주주)": results["ROE"] = val
                    elif indicator == "부채비율": results["Debt_Ratio"] = val
                    elif indicator == "PER(배)": results["PER"] = val
                    elif indicator == "PBR(배)": results["PBR"] = val
                    
                    if val is not None:
                        has_data = True
                
                if has_data:
                    return results
                break
                
    return None

def fetch_and_save_fundamentals():
    print(f"🚀 [Fundamental Fetcher] 네이버 금융 재무/가치 지표 크롤링 및 캐싱 시작...")
    
    os.makedirs(CACHE_DIR, exist_ok=True)
    tickers = load_tickers()
    
    import sys
    if "--test" in sys.argv:
        print("⚠️ [Test] 테스트 모드: 삼성전자, SK하이닉스 2종목만 수집합니다.")
        tickers = ["005930", "000660"]
    
    # Checkpointing: 차단 감지 및 이어받기 지원
    downloaded_tickers = set()
    for f in os.listdir(CACHE_DIR):
        if f.endswith(f".{SAVE_FORMAT}"):
            downloaded_tickers.add(f.split('.')[0])
            
    tickers_to_fetch = [t for t in tickers if t not in downloaded_tickers]
    
    if downloaded_tickers:
        print(f"🔄 이미 캐시된 종목 {len(downloaded_tickers)}개를 건너뛰고 나머지 {len(tickers_to_fetch)}개를 수집합니다.")
    
    print("네이버 봇 차단(IP Band) 방어를 위해 약 0.5초~1.2초의 무작위 딜레이가 포함됩니다. (전체 기준 약 30~50분 소요)")
    
    try:
        for ticker in tqdm(tickers_to_fetch, desc="Naver 실적 크롤링"):
            
            # API 호출 에러 대비 재시도 블록
            retries = 3
            for attempt in range(retries):
                try:
                    record = parse_naver_finance(ticker)
                    if record:
                        df = pl.DataFrame([record])
                        cache_path = os.path.join(CACHE_DIR, f"{ticker}.{SAVE_FORMAT}")
                        if SAVE_FORMAT == "parquet":
                            df.write_parquet(cache_path)
                        else:
                            df.write_csv(cache_path)
                    break # 성공 시 루프 탈출
                except Exception as e:
                    wait_time = 3 * (attempt + 1)
                    time.sleep(wait_time)
            
            # 차단 방지를 위한 랜덤 슬립. 네이버의 경우 0.5~1.2초 휴식이 안티밴 룰.
            time.sleep(random.uniform(0.5, 1.2))
            
    except KeyboardInterrupt:
        print("\n중단 키(Ctrl+C) 감지. 현재까지 수집된 내역만 즉시 저장 모드로 돌입합니다.")
        
    print("💾 수집 완료. 캐시 블록들을 병합 중...")
    cache_files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR) if f.endswith(f".{SAVE_FORMAT}")]
    
    if not cache_files:
        print("❌ 수집된 재무 데이터가 없습니다.")
        return
        
    if SAVE_FORMAT == "parquet":
        final_df = pl.scan_parquet(cache_files).collect()
    else:
        final_df = pl.scan_csv(cache_files).collect()

    save_path = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")
    if os.path.exists(save_path):
        os.remove(save_path) # 충돌 방지
        
    if SAVE_FORMAT == "parquet":
        final_df.write_parquet(save_path)
    else:
        final_df.write_csv(save_path)
        
    print(f"✅ 네이버 증권 재무 데이터(매출/순이익/ROE/부채비율/PER 등) 핵심요약본 생성 완료. 총 {len(final_df)}개 종목 병합.")
    print(f"👉 저장 위치: {save_path}")

if __name__ == "__main__":
    fetch_and_save_fundamentals()
