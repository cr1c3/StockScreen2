"""
Batch backfill script to repair historical zero-filled InvestorFlow rows
using the Naver Mobile Stock Trend API aligned to each ticker's DailyOHLCV range.

Usage:
    PYTHONPATH=. python scripts/backfill_investor_flow.py --limit 100 --days 365
"""
import argparse
import os
import sys
from datetime import timedelta

backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

import pandas as pd
from sqlalchemy import desc, func

from app.database import SessionLocal, engine, ensure_schema_migrations
from app.models.feature import FeatureStore
from app.models.stock import DailyOHLCV, InvestorFlow
from app.pipeline.collector import Collector
from app.services.chart_service import _upsert_rows


def backfill_investor_flow(limit: int = 100, days: int = 365) -> None:
    ensure_schema_migrations(engine)
    db = SessionLocal()
    collector = Collector()

    try:
        latest_feat_date = db.query(func.max(FeatureStore.base_date)).scalar()
        if latest_feat_date:
            top_rows = (
                db.query(FeatureStore.ticker)
                .filter(FeatureStore.base_date == latest_feat_date)
                .order_by(desc(FeatureStore.rs_score))
                .limit(limit)
                .all()
            )
            tickers = [r[0] for r in top_rows]
        else:
            top_rows = db.query(DailyOHLCV.ticker).distinct().limit(limit).all()
            tickers = [r[0] for r in top_rows]

        print(f"🚀 [Backfill] {len(tickers)}개 종목의 Naver 투자자 수급 일괄 복구 시작 (최근 {days}일)...")
        updated_tickers = 0
        updated_rows = 0

        for idx, ticker in enumerate(tickers, start=1):
            max_date = (
                db.query(func.max(DailyOHLCV.trade_date))
                .filter(DailyOHLCV.ticker == ticker)
                .scalar()
            )
            if not max_date:
                continue
            start_date = max_date - timedelta(days=days)
            flow_df = collector.fetch_investor_flow(
                ticker,
                start_date.isoformat(),
                max_date.isoformat(),
                max_pages=10,
            )
            if not flow_df.empty:
                rows = flow_df.where(pd.notnull(flow_df), None).to_dict(orient="records")
                _upsert_rows(db, InvestorFlow, rows, ["ticker", "trade_date"])
                updated_tickers += 1
                updated_rows += len(rows)

            if idx % 20 == 0 or idx == len(tickers):
                print(f"  진행률 {idx}/{len(tickers)} | 복구 종목: {updated_tickers} | 적재 행: {updated_rows}")

        print(f"🎉 [Backfill] 완료: {updated_tickers}개 종목, 총 {updated_rows}행 갱신.")
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="Backfill InvestorFlow from Naver Trend API")
    parser.add_argument("--limit", type=int, default=100, help="상위 RS 종목 수")
    parser.add_argument("--days", type=int, default=365, help="수급 복구 달력 일수")
    args = parser.parse_args()
    backfill_investor_flow(limit=args.limit, days=args.days)


if __name__ == "__main__":
    main()
