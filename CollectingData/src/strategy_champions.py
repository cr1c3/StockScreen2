import os
import json
import polars as pl
import pandas as pd
from config import DATA_DIR, SAVE_FORMAT
from market_regime import load_regime
from swing_score import add_atr, calc_atr_stops, add_weekly_trend_score, add_swing_score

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
    """결과를 JSON으로 저장. ATR 기반 손절/목표가 및 SwingScore 포함."""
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
        
        # ── 프론트엔드 표준 필드 (Raw Numeric) ──
        item["Close"]    = float(row["Close"]) if "Close" in row and pd.notna(row["Close"]) else 0
        item["ROC_20"]   = f"{row['ROC_20']:.1f}%" if "ROC_20" in row and pd.notna(row["ROC_20"]) else "0.0%"
        # 점수는 Momentum_Score, swing_score, Score 등에서 유동적으로 선택
        score_val = row.get("Momentum_Score", row.get("swing_score", row.get("Score", 0)))
        item["Score"]    = round(float(score_val), 1) if pd.notna(score_val) else 0

        # ── ATR 기반 동적 손절가/목표가 (RRR 2:1) ──
        close_val = row.get("Close", 0)
        atr_val   = row.get("ATR_14", row.get("ATR_20", 0))
        stops = calc_atr_stops(close_val, atr_val)
        item["ATR_Stop"]      = stops["atr_stop"]
        item["ATR_Target"]    = stops["atr_target"]
        item["RRR"]           = stops["rrr"]
        item["Stop_Pct"]      = stops["stop_pct"]
        item["Target_Pct"]    = stops["target_pct"]
        
        # ── 기존 ATR 리스크 레벨 유지 (하위호환) ──
        atr_for_risk = atr_val if atr_val and atr_val > 0 else 0
        if atr_for_risk > 0 and close_val > 0:
            stop_loss_pct = (atr_for_risk * 1.5 / close_val) * 100
            item["Stop_Loss"] = f"-{stop_loss_pct:.1f}%"
            if stop_loss_pct > 10:
                item["Risk_Level"] = "HIGH"
            elif stop_loss_pct > 6:
                item["Risk_Level"] = "MEDIUM"
            else:
                item["Risk_Level"] = "LOW"
        else:
            item["Stop_Loss"]  = "-"
            item["Risk_Level"] = "MEDIUM"
        
        # ── SwingScore ──
        item["SwingScore"]       = round(row.get("swing_score", 0), 1) if pd.notna(row.get("swing_score")) else "-"
        item["WeeklyTrend"]      = int(row.get("weekly_trend_score", 0)) if pd.notna(row.get("weekly_trend_score")) else "-"
        item["Regime"]           = regime
        out_list.append(item)
    
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(out_list, f, ensure_ascii=False)
    print(f"✅ {title} 저장 완료 (Top {len(df_pd)}종목)")

def run_strategies():
    df_m, df_s, df_f = load_data()
    if df_m is None: return
    
    # 시장 국면 로드
    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    
    print("=" * 60)
    print(" 🏆 5대 투자 챔피언 마스터 알고리즘 스크리닝 (Hybrid)")
    print(f" 🌡️ 현재 시장 국면: {regime}")
    print("=" * 60)
    
    df_m = df_m.sort(["Ticker", "Date"])
    
    # 핵심 타임시리즈 벡터 일괄 사전 계산
    df_ind = df_m.with_columns([
        (pl.col("Close") * pl.col("Volume")).alias("Value"),
        
        pl.col("Close").rolling_mean(window_size=20).over("Ticker").alias("MA_20"),
        pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("MA_50"),
        pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
        
        pl.col("Volume").rolling_mean(window_size=5).over("Ticker").alias("Vol_MA_5"),
        pl.col("Volume").rolling_mean(window_size=10).over("Ticker").alias("Vol_MA_10"),
        pl.col("Volume").rolling_mean(window_size=20).over("Ticker").alias("Vol_MA_20"),
        pl.col("Volume").rolling_mean(window_size=50).over("Ticker").alias("Vol_MA_50"),
        
        (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20"),
        
        pl.col("High").rolling_max(window_size=250).over("Ticker").alias("High_52W"),
        pl.col("High").rolling_max(window_size=50).over("Ticker").shift(1).over("Ticker").alias("Prev_High_50"),
        pl.col("Low").rolling_min(window_size=50).over("Ticker").shift(1).over("Ticker").alias("Prev_Low_50"),
        
        pl.col("High").shift(1).over("Ticker").alias("Prev_High"),
        pl.col("Low").shift(1).over("Ticker").alias("Prev_Low"),
        
        # ATR-14 (동적 손절용 — swing_score 통합)
        (pl.col("High") - pl.col("Low")).rolling_mean(window_size=14).over("Ticker").alias("ATR_14"),
        # ATR-20 (기존 호환용)
        (pl.col("High") - pl.col("Low")).rolling_mean(window_size=20).over("Ticker").alias("ATR_20"),
        
        (pl.col("Close") / pl.col("Close").shift(250).over("Ticker") - 1).alias("Return_1Y"),
        (pl.col("Close") / pl.col("Close").shift(120).over("Ticker") - 1).alias("Return_6M"),
        (pl.col("Close") / pl.col("Close").shift(20).over("Ticker") - 1).alias("ROC_20"),
        
        # 주봉 이평선 (WMA_10 = 50일, WMA_30 = 150일)
        pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("WMA_10"),
        pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("WMA_30"),
        pl.col("Volume").rolling_mean(window_size=20).over("Ticker").alias("WVol_MA4"),
    ]).with_columns([
        pl.col("MA_200").shift(20).over("Ticker").alias("Prev_MA_200_20")
    ])

    latest_date = df_ind.select(pl.col("Date").max()).item()
    print(f"📅 기준일: {latest_date}\n")
    
    df_latest = df_ind.filter(pl.col("Date") == latest_date)
    df_merged = df_latest.join(df_s, left_on="Ticker", right_on="Code", how="left")
    
    # 재무 데이터 결합
    if df_f is not None:
        df_merged = df_merged.join(df_f, on="Ticker", how="left")
    else:
        print("⚠️ 재무 데이터가 없습니다. 필터링이 일부 생략됩니다.")
        df_merged = df_merged.with_columns([
            pl.lit(1.0).alias("Operating_Income"),
            pl.lit(100.0).alias("Debt_Ratio"),
            pl.lit(20.0).alias("ROE"),
            pl.lit(10.0).alias("PER"),
            pl.lit(1.0).alias("PBR")
        ])

    # ZOMBIE STOCK FILTER (공통)
    df_merged = df_merged.filter(
        (pl.col("Sector").is_not_null()) &
        (pl.col("Ticker").str.ends_with("0")) &
        (~pl.col("Name").str.contains("스팩")) &
        (pl.col("Operating_Income") > 0) &
        (pl.col("Debt_Ratio") < 300)
    )

    # 전 종목 상대강도(RS) Rank 산출 — S4, S6에서 활용
    num_stocks = df_merged.height
    if num_stocks > 0:
        df_merged = df_merged.with_columns(
            (pl.col("Return_6M").rank(descending=True) / num_stocks * 100).alias("RS_Rank_Pct")
        )
    else:
        df_merged = df_merged.with_columns(pl.lit(50.0).alias("RS_Rank_Pct"))
    
    # =============================================================
    # S1. 래리 윌리엄스 돌파 (Volatility Breakout)
    # 개선: ATR-14 기반 K-Factor 동적 계산 (변동성이 낮으면 작은 K 사용)
    # =============================================================
    if regime == "BULL":
        base_k = 0.5
        value_threshold = 5_000_000_000
    elif regime == "SIDEWAYS":
        base_k = 0.6
        value_threshold = 3_000_000_000
    else:  # BEAR
        base_k = 0.7
        value_threshold = 5_000_000_000

    # ATR 비율로 K-Factor 동적 조정: ATR/Close가 낮으면 K 낮춤
    # 단순화: 이미 base_k에 국면 반영, ATR은 손절/목표가에 활용
    k_factor = base_k

    df_s1 = df_merged.with_columns(
        (pl.col("Open") + (pl.col("Prev_High") - pl.col("Prev_Low")) * k_factor).alias("Target_Price")
    ).filter(
        (pl.col("Close") > pl.col("Target_Price")) & (pl.col("Value") > value_threshold)
    ).with_columns([
        (pl.col("Close") / pl.col("Target_Price") - 1).alias("Breakout_Margin"),
        (pl.col("Close") / pl.col("Target_Price") * 100 - 100).alias("Score")
    ]).sort("Score", descending=True).head(30)
    
    format_output(df_s1, f"S1. 래리 윌리엄스 돌파 (K={k_factor})", [
        ("Close", lambda x: f"{x:,.0f}원"), 
        ("Target_Price", lambda x: f"돌파선 {x:,.0f}원"), 
        ("Breakout_Margin", lambda x: f"강도: {x*100:.1f}%")
    ], "champ_larry.json", regime)

    # =============================================================
    # S2. 마크 미너비니 VCP (개선: 주봉 피벗 포인트 돌파 조건 추가)
    # Vol_MA_10 수축 기준 + 돌파 1.3x + 주봉 MA 가중 우대
    # =============================================================
    if regime == "BEAR":
        df_s2 = df_merged.filter(
            (pl.col("Close") >= pl.col("High_52W") * 0.80) &     # 20% 이내
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) &        # 수축 확인
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.3) &     # 거래량 돌파
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 3)
        )
    else:
        df_s2 = df_merged.filter(
            (pl.col("MA_200") > pl.col("Prev_MA_200_20")) &      # MA_200 상방
            (pl.col("Close") >= pl.col("High_52W") * 0.85) &
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) &
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.3) &
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 5)
        ).with_columns(
            # 주봉 피벗 우대: WMA_10 > WMA_30 인 종목에 가중 정렬
            pl.when(
                pl.col("WMA_10").is_not_null() & (pl.col("WMA_10") > pl.col("WMA_30"))
            ).then(pl.lit(1)).otherwise(pl.lit(0)).alias("_weekly_bull")
        )

    df_s2 = df_s2.with_columns(
        (100 - pl.col("RS_Rank_Pct")).alias("Score")
    ).sort(["_weekly_bull", "Score"] if "_weekly_bull" in df_s2.columns else ["Score"],
                       descending=True).head(30)

    format_output(df_s2, "S2. 미너비니 VCP (주봉 피벗 우대)", [
        ("Close", lambda x: f"현재가 {x:,.0f}원"), 
        ("High_52W", lambda x: f"52주-고 {x:,.0f}원"), 
        ("Volume", lambda x: f"{x:,.0f}주 폭발")
    ], "champ_minervini.json", regime)

    # =============================================================
    # S3. 댄 잔거 거래대금 폭발
    # 개선: Volume 배수 3x → 2x, 박스폭 1.30 → 1.35 완화
    # =============================================================
    vol_multiplier = 2.0 if regime != "BULL" else 2.5
    box_range = 1.35
    
    df_s3 = df_merged.filter(
        (pl.col("Prev_High_50") / pl.col("Prev_Low_50") < box_range) &
        (pl.col("Close") >= pl.col("Prev_High_50")) &
        (pl.col("Volume") >= pl.col("Vol_MA_50") * vol_multiplier) &
        (pl.col("Value") > 3_000_000_000)  # 50억 → 30억 완화
    ).with_columns([
        (pl.col("Volume") / pl.col("Vol_MA_50") * 30).alias("Score")
    ]).sort("Score", descending=True).head(30)

    format_output(df_s3, f"S3. 댄 잔거 볼륨돌파 (Vol×{vol_multiplier})", [
        ("Close", lambda x: f"{x:,.0f}원"), 
        ("Prev_High_50", lambda x: f"박스상단 {x:,.0f}원"), 
        ("Volume", lambda x: f"거래량 {x:,.0f}주")
    ], "champ_zanger.json", regime)

    # =============================================================
    # S4. 윌리엄 오닐 CAN SLIM (개선: 절대수익률 → 상대강도 기반)
    # =============================================================
    if regime == "BULL":
        rs_threshold = 20  # 상위 20%
        roe_threshold = 15
    elif regime == "SIDEWAYS":
        rs_threshold = 25  # 상위 25%로 완화
        roe_threshold = 10
    else:  # BEAR
        rs_threshold = 30  # 상위 30%로 완화
        roe_threshold = 8

    df_s4 = df_merged.filter(
        (pl.col("RS_Rank_Pct") <= rs_threshold) &    # 상대강도 기반 (하락장에도 작동)
        (pl.col("Close") > pl.col("MA_50")) & 
        (pl.col("MA_50") > pl.col("MA_200")) &
        (pl.col("Value") > 3_000_000_000) &
        (pl.col("ROE") > roe_threshold)
    ).with_columns(
        (100 - pl.col("RS_Rank_Pct")).alias("Score")
    ).sort("Score", descending=True).head(30)  # RS 높은 순

    format_output(df_s4, f"S4. 윌리엄 오닐 RS(상위 {rs_threshold}%)", [
        ("Close", lambda x: f"{x:,.0f}원"), 
        ("ROE", lambda x: f"ROE {x:.1f}%"), 
        ("RS_Rank_Pct", lambda x: f"RS 상위 {x:.1f}%")
    ], "champ_oneil.json", regime)

    # =============================================================
    # S5. 강환국 코스닥 밸류 퀀트 (개선: 하락장시 모멘텀 조건 제거)
    # =============================================================
    if num_stocks > 100:
        threshold = df_merged.filter(pl.col("Value_MA_20") > 100000000).select(
            pl.col("Value_MA_20").quantile(0.3)
        ).item()
    else:
        threshold = 9999999999999

    base_filter = (
        (pl.col("Value_MA_20") > 100000000) & (pl.col("Value_MA_20") <= threshold) &
        (pl.col("Close") > pl.col("MA_200")) &
        (pl.col("PER") > 0.1) & (pl.col("PER") < 15) &
        (pl.col("PBR") > 0.1) & (pl.col("PBR") < 1.2)
    )

    if regime == "BEAR":
        # 하락장: Return_6M 조건 제거 — 순수 밸류에이션 기반
        print("  → [S5 BEAR] 모멘텀 조건 제거, 순수 밸류에이션 스크리닝")
        df_s5 = df_merged.filter(
            base_filter &
            (pl.col("Close") > pl.col("MA_200") * 0.85)  # MA_200 근접 허용
        )
        # PER+PBR 복합 밸류 스코어로 정렬 (낮을수록 좋음)
        df_s5 = df_s5.with_columns(
            (pl.col("PER") * 0.5 + pl.col("PBR") * 50).alias("Value_Score")
        ).sort("Value_Score").head(30)
    else:
        df_s5 = df_merged.filter(
            base_filter &
            (pl.col("Return_6M") > 0)
        ).with_columns(
            pl.col("Return_6M").alias("Score")
        ).sort("Score", descending=True).head(30)

    format_output(df_s5, "S5. 한국형 소형 가치투자", [
        ("Close", lambda x: f"{x:,.0f}원"), 
        ("PER", lambda x: f"PER {x:.1f}x"), 
        ("PBR", lambda x: f"PBR {x:.2f}x")
    ], "champ_kquant.json", regime)

    # SwingScore 추가 (챔피언 전략 공통)
    df_merged_for_score = df_merged
    if "RS_Rank_Pct" not in df_merged.columns:
        if "Return_6M" in df_merged.columns and num_stocks > 0:
            df_merged_for_score = df_merged.with_columns(
                (pl.col("Return_6M").rank(descending=True) / num_stocks * 100).alias("RS_Rank_Pct")
            )

    # Vol_Spike_Pct 추가 (SwingScore용)
    if "Vol_Spike_Pct" not in df_merged.columns:
        df_merged = df_merged.with_columns(
            (pl.col("Volume") / pl.col("Vol_MA_20") * 100).alias("Vol_Spike_Pct")
        )
    if "WVol_MA4" not in df_merged.columns:
        df_merged = df_merged.with_columns(
            pl.col("WVol_MA4") if "WVol_MA4" in df_merged.columns else
            pl.col("Vol_MA_20").alias("WVol_MA4")
        )

    print("\n🚀 [Hybrid 5대 마스터 알고리즘 스크리닝 및 JSON 파일 업데이트 완료]")

if __name__ == "__main__":
    run_strategies()
