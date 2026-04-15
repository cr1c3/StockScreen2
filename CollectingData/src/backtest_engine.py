"""
백테스트 엔진 v3 — TP/SL & 보유기간 제한 전략
- 진입: 과거 시점 스크리닝 상위 5종목
- 익절 기준: +30%
- 손절 기준: -7%
- 최대 보유: 15 거래일(약 3주)
- 3주 내 미도달 시 해당 시점 종가로 청산
"""
import os
import sys
import json
import polars as pl
import pandas as pd
from datetime import datetime, timedelta, date

# src 경로를 sys.path에 추가 (웹앱에서 import 시 필요)
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SRC_DIR)
from config import DATA_DIR, SAVE_FORMAT

BACKTEST_DIR = os.path.join(DATA_DIR, "backtest_results")

# ─── 전략 파라미터 ────────────────────────────────────────────────
TOP_N           = 5     # 상위 종목 수
TARGET_PROFIT   = 0.30  # 익절 기준 +30%
STOP_LOSS       = 0.07  # 손절 기준 -7%
MAX_HOLD_DAYS   = 15    # 최대 보유 거래일 (약 3주)


# ─── 유틸리티 ────────────────────────────────────────────────────

def _get_trading_days(df_market: pl.DataFrame) -> list[date]:
    """market DataFrame에서 실제 거래일 목록 추출"""
    dates = (
        df_market
        .select(pl.col("Date").cast(pl.Date))
        .unique()
        .sort("Date")
        .to_series()
        .to_list()
    )
    return dates


# ─── 전략 필터 ───────────────────────────────────────────────────

def _minervini_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """미너비니 트렌드 템플릿 필터"""
    return df_slice.filter(
        (pl.col("Close") > pl.col("MA60")) &
        (pl.col("Close") > pl.col("MA20")) &
        (pl.col("ROC_20") > -10)
    )


def _larry_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """래리 윌리엄스 변동성 돌파"""
    return df_slice.filter(
        (pl.col("Volume") > pl.col("AvgVol20") * 1.3) &
        (pl.col("Close") > pl.col("MA20"))
    )


def _sector_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """모멘텀 상위 (RS 프록시)"""
    if "MA200" in df_slice.columns:
        return df_slice.filter(
            (pl.col("Close") > pl.col("MA60")) &
            (pl.col("ROC_20") > -5)
        )
    return df_slice.filter(
        (pl.col("Close") > pl.col("MA20")) &
        (pl.col("ROC_20") > -5)
    )


def _meta_short_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """Meta Pick 단기: Larry + Minervini + Sector 교차 검증"""
    df_larry = _larry_filter(df_slice, regime).with_columns(pl.lit(1).alias("larry_hit"))
    df_minervini = _minervini_filter(df_slice, regime).with_columns(pl.lit(1).alias("minervini_hit"))
    df_sector = _sector_filter(df_slice, regime).with_columns(pl.lit(1).alias("sector_hit"))

    df_scored = df_slice.join(df_larry.select(["Ticker", "larry_hit"]), on="Ticker", how="left")
    df_scored = df_scored.join(df_minervini.select(["Ticker", "minervini_hit"]), on="Ticker", how="left")
    df_scored = df_scored.join(df_sector.select(["Ticker", "sector_hit"]), on="Ticker", how="left")

    df_scored = df_scored.fill_null(0)
    df_scored = df_scored.with_columns(
        (pl.col("larry_hit") + pl.col("minervini_hit") + pl.col("sector_hit")).alias("meta_hits")
    )
    return df_scored.filter(pl.col("meta_hits") > 0).sort(["meta_hits", "ROC_20"], descending=[True, True])


def _meta_long_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """Meta Pick 중장기: 장기 이평선(MA200) 정배열 + 우량 모멘텀"""
    if "MA200" in df_slice.columns:
        df_f = df_slice.filter(
            (pl.col("Close") > pl.col("MA200")) &
            (pl.col("MA20") > pl.col("MA60"))
        )
    else:
        df_f = df_slice.filter(pl.col("MA60") > 0)
    
    # 중장기는 ROC_60 기준으로 우선순위 부여
    if "ROC_60" in df_f.columns:
        return df_f.sort("ROC_60", descending=True)
    return df_f.sort("ROC_20", descending=True)


STRATEGY_FILTERS = {
    "minervini":  _minervini_filter,
    "larry":      _larry_filter,
    "sector":     _sector_filter,
    "meta_short": _meta_short_filter,
    "meta_long":  _meta_long_filter,
}


# ─── 핵심 백테스트 함수 ─────────────────────────────────────────

def _simulate_trade(
    df_future: pl.DataFrame,
    ticker: str,
    entry_price: float,
    max_hold_days: int = MAX_HOLD_DAYS,
    target_profit: float = TARGET_PROFIT,
    stop_loss: float = STOP_LOSS,
) -> dict:
    """
    단일 종목 시뮬레이션:
    - 매 거래일 High/Low로 TP/SL 체크
    - 최대 max_hold_days 거래일 후 종가로 강제 청산
    """
    tp_price = entry_price * (1 + target_profit)
    sl_price = entry_price * (1 - stop_loss)

    df_t = df_future.filter(pl.col("Ticker") == ticker).sort("Date")
    rows = df_t.to_dicts()

    if not rows:
        return None

    # 실제 보유 기간은 최대 max_hold_days 거래일
    hold_rows = rows[:max_hold_days]

    exit_price = None
    exit_day   = None
    exit_reason = "시간종료"
    max_high = entry_price  # 최고가 추적 (최대 수익 계산용)
    mdd = 0.0
    running_max = entry_price

    for row in hold_rows:
        high  = float(row.get("High",  row["Close"]))
        low   = float(row.get("Low",   row["Close"]))
        close = float(row["Close"])

        # 최고가 / MDD 추적
        running_max = max(running_max, high)
        max_high    = max(max_high, high)
        dd = (running_max - low) / running_max * 100
        mdd = max(mdd, dd)

        # TP 체크: 당일 High이 익절 가격 이상이면 익절
        if high >= tp_price:
            exit_price  = tp_price          # 지정가 익절 가정
            exit_day    = row["Date"]
            exit_reason = "익절(+30%)"
            break

        # SL 체크: 당일 Low이 손절 가격 이하이면 손절
        if low <= sl_price:
            exit_price  = sl_price          # 지정가 손절 가정
            exit_day    = row["Date"]
            exit_reason = "손절(-7%)"
            break

        # 마지막 날에 도달하면 종가 청산
        exit_price = close
        exit_day   = row["Date"]

    if exit_price is None or exit_price <= 0:
        return None

    roi     = (exit_price - entry_price) / entry_price * 100
    max_roi = (max_high   - entry_price) / entry_price * 100

    return {
        "exit_price":  round(exit_price, 0),
        "exit_day":    str(exit_day)[:10],
        "exit_reason": exit_reason,
        "roi":         round(roi, 2),
        "max_roi":     round(max_roi, 2),
        "mdd":         round(mdd, 2),
        "hit":         roi >= 0,
    }


def run_single_backtest(
    df_market: pl.DataFrame,
    test_date: date,
    strategy_name: str = "sector",
    top_n: int = TOP_N,
) -> dict:
    """
    특정 과거 시점(test_date) 기준으로 스크리닝 후
    상위 top_n 종목에 대해 TP/SL/최대보유일 기반 시뮬레이션을 실행합니다.
    """
    # 1. 과거 데이터 슬라이싱
    lookback_start = (pd.Timestamp(test_date) - pd.Timedelta(days=365)).date()
    df_past = df_market.filter(
        (pl.col("Date").cast(pl.Date) >= pl.lit(lookback_start)) &
        (pl.col("Date").cast(pl.Date) <= pl.lit(test_date))
    )
    if df_past.height < 50:
        return {"status": "skip", "reason": "데이터 부족"}

    # 2. 종목별 스냅샷 생성 (최신 종가, MA20, MA60, 거래량 평균)
    def get_snapshot(df: pl.DataFrame) -> pl.DataFrame:
        rows = []
        for ticker, grp in df.group_by("Ticker"):
            grp = grp.sort("Date")
            closes  = grp["Close"].to_list()
            volumes = grp["Volume"].to_list()
            n = len(closes)
            if n < 5:
                continue
            close    = closes[-1]
            ma20     = sum(closes[-20:]) / min(n, 20)
            ma60     = sum(closes[-60:]) / min(n, 60)
            avg_vol  = sum(volumes[-20:]) / min(n, 20)
            vol      = volumes[-1]
            roc20    = (closes[-1] - closes[-min(21, n)]) / closes[-min(21, n)] * 100 if closes[-min(21, n)] > 0 else 0
            roc60    = (closes[-1] - closes[-min(61, n)]) / closes[-min(61, n)] * 100 if closes[-min(61, n)] > 0 else 0

            rows.append({
                "Ticker":   ticker[0] if isinstance(ticker, tuple) else ticker,
                "Close":    close,
                "MA20":     ma20,
                "MA60":     ma60,
                "Volume":   vol,
                "AvgVol20": avg_vol,
                "ROC_20":   roc20,
                "ROC_60":   roc60,
                "Date":     str(grp["Date"][-1])[:10],
            })
        return pl.DataFrame(rows) if rows else pl.DataFrame()

    df_snapshot = get_snapshot(df_past)
    if df_snapshot.height == 0:
        return {"status": "skip", "reason": "스냅샷 없음"}

    # 3. 전략 필터 적용
    strategy_fn = STRATEGY_FILTERS.get(strategy_name, _sector_filter)
    try:
        df_filtered = strategy_fn(df_snapshot, "SIDEWAYS")
    except Exception:
        df_filtered = df_snapshot

    # 4. 상위 top_n 종목 선택 (ROC_20 기준)
    if "ROC_20" in df_filtered.columns and df_filtered.height > 0:
        df_top = df_filtered.sort("ROC_20", descending=True).head(top_n)
    else:
        df_top = df_filtered.head(top_n)

    candidates = df_top.to_dicts()
    if not candidates:
        return {
            "status":       "success",
            "test_date":    str(test_date),
            "strategy":     strategy_name,
            "sample_count": 0,
            "avg_roi":      0.0,
            "hit_rate":     0.0,
            "avg_mdd":      0.0,
            "details":      [],
        }

    # 5. 미래 데이터 로드 (최대 보유일 + 약간의 버퍼)
    tickers     = [c["Ticker"] for c in candidates]
    
    # 전략별 청산 기준 동적 할당
    if strategy_name == "meta_long":
        strat_max_hold = MAX_HOLD_DAYS * 4  # 60 거래일 (약 3개월)
        strat_tp = 0.50  # 50% 익절
        strat_sl = 0.15  # -15% 손절
    else:
        strat_max_hold = MAX_HOLD_DAYS  # 원래 값(15일)
        strat_tp = TARGET_PROFIT        # 원래 값(0.30)
        strat_sl = STOP_LOSS            # 원래 값(0.07)

    future_end  = (pd.Timestamp(test_date) + pd.Timedelta(days=strat_max_hold * 2)).date()
    df_future   = df_market.filter(
        (pl.col("Ticker").is_in(tickers)) &
        (pl.col("Date").cast(pl.Date) > pl.lit(test_date)) &
        (pl.col("Date").cast(pl.Date) <= pl.lit(future_end))
    )

    # 6. 종목별 TP/SL 시뮬레이션
    results = []
    for c in candidates:
        ticker      = c["Ticker"]
        entry_price = float(c.get("Close", 0) or 0)
        if entry_price <= 0:
            continue

        trade = _simulate_trade(
            df_future, ticker, entry_price, 
            max_hold_days=strat_max_hold, 
            target_profit=strat_tp, 
            stop_loss=strat_sl
        )
        if trade is None:
            continue

        results.append({
            "ticker":      ticker,
            "name":        c.get("Name", ticker),
            "entry":       round(entry_price, 0),
            "exit":        trade["exit_price"],
            "exit_day":    trade["exit_day"],
            "exit_reason": trade["exit_reason"],
            "roi":         trade["roi"],
            "max_roi":     trade["max_roi"],
            "mdd":         trade["mdd"],
            "hit":         trade["hit"],
        })

    if not results:
        return {
            "status":       "success",
            "test_date":    str(test_date),
            "strategy":     strategy_name,
            "sample_count": 0,
            "avg_roi":      0.0,
            "hit_rate":     0.0,
            "avg_mdd":      0.0,
            "details":      [],
        }

    avg_roi  = round(sum(r["roi"]  for r in results) / len(results), 2)
    hit_rate = round(sum(1 for r in results if r["hit"]) / len(results) * 100, 1)
    avg_mdd  = round(sum(r["mdd"]  for r in results) / len(results), 2)

    return {
        "status":       "success",
        "test_date":    str(test_date),
        "strategy":     strategy_name,
        "sample_count": len(results),
        "avg_roi":      avg_roi,
        "hit_rate":     hit_rate,
        "avg_mdd":      avg_mdd,
        "details":      results,           # 상위 5개 전체 표시
    }


# ─── 배치 백테스트 ────────────────────────────────────────────────

def run_batch_backtests(
    start_date_str: str,
    end_date_str: str,
    interval_weeks: int = 4,
    strategies: list[str] | None = None,
):
    """
    지정 기간 동안 주기적으로 백테스트를 실행하고 결과를 저장합니다.
    """
    if strategies is None:
        strategies = ["sector", "larry", "minervini"]

    os.makedirs(BACKTEST_DIR, exist_ok=True)

    # 시장 데이터 로드
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    if not os.path.exists(market_path):
        print(f"❌ 시장 데이터 없음: {market_path}")
        return

    print(f"📂 시장 데이터 로딩 중... ({market_path})")
    df_market = pl.read_parquet(market_path)
    print(f"✅ {df_market.height:,}행 로드 완료")
    print(f"📊 전략 파라미터: 상위{TOP_N}종목 | 익절+{int(TARGET_PROFIT*100)}% | 손절-{int(STOP_LOSS*100)}% | 최대{MAX_HOLD_DAYS}거래일")

    start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    end_date   = datetime.strptime(end_date_str,   "%Y-%m-%d").date()

    all_reports = []
    current     = start_date

    while current <= end_date:
        for strategy in strategies:
            print(f"  🔬 [{current}] {strategy} 전략 백테스트 중...")
            report = run_single_backtest(df_market, current, strategy_name=strategy)
            if report.get("status") == "success" and report.get("sample_count", 0) > 0:
                all_reports.append(report)
                fname = f"report_{current.strftime('%Y%m%d')}_{strategy}.json"
                fpath = os.path.join(BACKTEST_DIR, fname)
                with open(fpath, "w", encoding="utf-8") as f:
                    json.dump(report, f, ensure_ascii=False, indent=2)
                print(f"    ✅ 저장: {fname} | ROI: {report['avg_roi']}% | 승률: {report['hit_rate']}%")
            else:
                print(f"    ⚠️  스킵 (종목 없음 또는 데이터 부족)")

        current += timedelta(weeks=interval_weeks)

    # 요약 파일 저장
    if all_reports:
        valid = [r for r in all_reports if r["sample_count"] > 0]
        summary = {
            "period":         f"{start_date_str} ~ {end_date_str}",
            "strategies":     strategies,
            "interval_weeks": interval_weeks,
            "total_tests":    len(all_reports),
            "valid_tests":    len(valid),
            "avg_roi":        round(sum(r["avg_roi"] for r in valid) / len(valid), 2) if valid else 0.0,
            "avg_hit_rate":   round(sum(r["hit_rate"] for r in valid) / len(valid), 2) if valid else 0.0,
            "params": {
                "top_n":         TOP_N,
                "target_profit": f"+{int(TARGET_PROFIT*100)}%",
                "stop_loss":     f"-{int(STOP_LOSS*100)}%",
                "max_hold_days": MAX_HOLD_DAYS,
            }
        }
        with open(os.path.join(BACKTEST_DIR, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"\n✅ 백테스트 완료 | 총 {len(all_reports)}회 | 평균 ROI: {summary['avg_roi']}%")
    else:
        print("⚠️  유효한 결과가 없습니다.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="백테스트 엔진 v3 — TP/SL 전략")
    parser.add_argument("--start",      default="2024-01-01")
    parser.add_argument("--end",        default="2025-06-01")
    parser.add_argument("--interval",   type=int, default=8)
    parser.add_argument("--strategies", nargs="+", default=["sector", "larry", "minervini"])
    args = parser.parse_args()

    run_batch_backtests(
        args.start, args.end,
        interval_weeks=args.interval,
        strategies=args.strategies,
    )
