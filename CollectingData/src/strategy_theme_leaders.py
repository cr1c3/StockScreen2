import os
import json
import polars as pl
from config import DATA_DIR, SAVE_FORMAT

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

def compute_theme_leaders(df_merged: pl.DataFrame) -> list:
    """
    당일 상한가 및 급등주의 군집(Clustering) 현상을 분석하여 주도 테마와 대장주를 자동 추출합니다.
    
    1. Surge Detection (급등주 필터링):
       - Change >= 10.0 또는 (Value >= 3 * Value_MA_20 이고 Change >= 5.0)
       - 거래대금(Value) >= 30억 (3,000,000,000) 이상인 종목
    2. Clustering (섹터/테마 그룹핑):
       - Sector 기준 groupby
       - 동일 섹터 내 2개 이상의 급등 종목이 발생한 경우에만 인정
    3. Scoring & Leader Identification:
       - 테마 강도(Score) = Normalize (평균 상승률 * 총 거래대금 합산)
       - 테마 내 상승률 내림차순, 거래대금 내림차순 정렬하여 대장주 배치
    """
    # 필수 컬럼 검사 및 계산
    required_cols = ["Ticker", "Name", "Sector", "Change", "Value", "Value_MA_20"]
    for col in required_cols:
        if col not in df_merged.columns:
            if col == "Value":
                df_merged = df_merged.with_columns((pl.col("Close") * pl.col("Volume")).alias("Value"))
            elif col == "Value_MA_20":
                if "Value" not in df_merged.columns:
                    df_merged = df_merged.with_columns((pl.col("Close") * pl.col("Volume")).alias("Value"))
                df_merged = df_merged.with_columns(
                    pl.col("Value").rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20")
                )
    
    # 1. Surge Detection (급등주 필터링)
    df_surging = df_merged.filter(
        (pl.col("Value") >= 3_000_000_000) &
        (
            (pl.col("Change") >= 10.0) |
            ((pl.col("Value") >= 3 * pl.col("Value_MA_20")) & (pl.col("Change") >= 5.0))
        )
    )
    
    if df_surging.height == 0:
        print("ℹ️ 급등 조건을 만족하는 종목이 없습니다.")
        return []
        
    # 2. Clustering (섹터/테마 그룹핑)
    # 각 섹터별 급등 종목 개수 계산
    sector_counts = df_surging.group_by("Sector").agg(pl.len().alias("sector_count"))
    
    # 같은 섹터 내에서 2개 이상의 급등 종목이 발생한 경우에만 유효한 테마로 인정
    df_clustered = df_surging.join(sector_counts, on="Sector").filter(pl.col("sector_count") >= 2)
    
    if df_clustered.height == 0:
        print("ℹ️ 같은 섹터 내에서 2개 이상 급등 종목이 발생한 테마가 없습니다.")
        return []
        
    # 3. Scoring & Leader Identification
    # 테마 강도(Score) = 해당 테마에 속한 급등 종목들의 평균 상승률 * 총 거래대금 합산
    sector_metrics = df_clustered.group_by("Sector").agg([
        pl.col("Change").mean().alias("mean_change"),
        pl.col("Value").sum().alias("total_value"),
        pl.len().alias("stocks_count")
    ])
    
    # raw score 계산
    sector_metrics = sector_metrics.with_columns(
        (pl.col("mean_change") * pl.col("total_value")).alias("raw_score")
    )
    
    # 정규화 (Min-Max 정규화 후 50~99점 사이로 매핑, 단일 테마인 경우 85.0점 부여)
    raw_scores = sector_metrics["raw_score"].to_list()
    min_raw = min(raw_scores) if raw_scores else 0
    max_raw = max(raw_scores) if raw_scores else 0
    
    if max_raw > min_raw:
        sector_metrics = sector_metrics.with_columns(
            (50.0 + 49.0 * (pl.col("raw_score") - min_raw) / (max_raw - min_raw)).round(1).alias("avg_score")
        )
    else:
        sector_metrics = sector_metrics.with_columns(pl.lit(85.0).alias("avg_score"))
        
    # 각 테마별 종목들을 정렬하여 최종 포맷 빌드
    # 상승률 내림차순, 거래대금 내림차순 정렬
    df_clustered_sorted = df_clustered.sort(["Sector", "Change", "Value"], descending=[False, True, True])
    
    metrics_dict = {row["Sector"]: row["avg_score"] for row in sector_metrics.to_dicts()}
    
    from collections import defaultdict
    theme_stocks = defaultdict(list)
    
    for row in df_clustered_sorted.to_dicts():
        sector = row["Sector"]
        change_val = row["Change"]
        # 상승률 포맷팅 (+기호 부착)
        roc_str = f"+{change_val:.1f}%" if change_val > 0 else f"{change_val:.1f}%"
        theme_stocks[sector].append({
            "Ticker": row["Ticker"],
            "Name": row["Name"],
            "ROC_20": roc_str  # 프론트엔드가 렌더링하는 필드명
        })
        
    # 테마들을 avg_score 기준 내림차순 정렬하여 결과 리스트 생성
    sorted_sectors = sorted(metrics_dict.items(), key=lambda x: x[1], reverse=True)
    
    themes = []
    for sector_name, avg_score in sorted_sectors:
        themes.append({
            "theme": sector_name,
            "avg_score": avg_score,
            "stocks": theme_stocks[sector_name]
        })
        
    return themes

def run_strategy():
    print("=" * 60)
    print(" 🚀 주도 테마(Theme Leaders) 및 대장주 자동 추출 모듈")
    print("=" * 60)
    
    df_market, df_sector, df_f = load_data()
    if df_market is None: return
    
    df_market = df_market.sort(["Ticker", "Date"])
    
    # 필요한 지표 계산
    df_momentum = df_market.with_columns([
        (pl.col("Close") * pl.col("Volume")).alias("Value"),
        (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20"),
    ])
    
    latest_date = df_momentum.select(pl.col("Date").max()).item()
    print(f"📅 기준 영업일: {latest_date}")
    
    df_latest = df_momentum.filter(pl.col("Date") == latest_date)
    df_merged = df_latest.join(df_sector, left_on="Ticker", right_on="Code", how="inner")
    df_merged = df_merged.drop_nulls(subset=["Sector"])
    
    # 좀비 주식 필터 (스팩 제외)
    df_merged = df_merged.filter(
        (pl.col("Sector").is_not_null()) &
        (pl.col("Ticker").str.ends_with("0")) &
        (~pl.col("Name").str.contains("스팩"))
    )
    
    # 테마 추출 알고리즘 실행
    themes = compute_theme_leaders(df_merged)
    
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    json_path = os.path.join(save_dir, "theme_leaders.json")
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(themes, f, ensure_ascii=False, indent=4)
        
    print(f"✅ 주도 테마 및 대장주 추출 완료 (총 {len(themes)}개 테마 저장): {json_path}")
    if themes:
        print(f"  👉 TOP 1 테마: {themes[0]['theme']} (대장주: {themes[0]['stocks'][0]['Name']})")

if __name__ == "__main__":
    run_strategy()
