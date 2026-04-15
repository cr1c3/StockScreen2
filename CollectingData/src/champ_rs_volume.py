import os
import json
import polars as pl
import pandas as pd
from config import DATA_DIR, SAVE_FORMAT
from market_regime import load_regime

def load_data():
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    fund_path = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")
    
    try:
        if SAVE_FORMAT == "parquet":
            df_m = pl.read_parquet(market_path)
            df_s = pl.read_parquet(sector_path)
            df_f = pl.read_parquet(fund_path) if os.path.exists(fund_path) else None
        else:
            df_m = pl.read_csv(market_path)
            df_s = pl.read_csv(sector_path)
            df_f = pl.read_csv(fund_path) if os.path.exists(fund_path) else None
    except Exception as e:
        print(f"❌ 데이터 로드 실패: {e}")
        return None, None, None
    return df_m, df_s, df_f

def format_output(df_final: pl.DataFrame, title: str, output_cols: list, json_filename: str, regime: str = "SIDEWAYS"):
    df_pd = df_final.to_pandas()
    df_pd.index = range(1, len(df_pd) + 1)
    
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    json_path = os.path.join(save_dir, json_filename)
    
    out_list = []
    for rank, row in df_pd.iterrows():
        item = {
            "Rank": rank,
            "Name": row["Name"],
            "Ticker": row["Ticker"],
            "Sector": row["Sector"] if "Sector" in row and pd.notna(row["Sector"]) else "기타"
        }
        item["Value1"] = output_cols[0][1](row[output_cols[0][0]]) if output_cols[0][0] in row and pd.notna(row[output_cols[0][0]]) else "-"
        item["Value2"] = output_cols[1][1](row[output_cols[1][0]]) if output_cols[1][0] in row and pd.notna(row[output_cols[1][0]]) else "-"
        item["Value3"] = output_cols[2][1](row[output_cols[2][0]]) if output_cols[2][0] in row and pd.notna(row[output_cols[2][0]]) else "-"
        item["Regime"] = regime
        out_list.append(item)
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(out_list, f, ensure_ascii=False)
    print(f"✅ {title} 저장 완료 (Top {len(df_pd)}종목)")

def run_strategy():
    df_m, df_s, df_f = load_data()
    if df_m is None: return
    
    # 시장 국면 로드
    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    
    print("=" * 60)
    print(" 🏆 6대 마스터: 데이빗 라이언 RS & Volume (JDL / Flat Base)")
    print(f" 🌡️ 현재 시장 국면: {regime}")
    print("=" * 60)
    
    df_m = df_m.sort(["Ticker", "Date"])
    
    df_ind = df_m.with_columns([
        pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("MA_50"),
        pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA_150"),
        pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
        
        pl.col("Volume").rolling_mean(window_size=50).over("Ticker").alias("Vol_MA_50"),
        pl.col("Volume").rolling_mean(window_size=10).over("Ticker").alias("Vol_MA_10"),
        
        pl.col("High").rolling_max(window_size=15).over("Ticker").shift(1).over("Ticker").alias("Max_High_15"),
        pl.col("High").rolling_max(window_size=20).over("Ticker").shift(1).over("Ticker").alias("Max_High_20"),
        pl.col("Low").rolling_min(window_size=20).over("Ticker").shift(1).over("Ticker").alias("Min_Low_20"),
        
        (pl.col("Close") / pl.col("Close").shift(120).over("Ticker") - 1).alias("Return_6M")
    ]).with_columns([
        pl.col("MA_200").shift(20).over("Ticker").alias("Prev_MA_200_20"),
        ((pl.col("Max_High_20") / pl.col("Min_Low_20")) - 1).alias("Base_Spread_20")
    ])

    latest_date = df_ind.select(pl.col("Date").max()).item()
    print(f"📅 기준일: {latest_date}")
    
    df_latest = df_ind.filter(pl.col("Date") == latest_date)
    df_merged = df_latest.join(df_s, left_on="Ticker", right_on="Code", how="left")
    
    if df_f is not None:
        df_merged = df_merged.join(df_f, on="Ticker", how="left")
    else:
        df_merged = df_merged.with_columns([
            pl.lit(1.0).alias("Operating_Income"), 
            pl.lit(100.0).alias("Debt_Ratio")
        ])

    df_merged = df_merged.filter(
        (pl.col("Sector").is_not_null()) &
        (pl.col("Ticker").str.ends_with("0")) &
        (~pl.col("Name").str.contains("스팩")) &
        (pl.col("Operating_Income") > 0) &
        (pl.col("Debt_Ratio") < 300)
    )

    num_stocks = df_merged.height
    if num_stocks > 0:
        df_merged = df_merged.with_columns(
            (pl.col("Return_6M").rank(descending=True) / num_stocks * 100).alias("RS_Rank_Pct")
        )
    else:
        df_merged = df_merged.with_columns(pl.lit(50.0).alias("RS_Rank_Pct"))
    
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # S6. 데이빗 라이언 RS & Volume / JDL / Flat Base 돌파
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # 이 전략은 "확실한 상승장 주도주 필터"로 설계.
    # 국면별로 조건을 조절하되 근본 로직은 유지.
    
    if regime == "BULL":
        rs_threshold = 10.0
        vol_multiplier = 1.5
        print("  → [BULL] 정상 작동 (RS 상위 10%, Vol 150%)")
    elif regime == "SIDEWAYS":
        rs_threshold = 15.0    # 상위 15%로 완화
        vol_multiplier = 1.3   # 거래량 130%로 완화
        print("  → [SIDEWAYS] 조건 완화 (RS 상위 15%, Vol 130%)")
    else:  # BEAR
        rs_threshold = 20.0    # 상위 20%로 대폭 완화
        vol_multiplier = 1.2
        print("  → [BEAR] ⚠️ 대폭 완화 (RS 상위 20%, Vol 120%) — 하락장 소수 강자 탐색")
    
    # 추세 필터 — 하락장에서는 정배열 조건 일부 완화
    if regime == "BEAR":
        trend_filter = (
            (pl.col("Close") > pl.col("MA_50")) &
            (pl.col("MA_50") > pl.col("MA_200"))
            # MA_150, MA_200 상방 조건은 제거하여 초기 반전 포착
        )
    else:
        trend_filter = (
            (pl.col("Close") > pl.col("MA_150")) &
            (pl.col("MA_150") > pl.col("MA_200")) &
            (pl.col("MA_50") > pl.col("MA_150")) &
            (pl.col("Close") > pl.col("MA_50")) &
            (pl.col("MA_200") > pl.col("Prev_MA_200_20"))
        )
    
    df_s6 = df_merged.filter(
        trend_filter &
        (pl.col("RS_Rank_Pct") <= rs_threshold) &
        (pl.col("Volume") >= pl.col("Vol_MA_50") * vol_multiplier) &
        (pl.col("Change") > 0) &
        (
            (pl.col("Close") >= pl.col("Max_High_15")) | 
            ((pl.col("Close") >= pl.col("Max_High_20")) & (pl.col("Base_Spread_20") < 0.15))
        )
    )
    
    df_s6 = df_s6.with_columns(
        (pl.col("Volume") / pl.col("Vol_MA_50") * 100).alias("Vol_Surge_Pct")
    ).sort("Vol_Surge_Pct", descending=True).head(30)
    
    format_output(df_s6, "S6. 볼륨 및 RS 점돌파 (JDL)", [
        ("Close", lambda x: f"{x:,.0f}원"), 
        ("Vol_Surge_Pct", lambda x: f"거래량 폭발 {x:.0f}%"), 
        ("RS_Rank_Pct", lambda x: f"RS 상위 {x:.1f}%")
    ], "champ_ryan_jdl.json", regime)

if __name__ == "__main__":
    run_strategy()
