import polars as pl
import pandas as pd
import numpy as np
import os

DATA_DIR = "/Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/data"

def analyze_stock(ticker, name):
    print(f"\n==================== {name} ({ticker}) 분석 ====================")
    
    # 1. 주가 데이터 로딩 및 정렬
    market_path = os.path.join(DATA_DIR, "krx_market_3years.parquet")
    df_m = pl.read_parquet(market_path)
    df_stock = df_m.filter(pl.col("Ticker") == ticker).sort("Date")
    
    if df_stock.height == 0:
        print(f"❌ {name} ({ticker})의 주가 데이터가 없습니다.")
        return
        
    df_pd = df_stock.to_pandas()
    df_pd['Date'] = pd.to_datetime(df_pd['Date'])
    
    # 최근 120일 데이터 대상
    df_recent = df_pd.tail(120).copy()
    
    # 52주 최고가/최저가 및 현재가
    high_52w = df_pd['High'].max()
    low_52w = df_pd['Low'].min()
    current_close = df_recent['Close'].iloc[-1]
    
    # 이동평균선 정배열 여부 확인
    df_recent['MA20'] = df_recent['Close'].rolling(20).mean()
    df_recent['MA50'] = df_recent['Close'].rolling(50).mean()
    df_recent['MA150'] = df_recent['Close'].rolling(150).mean() if len(df_pd) >= 150 else None
    df_recent['MA200'] = df_recent['Close'].rolling(200).mean() if len(df_pd) >= 200 else None
    
    # 최근 재무 정보 로딩
    fund_path = os.path.join(DATA_DIR, "naver_fundamentals.parquet")
    fund_info = None
    if os.path.exists(fund_path):
        df_f = pl.read_parquet(fund_path)
        df_f_stock = df_f.filter(pl.col("Ticker") == ticker)
        if df_f_stock.height > 0:
            fund_info = df_f_stock.to_pandas().iloc[0].to_dict()
            
    # 최근 120일 동안의 극점 탐색 및 VCP 수축 분석
    # 간단한 로컬 극점(Peak/Trough) 탐지를 통해 VCP 수축폭 계산
    closes = df_recent['Close'].values
    highs = df_recent['High'].values
    lows = df_recent['Low'].values
    vols = df_recent['Volume'].values
    
    # VCP 수축 추정 알고리즘
    # 최근 100일 내에서 극대점과 극소점의 파동 폭을 계산
    # 1. 100일간 최고가와 최저가 (첫번째 큰 파동)
    h1 = highs.max()
    h1_idx = highs.argmax()
    l1 = lows[h1_idx:].min() if len(lows[h1_idx:]) > 0 else lows.min()
    l1_idx = h1_idx + lows[h1_idx:].argmin() if len(lows[h1_idx:]) > 0 else lows.argmin()
    
    wave1_drop = (h1 - l1) / h1 * 100
    wave1_days = l1_idx - h1_idx
    
    # 2. 첫번째 저점 l1_idx 이후의 최고가와 그 이후의 최저가 (두번째 수축 파동)
    wave2_drop = None
    wave2_days = None
    l2_idx = len(closes) - 1
    if l1_idx < len(highs) - 5:
        h2 = highs[l1_idx:].max()
        h2_idx = l1_idx + highs[l1_idx:].argmax()
        if h2_idx < len(lows) - 2:
            l2 = lows[h2_idx:].min()
            l2_idx = h2_idx + lows[h2_idx:].argmin()
            wave2_drop = (h2 - l2) / h2 * 100
            wave2_days = l2_idx - h2_idx
            
    # 3. 세번째 수축 파동 (l2_idx 이후)
    wave3_drop = None
    wave3_days = None
    if wave2_drop is not None and l2_idx < len(highs) - 3:
        h3 = highs[l2_idx:].max()
        h3_idx = l2_idx + highs[l2_idx:].argmax()
        if h3_idx < len(lows) - 1:
            l3 = lows[h3_idx:].min()
            l3_idx = h3_idx + lows[h3_idx:].argmin()
            wave3_drop = (h3 - l3) / h3 * 100
            wave3_days = l3_idx - h3_idx

    # 최근 5일간의 거래량 상태 (평균 대비)
    avg_vol_20 = df_recent['Volume'].rolling(20).mean().iloc[-1]
    latest_vol = df_recent['Volume'].iloc[-1]
    vol_ratio = latest_vol / avg_vol_20 if avg_vol_20 > 0 else 0
    
    # 최근 20일 거래량 감소 트렌드 확인 (수축 마지막 단계에서의 거래량 메마름)
    vol_dryness = "N/A"
    if len(df_recent) >= 20:
        recent_10d_vol = df_recent['Volume'].tail(10).mean()
        prev_10d_vol = df_recent['Volume'].iloc[-20:-10].mean()
        if recent_10d_vol < prev_10d_vol:
            vol_dryness = f"감소 중 (최근10일 평균이 이전10일 평균 대비 {((prev_10d_vol - recent_10d_vol)/prev_10d_vol)*100:.1f}% 감소)"
        else:
            vol_dryness = f"증가 중 (최근10일 평균이 이전10일 평균 대비 {((recent_10d_vol - prev_10d_vol)/prev_10d_vol)*100:.1f}% 증가)"

    # 결과 출력
    print(f"현재가: {current_close:,.0f}원")
    print(f"52주 최고가: {high_52w:,.0f}원 (현재가 대비 {((high_52w - current_close)/high_52w)*100:.1f}% 아래)")
    print(f"52주 최저가: {low_52w:,.0f}원 (현재가 대비 {((current_close - low_52w)/low_52w)*100:.1f}% 위)")
    
    print("\n--- 이평선 상태 ---")
    ma20 = df_recent['MA20'].iloc[-1]
    ma50 = df_recent['MA50'].iloc[-1]
    print(f"MA20: {ma20:,.1f}원 | MA50: {ma50:,.1f}원")
    is_bullish_ma = current_close > ma20 > ma50
    print(f"정배열(현재가 > MA20 > MA50) 여부: {is_bullish_ma}")

    print("\n--- VCP 구조 분석 (수축 파동) ---")
    print(f"1차 수축(Wave 1): 폭 -{wave1_drop:.2f}% | 기간 {wave1_days}일")
    if wave2_drop is not None:
        print(f"2차 수축(Wave 2): 폭 -{wave2_drop:.2f}% | 기간 {wave2_days}일")
    if wave3_drop is not None:
        print(f"3차 수축(Wave 3): 폭 -{wave3_drop:.2f}% | 기간 {wave3_days}일")
    print(f"최근 거래량 메마름(Dryness): {vol_dryness}")
    print(f"최근일 거래량 돌파 강도: {vol_ratio:.2f}x (20일 평균 거래량 대비)")

    print("\n--- 재무 모멘텀 ---")
    if fund_info:
        for k, v in fund_info.items():
            if k != 'Ticker':
                print(f"{k}: {v}")
    else:
        print("재무 정보 없음")

analyze_stock("126340", "비나텍")
analyze_stock("298020", "효성티앤씨")
