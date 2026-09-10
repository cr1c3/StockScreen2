"""
백테스트 엔진 v3.1 — 고속 벡터화 & 실전 진입가 보정 완료
- 진입: 과거 시점 스크리닝 상위 5종목 (T+1일 시가 진입)
- 익절 기준: +30% (또는 ATR 3배)
- 손절 기준: -7% (또는 ATR 1.5배)
- 최대 보유: 15 거래일(약 3주)
- 데이터 전처리 병목 해소 (Polars Native 연산)
"""
import os
import sys
import json
import polars as pl
import pandas as pd
from datetime import datetime, timedelta, date
from typing import Optional

from config import DATA_DIR, SAVE_FORMAT
from swing_score import calc_atr_stops

BACKTEST_DIR = os.path.join(DATA_DIR, "backtest_results")

# ─── 보조 함수 ───────────────────────────────────────────────────
def load_ticker_name_map() -> dict:
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if not os.path.exists(sector_path):
        return {}
    try:
        df_sector = pl.read_parquet(sector_path) if SAVE_FORMAT == "parquet" else pl.read_csv(sector_path)
        return {row["Code"]: row["Name"] for row in df_sector.select(["Code", "Name"]).to_dicts() if row.get("Code")}
    except Exception:
        return {}

# ─── 전략 파라미터 ────────────────────────────────────────────────
TOP_N           = 5

SHORT_STRATEGIES = ["larry", "minervini", "oneil", "ryan_jdl", "zanger", "kquant"]
SHORT_MAX_HOLD = 15
SHORT_TP = 0.30
SHORT_SL = 0.07

LONG_STRATEGIES = ["meta_long", "meta_short"]
LONG_MAX_HOLD = 60
LONG_TP = 0.50
LONG_SL = 0.10

# 공통 파라미터
TARGET_PROFIT   = 0.30
STOP_LOSS       = 0.07
MAX_HOLD_DAYS   = 15


# ─── 고속 데이터 전처리 (단 1회 실행) ──────────────────────────────
def _prepare_market_data(df_market: pl.DataFrame) -> pl.DataFrame:
    """
    백테스트 시작 전 전체 시장 데이터에 대해 지표를 일괄 벡터(Vector) 연산합니다.
    Python For-Loop 병목을 완전히 제거합니다.
    """
    df = df_market.sort(["Ticker", "Date"])
    
    df = df.with_columns([
        (pl.col("Close") * pl.col("Volume")).alias("Value"),
        pl.col("Close").rolling_mean(10).over("Ticker").alias("MA10"),
        pl.col("Close").rolling_mean(20).over("Ticker").alias("MA20"),
        pl.col("Close").rolling_mean(50).over("Ticker").alias("MA50"),
        pl.col("Close").rolling_mean(60).over("Ticker").alias("MA60"),
        pl.col("Close").rolling_mean(120).over("Ticker").alias("MA120"),
        pl.col("Close").rolling_mean(150).over("Ticker").alias("MA150"),
        pl.col("Close").rolling_mean(200).over("Ticker").alias("MA200"),
        pl.col("Volume").rolling_mean(10).over("Ticker").alias("Vol_MA_10"),
        pl.col("Volume").rolling_mean(20).over("Ticker").alias("Vol_MA_20"),
        pl.col("Volume").rolling_mean(50).over("Ticker").alias("Vol_MA_50"),
        pl.col("Close").rolling_mean(50).over("Ticker").alias("WMA_10"),
        pl.col("Close").rolling_mean(150).over("Ticker").alias("WMA_30"),
        pl.col("High").rolling_max(250).over("Ticker").alias("High_52W"),
        pl.col("Low").rolling_min(250).over("Ticker").alias("Low_52W"),
        pl.col("High").shift(1).over("Ticker").alias("Prev_High"),
        pl.col("Low").shift(1).over("Ticker").alias("Prev_Low"),
        pl.col("High").rolling_max(15).over("Ticker").shift(1).over("Ticker").alias("Max_High_15"),
        pl.col("High").rolling_max(20).over("Ticker").shift(1).over("Ticker").alias("Max_High_20"),
        pl.col("Low").rolling_min(20).over("Ticker").shift(1).over("Ticker").alias("Min_Low_20"),
        (pl.col("Close") / pl.col("Close").shift(20).over("Ticker") - 1).alias("ROC_20"),
        (pl.col("Close") / pl.col("Close").shift(60).over("Ticker") - 1).alias("ROC_60"),
        (pl.col("Close") / pl.col("Close").shift(120).over("Ticker") - 1).alias("ROC_120"),
        ((pl.col("Close") - pl.col("Close").shift(1)) / pl.col("Close").shift(1) * 100).alias("Change"),
        pl.col("Close").rolling_std(window_size=5).over("Ticker").alias("STD_5"),
        pl.col("Close").rolling_std(window_size=20).over("Ticker").alias("STD_20"),
    ]).with_columns([
        pl.col("MA200").shift(20).over("Ticker").alias("Prev_MA_200_20"),
        (pl.col("STD_5") / pl.when(pl.col("STD_20") > 0).then(pl.col("STD_20")).otherwise(1.0)).fill_null(1.0).alias("Tightness"),
        ((pl.col("Max_High_20") / pl.col("Min_Low_20").fill_null(1.0)) - 1).alias("Base_Spread_20"),
        pl.col("Volume").rolling_mean(5).shift(1).over("Ticker").alias("Vol_MA_5_Shift1"),
        pl.col("Vol_MA_50").shift(1).over("Ticker").alias("Vol_MA_50_Shift1")
    ]).with_columns([
        (pl.col("Vol_MA_5_Shift1") / pl.when(pl.col("Vol_MA_50_Shift1") > 0).then(pl.col("Vol_MA_50_Shift1")).otherwise(1.0))
        .fill_null(1.0)
        .alias("VDU_Ratio")
    ])

    # ATR 연산 (True Range -> Rolling Mean)
    df = df.with_columns([
        pl.max_horizontal(
            pl.col("High") - pl.col("Low"),
            (pl.col("High") - pl.col("Close").shift(1)).abs(),
            (pl.col("Low") - pl.col("Close").shift(1)).abs()
        ).alias("TR")
    ])
    df = df.with_columns([
        pl.col("TR").rolling_mean(14).over("Ticker").alias("ATR")
    ])
    
    # 펀더멘털 데이터 결합 (ROE, Operating_Income, Debt_Ratio 등)
    fund_path = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")
    if os.path.exists(fund_path):
        try:
            df_f = pl.read_parquet(fund_path) if SAVE_FORMAT == "parquet" else pl.read_csv(fund_path)
            sel_cols = [c for c in ["Ticker", "ROE", "Operating_Income", "Debt_Ratio"] if c in df_f.columns]
            df_f = df_f.select(sel_cols)
            df = df.join(df_f, on="Ticker", how="left")
        except Exception as e:
            print(f"⚠️ Fundamentals join failed in backtest: {e}")

    # 섹터 데이터 결합
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if os.path.exists(sector_path):
        try:
            df_sec = pl.read_parquet(sector_path) if SAVE_FORMAT == "parquet" else pl.read_csv(sector_path)
            df_sec = df_sec.select([
                pl.col("Code").alias("Ticker"),
                pl.col("Sector").fill_null("기타"),
                pl.col("Industry").fill_null("기타")
            ])
            df = df.join(df_sec, on="Ticker", how="left")
        except Exception as e:
            print(f"⚠️ Sector join failed in backtest: {e}")

    # null 값 채우기 (기본값 설정)
    if "ROE" in df.columns:
        df = df.with_columns(pl.col("ROE").fill_null(10.0))
    else:
        df = df.with_columns(pl.lit(10.0).alias("ROE"))

    if "Operating_Income" in df.columns:
        df = df.with_columns(pl.col("Operating_Income").fill_null(1.0))
    else:
        df = df.with_columns(pl.lit(1.0).alias("Operating_Income"))

    if "Debt_Ratio" in df.columns:
        df = df.with_columns(pl.col("Debt_Ratio").fill_null(100.0))
    else:
        df = df.with_columns(pl.lit(100.0).alias("Debt_Ratio"))

    if "Sector" in df.columns:
        df = df.with_columns(pl.col("Sector").fill_null("기타"))
    else:
        df = df.with_columns(pl.lit("기타").alias("Sector"))

    if "Industry" in df.columns:
        df = df.with_columns(pl.col("Industry").fill_null("기타"))
    else:
        df = df.with_columns(pl.lit("기타").alias("Industry"))
        
    # 일별 섹터 모멘텀 연산 (동일 날짜 동일 섹터 내 종목들의 중간값 ROC_20)
    df = df.with_columns(
        pl.col("ROC_20").median().over(["Sector", "Date"]).fill_null(-1.0).alias("Sector_ROC_20_Median")
    )
    
    # 각 날짜별로 모든 종목을 섹터 점수 기준으로 내림차순 랭킹(퍼센타일) 매김
    df = df.with_columns(
        (pl.col("Sector_ROC_20_Median").rank(descending=True).over("Date") / pl.len().over("Date")).alias("Sector_Rank_Pct")
    )
    
    return df


# ─── 전략 필터 ───────────────────────────────────────────────────

def _minervini_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    if regime == "BEAR":
        # 하락장 완화 조건: 200일선 90% 근접 허용, 52주 저가 대비 20% 상승, 고가 30% 이내
        base_filter = (
            (pl.col("Close") > pl.col("MA200") * 0.90) &
            (pl.col("Close") >= pl.col("Low_52W") * 1.20) &
            (pl.col("Close") >= pl.col("High_52W") * 0.70) &
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) &
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.2) &
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 3) &
            (pl.col("VDU_Ratio") < 0.85) &
            (pl.col("Sector_Rank_Pct") <= 0.50)
        )
    else:
        # 상승장/횡보장 엄격 조건: 8단계 Trend Template
        base_filter = (
            (pl.col("Close") > pl.col("MA150")) &
            (pl.col("Close") > pl.col("MA200")) &
            (pl.col("MA150") > pl.col("MA200")) &
            (pl.col("MA200") > pl.col("Prev_MA_200_20")) &
            (pl.col("MA50") > pl.col("MA150")) &
            (pl.col("MA50") > pl.col("MA200")) &
            (pl.col("Close") > pl.col("MA50")) &
            (pl.col("Close") >= pl.col("Low_52W") * 1.30) &
            (pl.col("Close") >= pl.col("High_52W") * 0.75) &
            (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) & # 수축
            (pl.col("Volume") > pl.col("Vol_MA_20") * 1.3) & # 돌파
            (pl.col("Change") > 0) &
            (pl.col("ROE") > 5) &
            (pl.col("VDU_Ratio") < 0.75) &
            (pl.col("Sector_Rank_Pct") <= 0.35)
        )

    df_filtered = df_slice.filter(base_filter)
    if df_filtered.height == 0:
        return df_filtered.with_columns(pl.lit(0.0).alias("Score"))

    # 주봉 피벗 우대
    df_filtered = df_filtered.with_columns(
        pl.when(pl.col("WMA_10").is_not_null() & (pl.col("WMA_10") > pl.col("WMA_30")))
        .then(pl.lit(1)).otherwise(pl.lit(0)).alias("_weekly_bull")
    )

    # Score = RS Rank + Volatility Tightness
    # (100 - RS_Rank_Pct) + (1.0 - Tightness) * 20
    df_filtered = df_filtered.with_columns(
        ((100 - pl.col("RS_Rank_Pct")) + (1.0 - pl.col("Tightness").fill_null(1.0)) * 20).alias("Score")
    )

    return df_filtered.sort(
        ["_weekly_bull", "Score"] if "_weekly_bull" in df_filtered.columns else ["Score"],
        descending=True
    )


def _oneil_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    if regime == "BULL":
        rs_threshold = 20.0
        roe_threshold = 15.0
    elif regime == "SIDEWAYS":
        rs_threshold = 25.0
        roe_threshold = 10.0
    else:  # BEAR
        rs_threshold = 30.0
        roe_threshold = 8.0

    df_filtered = df_slice.filter(
        (pl.col("RS_Rank_Pct") <= rs_threshold) &
        (pl.col("Close") > pl.col("MA50")) & 
        (pl.col("MA50") > pl.col("MA200")) &
        (pl.col("Value") > 3_000_000_000) &
        (pl.col("ROE") > roe_threshold)
    )

    if df_filtered.height == 0:
        return df_filtered.with_columns(pl.lit(0.0).alias("Score"))

    return df_filtered.with_columns(
        (100.0 - pl.col("RS_Rank_Pct")).alias("Score")
    ).sort("Score", descending=True)


def _ryan_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    if regime == "BULL":
        rs_threshold = 10.0
        vol_multiplier = 1.5
    elif regime == "SIDEWAYS":
        rs_threshold = 15.0
        vol_multiplier = 1.3
    else:  # BEAR
        rs_threshold = 20.0
        vol_multiplier = 1.2

    if regime == "BEAR":
        trend_filter = (
            (pl.col("Close") > pl.col("MA50")) &
            (pl.col("MA50") > pl.col("MA200"))
        )
    else:
        trend_filter = (
            (pl.col("Close") > pl.col("MA150")) &
            (pl.col("MA150") > pl.col("MA200")) &
            (pl.col("MA50") > pl.col("MA150")) &
            (pl.col("Close") > pl.col("MA50")) &
            (pl.col("MA200") > pl.col("Prev_MA_200_20"))
        )

    df_filtered = df_slice.filter(
        trend_filter &
        (pl.col("RS_Rank_Pct") <= rs_threshold) &
        (pl.col("Volume") >= pl.col("Vol_MA_50") * vol_multiplier) &
        (pl.col("Change") > 0) &
        (
            (pl.col("Close") >= pl.col("Max_High_15")) | 
            ((pl.col("Close") >= pl.col("Max_High_20")) & (pl.col("Base_Spread_20") < 0.15))
        )
    )

    if df_filtered.height == 0:
        return df_filtered.with_columns(pl.lit(0.0).alias("Score"))

    return df_filtered.with_columns(
        (pl.col("Volume") / pl.col("Vol_MA_50") * 100).alias("Score")
    ).sort("Score", descending=True)


def _larry_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    base_k = 0.5 if regime == "BULL" else (0.6 if regime == "SIDEWAYS" else 0.7)
    val_thresh = 5_000_000_000 if regime != "SIDEWAYS" else 3_000_000_000

    return df_slice.with_columns(
        (pl.col("Open") + (pl.col("Prev_High") - pl.col("Prev_Low")) * base_k).alias("Target_Price")
    ).filter(
        (pl.col("Close") > pl.col("Target_Price")) & (pl.col("Value") > val_thresh)
    ).with_columns([
        (pl.col("Close") / pl.col("Target_Price") - 1).alias("Breakout_Margin"),
        (pl.col("Close") / pl.col("Target_Price") * 100 - 100).alias("Score")
    ]).sort("Score", descending=True)


def _sector_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    return df_slice.filter((pl.col("Close") > pl.col("MA60")) & (pl.col("ROC_20") > -5)).sort("ROC_20", descending=True)


def _kang_quant_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """한국형 소형주 가치투자 기반 스크리닝"""
    base_filter = (pl.col("Close") > pl.col("MA200")) & (pl.col("Value") > 100_000_000)
    return df_slice.filter(base_filter).sort("ROC_20", descending=True)


def _meta_short_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    df_larry = _larry_filter(df_slice, regime).with_columns(pl.lit(1).alias("larry_hit"))
    df_min = _minervini_filter(df_slice, regime).with_columns(pl.lit(1).alias("min_hit"))
    df_sec = _sector_filter(df_slice, regime).with_columns(pl.lit(1).alias("sec_hit"))

    df_scored = df_slice.join(df_larry.select(["Ticker", "larry_hit"]), on="Ticker", how="left")
    df_scored = df_scored.join(df_min.select(["Ticker", "min_hit"]), on="Ticker", how="left")
    df_scored = df_scored.join(df_sec.select(["Ticker", "sec_hit"]), on="Ticker", how="left")

    df_scored = df_scored.fill_null(0).with_columns((pl.col("larry_hit") + pl.col("min_hit") + pl.col("sec_hit")).alias("meta_hits"))
    return df_scored.filter(pl.col("meta_hits") > 0).sort(["meta_hits", "ROC_20"], descending=[True, True])


def _meta_long_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    df_f = df_slice.filter((pl.col("Close") > pl.col("MA200")) & (pl.col("MA20") > pl.col("MA60")))
    return df_f.sort("ROC_120", descending=True)


STRATEGY_FILTERS = {
    "minervini":  _minervini_filter,
    "oneil":      _oneil_filter,
    "ryan":       _ryan_filter,
    "larry":      _larry_filter,
    "sector":     _sector_filter,
    "kquant":     _kang_quant_filter,
    "meta_short": _meta_short_filter,
    "meta_long":  _meta_long_filter,
}


# ─── 핵심 백테스트 함수 ─────────────────────────────────────────

def _simulate_trade(
    df_future: pl.DataFrame,
    ticker: str,
    entry_price: float,
    atr_val: float,
    max_hold_days: int = MAX_HOLD_DAYS,
    target_profit: float = TARGET_PROFIT,
    stop_loss: float = STOP_LOSS,
    use_atr: bool = True,
) -> dict:
    """개별 종목 시뮬레이션: 중복 ATR 계산 제거 및 최적화"""
    if use_atr and atr_val > 0:
        atr_stops = calc_atr_stops(entry_price, atr_val, stop_mult=1.5, target_mult=3.0)
        tp_price = atr_stops["atr_target"]
        sl_price = atr_stops["atr_stop"]
    else:
        tp_price = entry_price * (1 + target_profit)
        sl_price = entry_price * (1 - stop_loss)

    df_t = df_future.filter(pl.col("Ticker") == ticker).sort("Date")
    rows = df_t.to_dicts()

    if not rows:
        return None

    hold_rows = rows[:max_hold_days]
    exit_price = None
    exit_day   = None
    exit_reason = "시간종료"
    
    max_high = entry_price
    mdd = 0.0
    running_max = entry_price

    for row in hold_rows:
        high  = float(row.get("High") or row.get("Close") or 0)
        low   = float(row.get("Low") or row.get("Close") or 0)
        close = float(row.get("Close") or 0)

        running_max = max(running_max, high)
        max_high    = max(max_high, high)
        dd = (running_max - low) / running_max * 100
        mdd = max(mdd, dd)

        if high >= tp_price:
            exit_price  = tp_price
            exit_day    = row["Date"]
            exit_reason = "익절(ATR)" if use_atr else "익절(+)"
            break

        if low <= sl_price:
            exit_price  = sl_price
            exit_day    = row["Date"]
            exit_reason = "손절(ATR)" if use_atr else "손절(-)"
            break

        exit_price = close
        exit_day   = row["Date"]

    if exit_price is None or exit_price <= 0:
        return None

    transaction_fee = 0.0023  # 매수/매도 증권거래세 및 수수료 0.23%
    gross_roi = (exit_price - entry_price) / entry_price * 100
    net_roi = gross_roi - (transaction_fee * 2 * 100)
    max_roi = (max_high - entry_price) / entry_price * 100

    return {
        "exit_price":  round(exit_price, 0),
        "exit_day":    str(exit_day)[:10],
        "exit_reason": exit_reason,
        "roi":         round(net_roi, 2),
        "max_roi":     round(max_roi, 2),
        "mdd":         round(mdd, 2),
        "hit":         net_roi >= 0,
    }


def run_single_backtest(
    df_prepped_market: pl.DataFrame,
    test_date: date,
    strategy_name: str = "sector",
    top_n: int = TOP_N,
) -> dict:
    
    # 1. 스냅샷 즉시 추출 (Python For-loop 제거)
    df_snapshot = df_prepped_market.filter(pl.col("Date").cast(pl.Date) == pl.lit(test_date))
    
    if df_snapshot.height < 10:
        return {"status": "skip", "reason": "데이터 부족"}

    # 상대강도(RS Rank) 즉석 계산
    df_snapshot = df_snapshot.with_columns(
        (pl.col("ROC_120").rank(descending=True) / df_snapshot.height * 100).alias("RS_Rank_Pct")
    )

    # 2. 전략 필터 적용
    strategy_fn = STRATEGY_FILTERS.get(strategy_name, _sector_filter)
    try:
        df_filtered = strategy_fn(df_snapshot, "SIDEWAYS")
    except Exception:
        df_filtered = df_snapshot

    df_top = df_filtered.head(top_n)

    candidates = df_top.to_dicts()
    if not candidates:
        return {"status": "success", "sample_count": 0, "avg_roi": 0.0, "hit_rate": 0.0, "avg_mdd": 0.0, "details": []}

    # 3. 미래 데이터 로드 (T+1 이후)
    strat_max_hold = LONG_MAX_HOLD if strategy_name in LONG_STRATEGIES else SHORT_MAX_HOLD
    strat_tp = LONG_TP if strategy_name in LONG_STRATEGIES else SHORT_TP
    strat_sl = LONG_SL if strategy_name in LONG_STRATEGIES else SHORT_SL
    use_atr = False if strategy_name in LONG_STRATEGIES else True

    future_end = (pd.Timestamp(test_date) + pd.Timedelta(days=strat_max_hold * 2)).date()
    tickers = [c["Ticker"] for c in candidates]
    
    df_future = df_prepped_market.filter(
        (pl.col("Ticker").is_in(tickers)) &
        (pl.col("Date").cast(pl.Date) > pl.lit(test_date)) &
        (pl.col("Date").cast(pl.Date) <= pl.lit(future_end))
    )

    # 4. 종목별 시뮬레이션 (T+1 시가 진입 보정)
    ticker_names = load_ticker_name_map()
    results = []
    
    for c in candidates:
        ticker = c["Ticker"]
        df_t = df_future.filter(pl.col("Ticker") == ticker).sort("Date")
        future_rows = df_t.to_dicts()
        
        if not future_rows:
            continue
            
        # [핵심 보정] T+1일의 시가(Open)를 실전 진입가로 사용 (Look-ahead bias 제거)
        t_plus_1_open = float(future_rows[0].get("Open") or future_rows[0].get("Close") or 0)
        
        if strategy_name == "larry":
            target_p = float(c.get("Target_Price") or t_plus_1_open)
            # 장중 돌파 가격과 당일 시가 중 높은 가격으로 체결 (갭상승 반영)
            entry_price = max(target_p, t_plus_1_open)
        else:
            entry_price = t_plus_1_open
            
        if entry_price <= 0:
            continue

        atr_val = float(c.get("ATR") or 0)
        trade = _simulate_trade(
            df_future, ticker, entry_price, atr_val,
            max_hold_days=strat_max_hold, target_profit=strat_tp, stop_loss=strat_sl, use_atr=use_atr
        )
        if trade is None:
            continue

        ticker_name = ticker_names.get(ticker) or c.get("Name") or ticker
        results.append({
            "ticker": ticker, "name": ticker_name, "entry": round(entry_price, 0),
            "exit": trade["exit_price"], "exit_day": trade["exit_day"], "exit_reason": trade["exit_reason"],
            "roi": trade["roi"], "max_roi": trade["max_roi"], "mdd": trade["mdd"], "hit": trade["hit"],
        })

    if not results:
        return {"status": "success", "sample_count": 0, "avg_roi": 0.0, "hit_rate": 0.0, "avg_mdd": 0.0, "details": []}

    avg_roi = round(sum(r["roi"] for r in results) / len(results), 2)
    hit_rate = round(sum(1 for r in results if r["hit"]) / len(results) * 100, 1)
    avg_mdd = round(sum(r["mdd"] for r in results) / len(results), 2)

    return {
        "status": "success", "test_date": str(test_date), "strategy": strategy_name,
        "sample_count": len(results), "avg_roi": avg_roi, "hit_rate": hit_rate, "avg_mdd": avg_mdd, "details": results,
    }


# ─── 배치 백테스트 ────────────────────────────────────────────────

def run_batch_backtests(
    start_date_str: str,
    end_date_str: str,
    interval_weeks: int = 4,
    strategies: Optional[list[str]] = None,
):
    if strategies is None:
        strategies = ["sector", "larry", "minervini", "kquant"]

    os.makedirs(BACKTEST_DIR, exist_ok=True)
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    
    if not os.path.exists(market_path):
        print(f"❌ 시장 데이터 없음: {market_path}")
        return

    print(f"📂 시장 데이터 로딩 및 전처리 중... ({market_path})")
    df_market = pl.read_parquet(market_path) if SAVE_FORMAT == "parquet" else pl.read_csv(market_path)
    
    # [핵심 보정] 백테스트 시작 전 단 한 번만 벡터 연산 수행
    df_prepped_market = _prepare_market_data(df_market)
    print(f"✅ 데이터 전처리 완료! {df_prepped_market.height:,}행 스탠바이.")
    print(f"📊 전략 파라미터: 상위{TOP_N}종목 | 최대{MAX_HOLD_DAYS}거래일")

    start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    end_date   = datetime.strptime(end_date_str,   "%Y-%m-%d").date()

    all_reports = []
    current     = start_date

    while current <= end_date:
        for strategy in strategies:
            print(f"  🔬 [{current}] {strategy} 백테스트 중...")
            report = run_single_backtest(df_prepped_market, current, strategy_name=strategy)
            
            if report.get("status") == "success" and report.get("sample_count", 0) > 0:
                all_reports.append(report)
                fname = f"report_{current.strftime('%Y%m%d')}_{strategy}.json"
                fpath = os.path.join(BACKTEST_DIR, fname)
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(report, f, ensure_ascii=False, indent=2)
                print(f"    ✅ 완료 | 수익률: {report['avg_roi']}% | 승률: {report['hit_rate']}%")
            else:
                print(f"    ⚠️ 스킵 (조건 만족 종목 없음)")

        current += timedelta(weeks=interval_weeks)

    if all_reports:
        valid = [r for r in all_reports if r["sample_count"] > 0]
        summary = {
            "period": f"{start_date_str} ~ {end_date_str}",
            "strategies": strategies,
            "interval_weeks": interval_weeks,
            "total_tests": len(all_reports),
            "valid_tests": len(valid),
            "avg_roi": round(sum(r["avg_roi"] for r in valid) / len(valid), 2) if valid else 0.0,
            "avg_hit_rate": round(sum(r["hit_rate"] for r in valid) / len(valid), 2) if valid else 0.0,
        }
        with open(os.path.join(BACKTEST_DIR, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"\n✅ 백테스트 엔진 구동 완료 | 총 {len(all_reports)}회 | 평균 ROI: {summary['avg_roi']}%")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="백테스트 엔진 v3.1 — T+1 시가 실전 보정")
    parser.add_argument("--start",      default="2024-01-01")
    parser.add_argument("--end",        default="2025-06-01")
    parser.add_argument("--interval",   type=int, default=8)
    parser.add_argument("--strategies", nargs="+", default=["sector", "larry", "minervini", "kquant"])
    args = parser.parse_args()

    run_batch_backtests(
        args.start, args.end,
        interval_weeks=args.interval,
        strategies=args.strategies,
    )