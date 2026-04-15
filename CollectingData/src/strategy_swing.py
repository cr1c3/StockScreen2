"""
strategy_swing.py — 주간 스윙 투자 고승률 전략 (v2 업그레이드)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
개선 사항:
  1. 주봉(5거래일) 기반 이중 확인 (WMA_10 > WMA_30 정배열)
  2. ATR-14 기반 동적 손절가/목표가 (RRR 2:1)
  3. 복합 SwingScore (RS, 주봉 추세, 거래량, 재무 가중합)
  4. 국면별 최대 동시 보유 종목 포트폴리오 한도
"""
import os
import polars as pl
import pandas as pd
from config import DATA_DIR, SAVE_FORMAT
from market_regime import load_regime
from swing_score import (
    add_atr,
    add_weekly_trend_score,
    add_swing_score,
    calc_atr_stops,
    MAX_POSITIONS,
)


def load_data():
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    fund_path   = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")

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
        print(f"❌ 데이터 로드 실패: {e}")
        return None, None, None

    return df_market, df_sector, df_f


def run_strategy():
    print("=" * 60)
    print(" ⚡ 주간 스윙 전략 v2 — 주봉 이중확인 + ATR 동적 손절 + SwingScore")
    print("=" * 60)

    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    max_pos = MAX_POSITIONS.get(regime, 3)
    print(f"🌡️ 현재 시장 국면: {regime}  |  최대 포지션: {max_pos}종목")

    df_market, df_sector, df_f = load_data()
    if df_market is None:
        return

    df_market = df_market.sort(["Ticker", "Date"])

    # ──────────────────────────────────────────────────────
    # Step 1. ATR + 주봉 추세 + 일봉 이동평균 일괄 계산
    # ──────────────────────────────────────────────────────
    print("📊 이동평균, ATR, 주봉 추세 벡터 연산 중...")

    # ATR-14 추가 (전체 시계열 대상)
    df_market = add_atr(df_market, period=14)
    # 주봉 추세 점수 (WMA_10, WMA_30, WVol_MA4, weekly_trend_score)
    df_market = add_weekly_trend_score(df_market)

    # 일봉 지표 추가
    df_indicators = df_market.with_columns([
        (pl.col("Close") * pl.col("Volume")).alias("Value"),
        pl.col("Close").rolling_mean(window_size=20).over("Ticker").alias("MA_20"),
        pl.col("Close").rolling_mean(window_size=60).over("Ticker").alias("MA_60"),
        pl.col("Volume").rolling_mean(window_size=20).over("Ticker").alias("Vol_MA_20"),
        (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=5).over("Ticker").alias("Value_MA_5"),
        pl.col("Close").rolling_std(window_size=20).over("Ticker").alias("Std_20"),
        (pl.col("Close") / pl.col("Close").shift(60).over("Ticker") - 1).alias("Return_3M"),
    ])

    latest_date = df_indicators.select(pl.col("Date").max()).item()
    print(f"📅 기준 영업일: {latest_date}")

    df_latest = df_indicators.filter(pl.col("Date") == latest_date)
    df_latest = df_latest.drop_nulls(subset=["MA_20", "MA_60", f"ATR_14"])

    # 볼린저밴드 하단
    df_latest = df_latest.with_columns([
        (pl.col("MA_20") - pl.col("Std_20") * 2).alias("BB_Lower"),
        (pl.col("Volume") / pl.col("Vol_MA_20") * 100).alias("Vol_Spike_Pct"),
    ])

    # ──────────────────────────────────────────────────────
    # Step 2. 섹터 및 재무 데이터 병합
    # ──────────────────────────────────────────────────────
    df_merged = df_latest.join(df_sector, left_on="Ticker", right_on="Code", how="left")

    if df_f is not None:
        df_merged = df_merged.join(df_f, on="Ticker", how="left")
    else:
        df_merged = df_merged.with_columns([
            pl.lit(1.0).alias("Operating_Income"),
            pl.lit(100.0).alias("Debt_Ratio"),
            pl.lit(10.0).alias("ROE"),
        ])

    # ZOMBIE FILTER
    df_merged = df_merged.filter(
        (pl.col("Sector").is_not_null()) &
        (pl.col("Ticker").str.ends_with("0")) &
        (~pl.col("Name").str.contains("스팩")) &
        (pl.col("Operating_Income") > 0) &
        (pl.col("Debt_Ratio") < 300)
    )

    # RS 백분위 계산 (3개월 수익률 기반)
    num_stocks = df_merged.height
    if num_stocks > 0 and "Return_3M" in df_merged.columns:
        df_merged = df_merged.with_columns(
            (pl.col("Return_3M").rank(descending=True) / num_stocks * 100).alias("RS_Rank_Pct")
        )
    else:
        df_merged = df_merged.with_columns(pl.lit(50.0).alias("RS_Rank_Pct"))

    # ──────────────────────────────────────────────────────
    # Step 3. 국면별 1차 진입 필터 (주봉 이중확인 포함)
    # ──────────────────────────────────────────────────────
    # 공통: 주봉 MA 정배열 가산점 조건 (필수 X → 우대 O)
    # WMA_10 > WMA_30 이면 weekly_trend_score >= 40 점 이상
    weekly_bull_cond = pl.col("weekly_trend_score") >= 40  # 주봉 정배열 + 주봉 거래량 확인 중 1개 이상

    if regime == "BULL":
        print("  → [BULL] 주봉 정배열 + 일봉 거래량 폭발 + 양봉 추세 추종 모드")
        df_screened = df_merged.filter(
            (pl.col("Volume") >= pl.col("Vol_MA_20") * 2.0) &
            (pl.col("MA_20") > pl.col("MA_60")) &
            (pl.col("Close") > pl.col("MA_20")) &
            (pl.col("Value_MA_5") >= 3_000_000_000) &
            weekly_bull_cond  # 주봉 조건 (가산점이나 BULL은 필수화)
        )
    elif regime == "SIDEWAYS":
        print("  → [SIDEWAYS] 주봉 근접 + 일봉 반등 포착 모드 (조건 완화)")
        df_screened = df_merged.filter(
            (pl.col("Volume") >= pl.col("Vol_MA_20") * 1.5) &
            (pl.col("Close") >= pl.col("MA_20") * 0.97) &
            (pl.col("Value_MA_5") >= 1_500_000_000) &
            (pl.col("Change") > 0)
            # 박스권에서는 주봉 조건 필수 X (가산점으로 SwingScore에 반영)
        )
    else:  # BEAR
        print("  → [BEAR] ⚠️ 볼린저밴드 하단 반등 + 거래량 폭발 (보수적)")
        df_screened = df_merged.filter(
            (pl.col("Volume") >= pl.col("Vol_MA_20") * 2.5) &
            (pl.col("Close") > pl.col("BB_Lower")) &
            (pl.col("Low") <= pl.col("BB_Lower") * 1.02) &
            (pl.col("Change") > 0) &
            (pl.col("Value_MA_5") >= 2_000_000_000)
        )

    # ──────────────────────────────────────────────────────
    # Step 4. SwingScore 계산 + 정렬
    # ──────────────────────────────────────────────────────
    df_screened = add_swing_score(df_screened, regime=regime)
    df_final = df_screened.sort("swing_score", descending=True).head(30)

    # ──────────────────────────────────────────────────────
    # Step 5. ATR 기반 손절가/목표가 추가 (행별 계산 → Python)
    # ──────────────────────────────────────────────────────
    df_pd = df_final.to_pandas()

    atr_stops, atr_targets, rrrs, stop_pcts, target_pcts = [], [], [], [], []
    for _, row in df_pd.iterrows():
        s = calc_atr_stops(row["Close"], row.get("ATR_14", 0))
        atr_stops.append(s["atr_stop"])
        atr_targets.append(s["atr_target"])
        rrrs.append(s["rrr"])
        stop_pcts.append(s["stop_pct"])
        target_pcts.append(s["target_pct"])

    df_pd["atr_stop"]       = atr_stops
    df_pd["atr_target"]     = atr_targets
    df_pd["rrr"]            = rrrs
    df_pd["stop_pct"]       = stop_pcts
    df_pd["target_pct"]     = target_pcts

    # ──────────────────────────────────────────────────────
    # Step 6. 저장
    # ──────────────────────────────────────────────────────
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)

    # 출력 컬럼 정의
    output_cols = [
        "Name", "Ticker", "Sector", "Close", "Volume",
        "Vol_Spike_Pct", "Change", "Value",
        "swing_score", "weekly_trend_score",
        "atr_stop", "atr_target", "rrr", "stop_pct", "target_pct",
        "RS_Rank_Pct",
    ]
    available_cols = [c for c in output_cols if c in df_pd.columns]
    df_out = df_pd[available_cols].copy()
    df_out.index = range(1, len(df_out) + 1)
    df_out.index.name = "Rank"

    # 포맷팅 (JSON은 raw, Excel은 포맷)
    df_excel = df_out.copy()
    df_excel["Close"]            = df_excel["Close"].apply(lambda x: f"{x:,.0f} 원")
    df_excel["Volume"]           = df_excel["Volume"].apply(lambda x: f"{x:,.0f} 주")
    df_excel["Value"]            = df_excel["Value"].apply(lambda x: f"{x/100000000:,.0f} 억")
    df_excel["Vol_Spike_Pct"]    = df_excel["Vol_Spike_Pct"].apply(lambda x: f"{x:,.1f}%")
    df_excel["Change"]           = df_excel["Change"].apply(lambda x: f"{x:.2f}%")
    df_excel["swing_score"]      = df_excel["swing_score"].apply(lambda x: f"{x:.1f}점")
    df_excel["weekly_trend_score"] = df_excel["weekly_trend_score"].apply(lambda x: f"{x:.0f}점")
    df_excel["atr_stop"]         = df_excel["atr_stop"].apply(lambda x: f"{x:,} 원")
    df_excel["atr_target"]       = df_excel["atr_target"].apply(lambda x: f"{x:,} 원")
    df_excel["rrr"]              = df_excel["rrr"].apply(lambda x: f"{x:.2f}:1")
    df_excel["RS_Rank_Pct"]      = df_excel["RS_Rank_Pct"].apply(lambda x: f"상위 {x:.1f}%")

    excel_path = os.path.join(save_dir, "swing_top30.xlsx")
    json_path  = os.path.join(save_dir, "swing_top30.json")

    df_excel.to_excel(excel_path)
    df_out.reset_index().to_json(json_path, orient="records", force_ascii=False)

    print(f"\n🚀 [주간 스윙 v2] 스크리닝 완료 (총 {len(df_out)}종목)")
    print(f"   ✅ [국면: {regime}] 권장 최대 보유 종목 수: {max_pos}개")
    if regime == "BEAR":
        print("   ⚠️ 하락장 — 포지션 크기 50% 축소 및 손절 엄수를 권장합니다.")

    if not df_out.empty:
        print("\n   📋 SwingScore 상위 5종목 미리보기:")
        for i, row in df_out.head(5).iterrows():
            print(f"   [{i}] {row['Name']} | SwingScore: {row.get('swing_score', '-'):.1f} "
                  f"| 주봉점수: {row.get('weekly_trend_score', '-'):.0f} "
                  f"| 손절: {row['atr_stop']:,}원 ({row['stop_pct']:+.1f}%) "
                  f"| 목표: {row['atr_target']:,}원 ({row['target_pct']:+.1f}%) "
                  f"| RRR {row['rrr']:.2f}:1")

    print(f"\n✅ 저장 완료:\n  ▶ {excel_path}\n  ▶ {json_path}")


if __name__ == "__main__":
    run_strategy()
