"""
백테스트 엔진 v2 — CollectingData 구조 완전 호환
- krx_market_3years.parquet 직접 사용 (DataManager 의존성 제거)
- Polars 벡터 연산으로 고속 처리
- 전략별(래리/미너비니/섹터 등) 과거 시점 스크리닝 + 미래 수익 계산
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


def _compute_indicators(df: pl.DataFrame) -> pl.DataFrame:
    """개별 종목 지표 계산 (MA20, MA60, MA200, RS, ATR14)"""
    df = df.sort("Date")
    df = df.with_columns([
        pl.col("Close").rolling_mean(20).over("Ticker").alias("MA20"),
        pl.col("Close").rolling_mean(60).over("Ticker").alias("MA60"),
        pl.col("Close").rolling_mean(200).over("Ticker").alias("MA200"),
        pl.col("Volume").rolling_mean(20).over("Ticker").alias("AvgVol20"),
    ])
    return df


def _minervini_filter(df_slice: pl.DataFrame, regime: str) -> pl.DataFrame:
    """미너비니 트렌드 템플릿 필터 (완화)"""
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
    """모멘텀 상위 (RS 프록시) — MA200 없어도 동작하도록 완화"""
    if "MA200" in df_slice.columns:
        return df_slice.filter(
            (pl.col("Close") > pl.col("MA60")) &
            (pl.col("ROC_20") > -5)
        )
    return df_slice.filter(
        (pl.col("Close") > pl.col("MA20")) &
        (pl.col("ROC_20") > -5)
    )


STRATEGY_FILTERS = {
    "minervini": _minervini_filter,
    "larry":     _larry_filter,
    "sector":    _sector_filter,
}


def run_single_backtest(
    df_market: pl.DataFrame,
    test_date: date,
    strategy_name: str = "sector",
    lookup_days: int = 20,
    top_n: int = 30,
) -> dict:
    """
    특정 과거 시점(test_date) 기준으로 스크리닝 후
    lookup_days 뒤의 수익률을 계산합니다.
    """
    # 1. 과거 데이터 슬라이싱 (최근 250일 기준으로 MA 계산)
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
            closes = grp["Close"].to_list()
            volumes = grp["Volume"].to_list()
            n = len(closes)
            if n < 5:
                continue
            close = closes[-1]
            ma20 = sum(closes[-20:]) / min(n, 20)
            ma60 = sum(closes[-60:]) / min(n, 60)
            avg_vol = sum(volumes[-20:]) / min(n, 20)
            vol = volumes[-1]
            roc20 = (closes[-1] - closes[-min(21, n)]) / closes[-min(21, n)] * 100 if closes[-min(21, n)] > 0 else 0

            rows.append({
                "Ticker": ticker[0] if isinstance(ticker, tuple) else ticker,
                "Close": close,
                "MA20": ma20,
                "MA60": ma60,
                "Volume": vol,
                "AvgVol20": avg_vol,
                "ROC_20": roc20,
                "Date": str(grp["Date"][-1])[:10],
            })
        return pl.DataFrame(rows) if rows else pl.DataFrame()

    df_snapshot = get_snapshot(df_past)
    if df_snapshot.height == 0:
        return {"status": "skip", "reason": "스냅샷 없음"}

    # 3. 전략 필터
    strategy_fn = STRATEGY_FILTERS.get(strategy_name, _sector_filter)
    try:
        df_filtered = strategy_fn(df_snapshot, "SIDEWAYS")
    except Exception as e:
        df_filtered = df_snapshot

    # 4. 상위 N종목 선택
    if "ROC_20" in df_filtered.columns and df_filtered.height > 0:
        df_filtered = df_filtered.sort("ROC_20", descending=True).head(top_n)
    else:
        df_filtered = df_filtered.head(top_n)

    candidates = df_filtered.to_dicts()
    if not candidates:
        return {
            "status": "success",
            "test_date": str(test_date),
            "strategy": strategy_name,
            "sample_count": 0,
            "avg_roi": 0.0,
            "hit_rate": 0.0,
            "avg_mdd": 0.0,
            "details": []
        }

    # 5. 미래 수익률 계산
    tickers = [c["Ticker"] for c in candidates]
    future_end = (pd.Timestamp(test_date) + pd.Timedelta(days=lookup_days + 20)).date()
    df_future = df_market.filter(
        (pl.col("Ticker").is_in(tickers)) &
        (pl.col("Date").cast(pl.Date) > pl.lit(test_date)) &
        (pl.col("Date").cast(pl.Date) <= pl.lit(future_end))
    )

    ticker_entry = {c["Ticker"]: float(c.get("Close", 0) or 0) for c in candidates}
    name_map     = {c["Ticker"]: c.get("Name", c["Ticker"]) for c in candidates}

    results = []
    for ticker, entry_price in ticker_entry.items():
        if entry_price <= 0:
            continue
        df_t = df_future.filter(pl.col("Ticker") == ticker).sort("Date")
        if df_t.height == 0:
            continue

        closes = df_t["Close"].to_list()
        n_close = min(lookup_days, len(closes))
        exit_price = float(closes[n_close - 1])
        max_price  = float(max(closes[:n_close]))

        roi     = (exit_price - entry_price) / entry_price * 100
        max_roi = (max_price  - entry_price) / entry_price * 100

        running_max, mdd = entry_price, 0.0
        for c in closes[:n_close]:
            running_max = max(running_max, float(c))
            dd = (running_max - float(c)) / running_max * 100
            mdd = max(mdd, dd)

        results.append({
            "ticker":  ticker,
            "name":    name_map.get(ticker, ticker),
            "entry":   round(entry_price, 0),
            "exit":    round(exit_price, 0),
            "roi":     round(roi, 2),
            "max_roi": round(max_roi, 2),
            "mdd":     round(mdd, 2),
            "hit":     roi > 0,
        })

    if not results:
        return {
            "status": "success",
            "test_date": str(test_date),
            "strategy": strategy_name,
            "sample_count": 0,
            "avg_roi": 0.0,
            "hit_rate": 0.0,
            "avg_mdd": 0.0,
            "details": []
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
        "details":      results[:10],
    }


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
            "period":       f"{start_date_str} ~ {end_date_str}",
            "strategies":   strategies,
            "interval_weeks": interval_weeks,
            "total_tests":  len(all_reports),
            "valid_tests":  len(valid),
            "avg_roi":      round(sum(r["avg_roi"] for r in valid) / len(valid), 2) if valid else 0.0,
            "avg_hit_rate": round(sum(r["hit_rate"] for r in valid) / len(valid), 2) if valid else 0.0,
        }
        with open(os.path.join(BACKTEST_DIR, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"\n✅ 백테스트 완료 | 총 {len(all_reports)}회 | 평균 ROI: {summary['avg_roi']}%")
    else:
        print("⚠️  유효한 결과가 없습니다.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="백테스트 엔진 v2")
    parser.add_argument("--start",    default="2024-01-01")
    parser.add_argument("--end",      default="2025-06-01")
    parser.add_argument("--interval", type=int, default=8)
    parser.add_argument("--strategies", nargs="+", default=["sector", "larry", "minervini"])
    args = parser.parse_args()

    run_batch_backtests(
        args.start, args.end,
        interval_weeks=args.interval,
        strategies=args.strategies,
    )
