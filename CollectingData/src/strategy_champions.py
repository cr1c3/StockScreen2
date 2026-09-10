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
        pl.col("Close").rolling_mean(window_size=120).over("Ticker").alias("MA_120"),
        pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA_150"),
        pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
        
        pl.col("Volume").rolling_mean(window_size=5).over("Ticker").alias("Vol_MA_5"),
        pl.col("Volume").rolling_mean(window_size=10).over("Ticker").alias("Vol_MA_10"),
        pl.col("Volume").rolling_mean(window_size=20).over("Ticker").alias("Vol_MA_20"),
        pl.col("Volume").rolling_mean(window_size=50).over("Ticker").alias("Vol_MA_50"),
        
        (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20"),
        
        pl.col("High").rolling_max(window_size=250).over("Ticker").alias("High_52W"),
        pl.col("Low").rolling_min(window_size=250).over("Ticker").alias("Low_52W"),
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
        pl.col("Close").rolling_std(window_size=5).over("Ticker").alias("STD_5"),
        pl.col("Close").rolling_std(window_size=20).over("Ticker").alias("STD_20"),
    ]).with_columns([
        pl.col("MA_200").shift(20).over("Ticker").alias("Prev_MA_200_20"),
        (pl.col("STD_5") / pl.when(pl.col("STD_20") > 0).then(pl.col("STD_20")).otherwise(1.0)).fill_null(1.0).alias("Tightness")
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
    # S2. 마크 미너비니 VCP (개선: 주봉 피벗 포인트 돌파 조건 추가)
    # Vol_MA_10 수축 기준 + 돌파 1.3x + 주봉 MA 가중 우대
    # =============================================================
    if regime == "BEAR":
        # 하락장 완화 조건: 200일선 90% 근접 허용, 52주 저가 대비 20% 상승, 고가 30% 이내
        df_s2 = df_merged.filter(
            (pl.col("Close") > pl.col("MA_200") * 0.90) &
            (pl.col("Close") >= pl.col("Low_52W") * 1.20) &
            (pl.col("Close") >= pl.col("High_52W") * 0.70) &
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) &
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.2) &
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 3)
        )
    else:
        # 상승장/횡보장 엄격 조건: 8단계 Trend Template
        df_s2 = df_merged.filter(
            (pl.col("Close") > pl.col("MA_150")) &
            (pl.col("Close") > pl.col("MA_200")) &
            (pl.col("MA_150") > pl.col("MA_200")) &
            (pl.col("MA_200") > pl.col("Prev_MA_200_20")) &
            (pl.col("MA_50") > pl.col("MA_150")) &
            (pl.col("MA_50") > pl.col("MA_200")) &
            (pl.col("Close") > pl.col("MA_50")) &
            (pl.col("Close") >= pl.col("Low_52W") * 1.30) &
            (pl.col("Close") >= pl.col("High_52W") * 0.75) &
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) & # 수축
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.3) & # 돌파
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 5)
        ).with_columns(
            # 주봉 피벗 우대: WMA_10 > WMA_30 인 종목에 가중 정렬
            pl.when(
                pl.col("WMA_10").is_not_null() & (pl.col("WMA_10") > pl.col("WMA_30"))
            ).then(pl.lit(1)).otherwise(pl.lit(0)).alias("_weekly_bull")
        )

    if df_s2.height > 0:
        df_s2 = df_s2.with_columns(
            ((100 - pl.col("RS_Rank_Pct")) + (1.0 - pl.col("Tightness").fill_null(1.0)) * 20).alias("Score")
        )
    else:
        df_s2 = df_s2.with_columns(pl.lit(0.0).alias("Score"))

    df_s2 = df_s2.sort(["_weekly_bull", "Score"] if "_weekly_bull" in df_s2.columns else ["Score"],
                       descending=True).head(30)

    # ── CAN SLIM 실적 컨센서스 및 수급 점수 결합 ──
    try:
        from strategy_stage_transition import fetch_detailed_investor_and_consensus
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        candidates_list = df_s2.to_dicts()
        print(f"📊 [Minervini VCP] 후보 종목 {len(candidates_list)}개 대상 실적 및 수급 분석 진행 중...")
        
        detailed_results = {}
        def crawl_job(ticker):
            return ticker, fetch_detailed_investor_and_consensus(ticker)
            
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {executor.submit(crawl_job, c["Ticker"]): c["Ticker"] for c in candidates_list}
            for fut in as_completed(futures):
                t, res = fut.result()
                detailed_results[t] = res
                
        # 점수 재계산 및 병합
        for cand in candidates_list:
            ticker = cand["Ticker"]
            base_score = float(cand["Score"])
            
            if ticker in detailed_results:
                details = detailed_results[ticker]
                # 실적 컨센서스 성장 (+20)
                if details.get("earnings_growth"):
                    base_score += 20.0
                # 3M 기관 순매수 (+15)
                if details.get("inst_net_3m", 0) > 0:
                    base_score += 15.0
                # 3M 외인 순매수 (+15)
                if details.get("frgn_net_3m", 0) > 0:
                    base_score += 15.0
                # 6M 외인 보유율 추세 (+10)
                if details.get("frgn_ratio_slope", 0.0) > 0:
                    base_score += 10.0
                    
            cand["Score"] = base_score
            
        # 재정렬 (최종 복합 스코어 기준)
        candidates_list.sort(key=lambda x: (x["Score"], float(x.get("MarketCap", 0) or 0)), reverse=True)
        candidates_list = candidates_list[:10]
        # Convert back to Polars
        df_s2 = pl.DataFrame(candidates_list)
    except Exception as e:
        print(f"⚠️ Minervini VCP 실적/수급 결합 중 오류 발생 (기본 기술적 스코어 유지): {e}")

    df_s2 = df_s2.head(10)

    format_output(df_s2, "S2. 미너비니 VCP (실적 및 수급 강화)", [
        ("Close", lambda x: f"현재가 {x:,.0f}원"), 
        ("High_52W", lambda x: f"52주-고 {x:,.0f}원"), 
        ("Volume", lambda x: f"{x:,.0f}주 폭발")
    ], "champ_minervini.json", regime)

    print("\n🚀 [Hybrid 미너비니 VCP 실적/수급 강화 스크리닝 및 JSON 파일 업데이트 완료]")

if __name__ == "__main__":
    run_strategies()
