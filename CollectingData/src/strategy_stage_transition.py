import os
import json
import re
import io
import time
import requests
import polars as pl
import pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed
from config import DATA_DIR, SAVE_FORMAT
from market_regime import load_regime
from swing_score import calc_atr_stops

def fetch_market_caps_and_foreigner():
    """
    Naver Finance의 시가총액 페이지를 KOSPI/KOSDAQ 각각 15페이지씩 크롤링하여
    시가총액 상위 30%를 판단하고, 시가총액/상장주식수/외국인비율 기본값을 수집합니다.
    """
    print("🚀 [Stage Transition] Naver Finance 시가총액 및 기초 정보 수집 중...")
    
    def fetch_page(args):
        sosok, page = args
        url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
        try:
            res = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=5)
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(res.text, 'html.parser')
            table = soup.find('table', {'class': 'type_2'})
            if not table:
                return []
            rows = []
            for tr in table.find_all('tr'):
                a = tr.find('a', href=re.compile(r'/item/main\.naver\?code='))
                if a:
                    code = re.search(r'code=(\d+)', a['href']).group(1)
                    name = a.text.strip()
                    tds = tr.find_all('td')
                    if len(tds) > 8:
                        mcap_str = tds[6].text.strip().replace(',', '')
                        shares_str = tds[7].text.strip().replace(',', '')
                        frgn_str = tds[8].text.strip().replace(',', '')
                        try:
                            mcap = int(mcap_str) if mcap_str else 0
                            shares = int(shares_str) if shares_str else 0
                            frgn_ratio = float(frgn_str) if frgn_str else 0.0
                            rows.append({
                                "Ticker": code,
                                "Name": name,
                                "MarketCap": mcap,         # 억원 단위
                                "OutstandingShares": shares, # 천주 단위
                                "ForeignerRatio": frgn_ratio # % 단위
                            })
                        except:
                            pass
            return rows
        except Exception as e:
            print(f"  [Error] sosok={sosok} page={page} 수집 중 오류: {e}")
            return []

    tasks = []
    for sosok in [0, 1]:
        for page in range(1, 16):
            tasks.append((sosok, page))
            
    with ThreadPoolExecutor(max_workers=10) as executor:
        results = executor.map(fetch_page, tasks)
        
    all_stocks = []
    for r in results:
        all_stocks.extend(r)
        
    # 시가총액 기준으로 내림차순 정렬
    all_stocks.sort(key=lambda x: x["MarketCap"], reverse=True)
    
    # 딕셔너리로 매핑
    market_cap_dict = {s["Ticker"]: s for s in all_stocks}
    
    # 상위 30% 커트라인 산출
    # 전체 상장사 약 2500개 중 상위 30%는 대략 상위 750위 이내
    mcap_threshold = 0
    if len(all_stocks) >= 750:
        mcap_threshold = all_stocks[750]["MarketCap"]
    elif len(all_stocks) > 0:
        mcap_threshold = all_stocks[int(len(all_stocks) * 0.5)]["MarketCap"]
        
    print(f"✅ 시가총액 수집 완료 (총 {len(market_cap_dict)}개 종목 수집, 상위 30% 커트라인: {mcap_threshold:,} 억원)")
    return market_cap_dict, mcap_threshold

def fetch_detailed_investor_and_consensus(ticker):
    """
    각 후보군에 대해 Naver Finance의 투자자별 매매동향(frgn.naver)과 종목분석을 크롤링하여
    1. 3개월(60일) 외국인/기관 순매수 누적량
    2. 6개월(120일) 외국인 보유율 추세 (기울기)
    3. 실적 컨센서스 상향 여부 (올해 영업이익 전망치 > 작년 실제 영업이익)
    를 반환합니다.
    """
    headers = {'User-Agent': 'Mozilla/5.0'}
    
    # 1. 3개월/6개월 수급 및 보유율 수집 (frgn.naver 6개 페이지)
    all_rows = []
    for page in range(1, 7):
        url = f"https://finance.naver.com/item/frgn.naver?code={ticker}&page={page}"
        try:
            res = requests.get(url, headers=headers, timeout=5)
            dfs = pd.read_html(io.StringIO(res.text), encoding='euc-kr')
            t3 = dfs[3].dropna(subset=[('날짜', '날짜')])
            all_rows.append(t3)
            # 안티밴 룰
            time.sleep(0.15)
        except Exception:
            break
            
    if not all_rows:
        return {
            "inst_net_3m": 0,
            "frgn_net_3m": 0,
            "frgn_ratio_slope": 0.0,
            "latest_frgn_ratio": 0.0,
            "prev_frgn_ratio": 0.0,
            "earnings_growth": False,
            "growth_rate": 0.0
        }
        
    df_all = pd.concat(all_rows, ignore_index=True)
    
    # 컬럼 매핑
    inst_col = ('기관', '순매매량')
    frgn_col = ('외국인', '순매매량')
    ratio_col = ('외국인', '보유율')
    
    # 3개월 (최근 60행) 수급 누적
    df_3m = df_all.head(60).copy()
    df_3m[inst_col] = pd.to_numeric(df_3m[inst_col], errors='coerce').fillna(0)
    df_3m[frgn_col] = pd.to_numeric(df_3m[frgn_col], errors='coerce').fillna(0)
    
    inst_net_3m = df_3m[inst_col].sum()
    frgn_net_3m = df_3m[frgn_col].sum()
    
    # 6개월 (최근 120행) 외국인 보유율 추세 계산
    ratios = df_all[ratio_col].str.replace('%', '').astype(float, errors='ignore')
    ratios = pd.to_numeric(ratios, errors='coerce').dropna().tolist()
    
    frgn_ratio_slope = 0.0
    latest_frgn_ratio = ratios[0] if ratios else 0.0
    prev_frgn_ratio = ratios[-1] if ratios else 0.0
    
    # 노이즈를 피하기 위해 최근 10일 평균 vs 6개월 전 10일 평균 비교
    if len(ratios) >= 20:
        avg_latest = sum(ratios[:10]) / 10
        avg_oldest = sum(ratios[-10:]) / 10
        frgn_ratio_slope = avg_latest - avg_oldest
    elif len(ratios) > 1:
        frgn_ratio_slope = ratios[0] - ratios[-1]
        
    # 2. 실적 컨센서스 분석 (main.naver Table 4)
    earnings_growth = False
    growth_rate = 0.0
    try:
        url_main = f"https://finance.naver.com/item/main.naver?code={ticker}"
        res_main = requests.get(url_main, headers=headers, timeout=5)
        dfs_main = pd.read_html(io.StringIO(res_main.text), encoding='euc-kr')
        t4 = [df for df in dfs_main if any('매출액' in str(v) for v in df.iloc[:, 0].values)][0]
        
        # 영업이익 행 찾기
        op_row = t4[t4.iloc[:, 0].astype(str).str.contains('^영업이익$')]
        if not op_row.empty:
            annual_cols = [c for c in t4.columns if c[0] == '최근 연간 실적']
            if len(annual_cols) >= 2:
                # 마지막 두 개 연도 비교 (예: 2025.12 vs 2026.12(E))
                val_prev = op_row[annual_cols[-2]].values[0]
                val_latest = op_row[annual_cols[-1]].values[0]
                
                try:
                    v_prev = float(str(val_prev).replace(',', ''))
                    v_latest = float(str(val_latest).replace(',', ''))
                    if pd.notna(v_prev) and pd.notna(v_latest):
                        if v_latest > v_prev:
                            earnings_growth = True
                        if v_prev > 0:
                            growth_rate = ((v_latest - v_prev) / v_prev) * 100
                        elif v_latest > 0:
                            growth_rate = 100.0 # 흑자전환
                except Exception:
                    pass
    except Exception:
        pass
        
    return {
        "inst_net_3m": int(inst_net_3m),
        "frgn_net_3m": int(frgn_net_3m),
        "frgn_ratio_slope": float(frgn_ratio_slope),
        "latest_frgn_ratio": float(latest_frgn_ratio),
        "prev_frgn_ratio": float(prev_frgn_ratio),
        "earnings_growth": earnings_growth,
        "growth_rate": float(growth_rate)
    }

def run_strategy():
    print("=" * 60)
    # 1. 시가총액 정보 수집
    market_cap_dict, mcap_threshold = fetch_market_caps_and_foreigner()
    
    # 2. 로컬 마켓 데이터 로드 및 기술적 지표 연산 (Polars)
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    
    if not os.path.exists(market_path) or not os.path.exists(sector_path):
        print("❌ 시세 또는 섹터 데이터 파일이 존재하지 않습니다.")
        return
        
    df_m = pl.read_parquet(market_path).sort(["Ticker", "Date"])
    df_s = pl.read_parquet(sector_path)
    
    print("\n⏳ [Stage Transition] 기술적 지표 연산 중 (100MA, 150MA, 200MA, 52주 신고가)...")
    
    df_ind = df_m.with_columns([
        pl.col("Close").rolling_mean(window_size=100).over("Ticker").alias("MA_100"),
        pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA_150"),
        pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
        pl.col("High").rolling_max(window_size=250).over("Ticker").alias("High_52W"),
        (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20"),
        (pl.col("High") - pl.col("Low")).rolling_mean(window_size=14).over("Ticker").alias("ATR_14")
    ]).with_columns([
        pl.col("MA_200").shift(20).over("Ticker").alias("MA_200_20")
    ])
    
    latest_date = df_ind.select(pl.col("Date").max()).item()
    df_latest = df_ind.filter(pl.col("Date") == latest_date)
    
    # 3. 기술적 스크리닝 필터 적용
    #  - 조건1: 100MA > 150MA
    #  - 조건2: 150MA 와 200MA 차이 < 5% (abs(150MA - 200MA) / 200MA < 0.05)
    #  - 조건3: 200MA 기울기 상승 전환 (MA_200 >= MA_200_20 * 0.995)
    #  - 조건6: 52주 신고가 대비 -30% 이내 (Close >= High_52W * 0.70)
    #  - 추가유동성: 거래량 1만주 이상 & 최근 20일 평균 거래대금 15억 이상
    df_candidates = df_latest.filter(
        (pl.col("MA_100").is_not_null()) &
        (pl.col("MA_150").is_not_null()) &
        (pl.col("MA_200").is_not_null()) &
        (pl.col("MA_100") > pl.col("MA_150")) &
        ((pl.col("MA_150") - pl.col("MA_200")).abs() / pl.col("MA_200") < 0.05) &
        (pl.col("MA_200") >= pl.col("MA_200_20") * 0.995) &
        (pl.col("Close") >= pl.col("High_52W") * 0.70) &
        (pl.col("Volume") > 10000) &
        (pl.col("Value_MA_20") > 1500000000)
    )
    
    # Ticker와 Sector 조인
    df_candidates = df_candidates.join(df_s, left_on="Ticker", right_on="Code", how="left")
    
    # 좀비 주식 필터 (스팩 제외)
    df_candidates = df_candidates.filter(
        (~pl.col("Name").str.contains("스팩")) &
        (pl.col("Sector").is_not_null())
    )
    
    candidate_dicts = df_candidates.to_dicts()
    print(f"🔎 기술적 필터 통과 종목: {len(candidate_dicts)}개")
    
    # 4. 시가총액 상위 30% 및 업종 내 순위 연산
    # 각 종목의 시가총액(MarketCap)을 네이버 크롤링한 데이터에서 매칭하고
    # 섹터별로 그루핑하여 시총 순위를 부여합니다.
    final_candidates = []
    
    # 섹터별 종목 리스트 생성 (시총 순위 산출용)
    sector_stocks = {}
    for code, s in market_cap_dict.items():
        # krx_sectors 정보 매핑
        df_sec = df_s.filter(pl.col("Code") == code)
        if df_sec.height > 0:
            sec = df_sec.item(0, "Sector")
            if sec:
                if sec not in sector_stocks:
                    sector_stocks[sec] = []
                sector_stocks[sec].append(s)
                
    # 섹터별 시총 순위 정렬
    for sec, stocks in sector_stocks.items():
        stocks.sort(key=lambda x: x["MarketCap"], reverse=True)
        for idx, s in enumerate(stocks):
            s["SectorRank"] = idx + 1
            
    # 후보들에 대해 시총 및 수급 크롤링 진행
    for cand in candidate_dicts:
        ticker = cand["Ticker"]
        if ticker in market_cap_dict:
            mcap_info = market_cap_dict[ticker]
            cand["MarketCap"] = mcap_info["MarketCap"]
            cand["SectorRank"] = mcap_info.get("SectorRank", 999)
        else:
            # 크롤링 범위 밖에 있는 소형주 (시총 하위 70%)
            cand["MarketCap"] = 0
            cand["SectorRank"] = 999
            
    # 조건7: 시가총액 상위 30% 필터 (MarketCap >= mcap_threshold)
    # 또한 실용적으로 상위 750개 종목에 들어있는 경우에만 해당
    valid_candidates = [c for c in candidate_dicts if c["MarketCap"] >= mcap_threshold]
    print(f"📉 시가총액 상위 30% 필터 통과 종목: {len(valid_candidates)}개")
    
    if not valid_candidates:
        print("⚠️ 조건에 맞는 종목이 없습니다. 빈 리스트를 저장합니다.")
        save_empty_output(latest_date)
        return
        
    # 5. 후보군 상세 수급 및 실적 크롤링 진행 (ThreadPoolExecutor 이용)
    print("\n🔄 [Stage Transition] 외인/기관 3M 수급 및 컨센서스 데이터 크롤링 진행 중...")
    
    detailed_results = {}
    
    # 네이버 차단 방지를 위해 최대 workers 5개로 천천히 수집
    def crawl_job(ticker):
        return ticker, fetch_detailed_investor_and_consensus(ticker)
        
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(crawl_job, c["Ticker"]): c["Ticker"] for c in valid_candidates}
        for fut in as_completed(futures):
            t, res = fut.result()
            detailed_results[t] = res
            
    # 6. 복합 스코어 연산 및 최종 출력물 생성
    print("\n⚖️ [Stage Transition] 복합 멀티팩터 스코어 연산 및 최종 순위 산출 중...")
    scored_candidates = []
    
    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    
    for cand in valid_candidates:
        ticker = cand["Ticker"]
        details = detailed_results.get(ticker, {
            "inst_net_3m": 0, "frgn_net_3m": 0, "frgn_ratio_slope": 0.0,
            "latest_frgn_ratio": 0.0, "prev_frgn_ratio": 0.0, "earnings_growth": False, "growth_rate": 0.0
        })
        
        # 팩터 득점 계산
        score = 30  # 기술적 MA 조건 통과 기본 점수
        
        # 3M 외인 수급 양수
        if details["frgn_net_3m"] > 0:
            score += 15
        # 3M 기관 수급 양수
        if details["inst_net_3m"] > 0:
            score += 15
        # 6M 외인 비율 상승 추세
        if details["frgn_ratio_slope"] > 0:
            score += 15
        # 실적 컨센서스 상향
        if details["earnings_growth"]:
            score += 15
        # 업종 내 대표주 가점 (섹터 내 1위 또는 2위)
        sec_rank = cand["SectorRank"]
        if sec_rank in [1, 2]:
            score += 10
            
        cand_detail = {
            "Ticker": ticker,
            "Name": cand["Name"],
            "Sector": cand["Sector"],
            "Market": cand["Market"],
            "Close": int(cand["Close"]),
            "ROC_20": round(float(cand["Change"]), 2),
            "Score": score,
            "MarketCap": cand["MarketCap"],
            "SectorRank": sec_rank,
            "InstNet3M": details["inst_net_3m"],
            "FrgnNet3M": details["frgn_net_3m"],
            "FrgnRatioSlope": round(details["frgn_ratio_slope"], 2),
            "LatestFrgnRatio": round(details["latest_frgn_ratio"], 2),
            "EarningsGrowth": details["earnings_growth"],
            "GrowthRate": round(details["growth_rate"], 1),
            "ATR_14": cand["ATR_14"]
        }
        scored_candidates.append(cand_detail)
        
    # 스코어 내림차순 정렬 (동점 시 시가총액 큰 순)
    scored_candidates.sort(key=lambda x: (x["Score"], x["MarketCap"]), reverse=True)
    
    # 최종 결과물 포맷팅 및 파일 저장 (Top 10 종목 추출)
    output_list = []
    for rank, s in enumerate(scored_candidates[:10], 1):
        # UI Value 포맷팅
        mcap_val = s["MarketCap"]
        if mcap_val >= 10000:
            mcap_str = f"{mcap_val // 10000}조 {mcap_val % 10000}억"
        else:
            mcap_str = f"{mcap_val}억"
            
        value1 = f"{mcap_str} (섹터 {s['SectorRank']}위)"
        
        # Value2: 수급 요약 (단위 만주 변환)
        frgn_man = s["FrgnNet3M"] / 10000
        inst_man = s["InstNet3M"] / 10000
        value2 = f"3M 수급: 외인 {frgn_man:+.1f}만 / 기관 {inst_man:+.1f}만"
        
        # Value3: 컨센서스 및 트렌드
        trend_str = "외인증가" if s["FrgnRatioSlope"] > 0 else "외인감소"
        growth_str = "실적성장" if s["EarningsGrowth"] else "실적둔화"
        value3 = f"{growth_str} / {trend_str} ({s['FrgnRatioSlope']:+.1f}%)"
        
        # ATR 스톱 설정
        stops = calc_atr_stops(s["Close"], s["ATR_14"])
        
        item = {
            "Rank": rank,
            "Name": s["Name"],
            "Ticker": s["Ticker"],
            "Sector": s["Sector"] if s["Sector"] else "기타",
            "Value1": value1,
            "Value2": value2,
            "Value3": value3,
            "Close": s["Close"],
            "ROC_20": f"{s['ROC_20']:.1f}%",
            "Score": s["Score"],
            "ATR_Stop": stops["atr_stop"],
            "ATR_Target": stops["atr_target"],
            "Stop_Pct": stops["stop_pct"],
            "Target_Pct": stops["target_pct"],
            "Risk_Level": "HIGH" if stops["stop_pct"] < -10 else "MEDIUM" if stops["stop_pct"] < -6 else "LOW",
            "SwingScore": s["Score"],
            "WeeklyTrend": 100 if s["FrgnRatioSlope"] > 0 else 50,
            "Regime": regime
        }
        output_list.append(item)
        
    # JSON 파일 저장
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    json_path = os.path.join(save_dir, "champ_stage_transition.json")
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(output_list, f, ensure_ascii=False, indent=4)
        
    print(f"🎉 한국형 Stage 1 → 2 전환 스캐너 완료! 총 {len(output_list)}개 종목 저장.")
    print(f"👉 결과 파일: {json_path}")
    
def save_empty_output(latest_date):
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    json_path = os.path.join(save_dir, "champ_stage_transition.json")
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump([], f, ensure_ascii=False)

if __name__ == "__main__":
    run_strategy()
