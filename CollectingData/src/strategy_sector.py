import os
import polars as pl
import pandas as pd
from config import DATA_DIR, SAVE_FORMAT
from market_regime import load_regime

# 방어 섹터 키워드 (하락장/박스권에서 가중치 부여)
DEFENSIVE_SECTORS = [
    "의약품", "제약", "바이오", "음식료", "식품", "통신", "유틸리티",
    "전기", "가스", "수도", "보험", "은행", "의료", "건강"
]

def load_data():
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    fund_path = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")
    
    try:
        if SAVE_FORMAT == "parquet":
            df_market = pl.read_parquet(market_path)
            df_sector = pl.read_parquet(sector_path)
            df_f = pl.read_parquet(fund_path) if os.path.exists(fund_path) else None
        else:
            df_market = pl.read_csv(market_path)
            df_sector = pl.read_csv(sector_path)
            df_f = pl.read_csv(fund_path) if os.path.exists(fund_path) else None
    except Exception as e:
        print(f"❌ 데이터 로드 실패. 데이터 수집이 선행되어야 합니다: {e}")
        return None, None, None
        
    return df_market, df_sector, df_f

def run_strategy():
    print("=" * 60)
    print(" 🔄 탑다운 섹터 순환매 (Sector Rotation) 시뮬레이션")
    print("=" * 60)
    
    # 시장 국면 로드
    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    print(f"🌡️ 현재 시장 국면: {regime}")
    
    df_market, df_sector, df_f = load_data()
    if df_market is None: return

    print("📊 190만행 모멘텀 타임시리즈 연산 중... (Polars)")

    df_market = df_market.sort(["Ticker", "Date"])
    
    df_momentum = df_market.with_columns([
        (pl.col("Close") / pl.col("Close").shift(20).over("Ticker") - 1).alias("ROC_20"),
        (pl.col("Close") / pl.col("Close").shift(5).over("Ticker") - 1).alias("ROC_5"),
        pl.col("Close").rolling_mean(window_size=20).over("Ticker").alias("MA_20"),
        pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
        pl.col("Volume").rolling_mean(window_size=5).over("Ticker").alias("Vol_MA_5"),
        pl.col("High").rolling_max(window_size=250).over("Ticker").alias("High_52W"),
        pl.col("Low").rolling_min(window_size=250).over("Ticker").alias("Low_52W")
    ])

    latest_date = df_momentum.select(pl.col("Date").max()).item()
    print(f"📅 기준 영업일: {latest_date}")
    
    df_latest = df_momentum.filter(pl.col("Date") == latest_date)
    df_latest = df_latest.drop_nulls(subset=["ROC_20", "ROC_5"])
    
    # 병합
    df_merged = df_latest.join(df_sector, left_on="Ticker", right_on="Code", how="inner")
    df_merged = df_merged.drop_nulls(subset=["Sector"])

    if df_f is not None:
        df_merged = df_merged.join(df_f, on="Ticker", how="left")
    else:
        df_merged = df_merged.with_columns([
            pl.lit(1.0).alias("Operating_Income"),
            pl.lit(100.0).alias("Debt_Ratio")
        ])

    # ZOMBIE STOCK FILTER
    df_merged = df_merged.filter(
        (pl.col("Sector").is_not_null()) &
        (pl.col("Ticker").str.ends_with("0")) &
        (~pl.col("Name").str.contains("스팩")) &
        (pl.col("Operating_Income") > 0) &
        (pl.col("Debt_Ratio") < 300)
    )

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # 국면별 모멘텀 스코어 가중치 조정
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    if regime == "BULL":
        # 상승장: 공격적 모멘텀 (20일 중시)
        roc20_weight, roc5_weight = 0.6, 0.4
        print("  → [BULL] 공격적 모멘텀 가중 모드")
    elif regime == "SIDEWAYS":
        # 박스권: 단기 반등(5일) 중시
        roc20_weight, roc5_weight = 0.4, 0.6
        print("  → [SIDEWAYS] 단기 반등 모멘텀 가중 모드")
    else:  # BEAR
        # 하락장: 방어섹터 가산점 부여, 덜 빠진 종목 우선
        roc20_weight, roc5_weight = 0.3, 0.7
        print("  → [BEAR] ⚠️ 방어 섹터 전환 + 낙폭 제한 모드")

    df_merged = df_merged.with_columns(
        ((pl.col("ROC_20") * roc20_weight) + (pl.col("ROC_5") * roc5_weight)).alias("Momentum_Score")
    )

    # 하락장/박스권에서 방어 섹터 보너스
    if regime in ("BEAR", "SIDEWAYS"):
        defensive_pattern = "|".join(DEFENSIVE_SECTORS)
        df_merged = df_merged.with_columns(
            pl.when(
                pl.col("Sector").str.contains(defensive_pattern) | 
                pl.col("Industry").str.contains(defensive_pattern)
            ).then(pl.col("Momentum_Score") + 0.03)  # 3%p 보너스
            .otherwise(pl.col("Momentum_Score"))
            .alias("Momentum_Score")
        )
        print(f"  → 방어 섹터 보너스 +3%p 적용 (키워드: {', '.join(DEFENSIVE_SECTORS[:5])}...)")

    # Top-Down: 섹터별 점수 롤업
    sector_scores = df_merged.group_by("Sector").agg([
        pl.col("Momentum_Score").median().alias("Sector_Score"),
        pl.len().alias("Stock_Count")
    ]).filter(pl.col("Stock_Count") >= 3)
    
    top_sectors = sector_scores.sort("Sector_Score", descending=True).head(5)
    print("\n🏆 [Top 5 주도 테마/섹터]")
    for row in top_sectors.iter_rows(named=True):
        print(f" - {row['Sector']:<15} : 평균 모멘텀 스코어 {row['Sector_Score']*100:5.2f} (편입종목: {row['Stock_Count']}개)")

    # 하락장 현금 보유 경고
    top_sector_score = top_sectors.select(pl.col("Sector_Score").max()).item()
    if regime == "BEAR" and top_sector_score < -0.05:
        print("\n⚠️ [경고] 최고 섹터 모멘텀이 -5% 미만입니다. 현금 보유를 강력 권장합니다.")
        
    top_sector_names = top_sectors["Sector"].to_list()
    
    # 섹터 내 주도주 필터
    df_top_stocks = df_merged.filter(pl.col("Sector").is_in(top_sector_names))
    
    # 국면별 종목 필터 조건
    if regime == "BULL":
        df_filtered = df_top_stocks.filter(
            (pl.col("Close") > (pl.col("MA_20") * 0.95)) &
            (pl.col("Vol_MA_5") > 100000)
        )
    elif regime == "SIDEWAYS":
        df_filtered = df_top_stocks.filter(
            (pl.col("Close") > (pl.col("MA_20") * 0.90)) &  # MA_20 10% 아래까지 허용
            (pl.col("Vol_MA_5") > 50000)                      # 거래량 완화
        )
    else:  # BEAR
        df_filtered = df_top_stocks.filter(
            (pl.col("Close") > pl.col("MA_200") * 0.80) &     # MA_200 20% 이내
            (pl.col("Vol_MA_5") > 50000) &
            (pl.col("Change") > -3)                             # 급락주 제외 (-3% 미만 컷)
        )
    
    df_final = df_filtered.sort("Momentum_Score", descending=True).head(30)
    
    output_cols = ["Name", "Ticker", "Sector", "Industry", "Close", "ROC_20", "ROC_5", "Momentum_Score", "High_52W", "Low_52W"]
    df_output = df_final.select(output_cols)
    
    # 저장
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
        
    excel_path = os.path.join(save_dir, "sector_rotation_top30.xlsx")
    json_path = os.path.join(save_dir, "sector_rotation_top30.json")
    
    df_pd = df_output.to_pandas()
    
    # ── 프론트엔드 및 엑셀용 포맷팅 (별도 컬럼 혹은 변환) ──
    # JSON에서는 원본 숫자를 유지하고, Display용 필드를 추가하거나 
    # 프론트엔드에서 처리하도록 유도. 여기서는 호환성을 위해 원본 필드 유지 전략 취함.
    
    # 원본 숫자 복사 (프론트엔드용)
    df_pd["Close_Num"] = df_pd["Close"]
    df_pd["Score"]     = df_pd["Momentum_Score"].apply(lambda x: round(x * 100, 2))
    
    # 기존 필드는 엑셀/화면 표시용 문자열로 변환
    df_pd["Close"]      = df_pd["Close"].apply(lambda x: f"{x:,.0f} 원")
    df_pd["ROC_20_Str"] = df_pd["ROC_20"].apply(lambda x: f"{x*100:.2f}%")
    df_pd["ROC_5"]      = df_pd["ROC_5"].apply(lambda x: f"{x*100:.2f}%")
    df_pd["High_52W"]   = df_pd["High_52W"].apply(lambda x: f"{x:,.0f} 원" if pd.notna(x) else "-")
    df_pd["Low_52W"]    = df_pd["Low_52W"].apply(lambda x: f"{x:,.0f} 원" if pd.notna(x) else "-")
    
    df_pd.index = range(1, len(df_pd) + 1)
    df_pd.index.name = "Rank"
    
    df_pd.to_excel(excel_path)
    df_pd.reset_index().to_json(json_path, orient="records", force_ascii=False)
    
    print("\n🚀 [Top 주도 섹터 내 찐 대장주(재무검증) 베스트 30 리스트 추출 완료]")
    print(f"✅ 엑셀 및 웹앱용 JSON 저장 완료:\n  ▶ {excel_path}\n  ▶ {json_path}")

if __name__ == "__main__":
    run_strategy()
