import os
import sys
import time
from datetime import datetime, timedelta
import pandas as pd
from sqlalchemy import text
from concurrent.futures import ThreadPoolExecutor, as_completed
import FinanceDataReader as fdr

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

from app.database import SessionLocal, engine
from app.models.stock import StockMetadata, DailyOHLCV
from app.models.feature import FeatureStore
from app.pipeline.collector import Collector
from app.pipeline.validator import Validator
from app.pipeline.calculator import Calculator
from app.pipeline.manager import PipelineManager

def chunker(seq, size):
    return (seq[pos:pos + size] for pos in range(0, len(seq), size))

def fetch_single_ohlcv(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    try:
        df = fdr.DataReader(ticker, start_date, end_date)
        if df.empty:
            return pd.DataFrame()
        df = df.reset_index()
        df = df.rename(columns={
            "Date": "trade_date",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume"
        })
        df["ticker"] = ticker
        df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
        df["value"] = (df["close"] * df["volume"]).astype(int)
        return df[["ticker", "trade_date", "open", "high", "low", "close", "volume", "value"]]
    except Exception as e:
        return pd.DataFrame()

def main():
    print("=" * 60, flush=True)
    print(" 🚀 [Bulk Backfill] 3년 치 전 종목 데이터 점진적(Incremental) 적재 시작", flush=True)
    print("=" * 60, flush=True)
    
    collector = Collector()
    validator = Validator()
    calculator = Calculator()
    manager = PipelineManager()
    session = SessionLocal()
    
    print("\n[Step 1] 전 종목 리스트 수집 중...", flush=True)
    meta_df = collector.fetch_stock_metadata()
    if meta_df.empty:
        print("❌ 메타데이터 수집 실패", flush=True)
        return
        
    tickers = meta_df["ticker"].tolist()
    meta_df = meta_df.where(pd.notnull(meta_df), None)
    meta_rows = meta_df.to_dict(orient="records")
    manager.upsert_rows(session, StockMetadata, meta_rows, ["ticker"])
    print(f"✅ DB 메타데이터 적재 완료 ({len(tickers)}개 종목)", flush=True)
    
    end_date = datetime(2026, 7, 20)
    start_date = end_date - timedelta(days=365 * 4) # 4년전
    start_date_str = start_date.strftime("%Y-%m-%d")
    end_date_str = end_date.strftime("%Y-%m-%d")
    
    # 2. 이미 수집된 종목 필터링 (Incremental)
    res = session.execute(text("SELECT ticker, COUNT(*) as cnt, MAX(trade_date) as m_date FROM daily_ohlcv GROUP BY ticker")).fetchall()
    existing_map = {r[0]: (r[1], r[2]) for r in res}
    
    # 조건: 4년치면 최소 800영업일 이상이고, 최신일자가 2026-07-20 근처인 종목은 스킵
    remaining_tickers = []
    for t in tickers:
        if t in existing_map:
            cnt, m_date = existing_map[t]
            if cnt > 800 and str(m_date) >= '2026-07-16':
                continue
        remaining_tickers.append(t)
        
    print(f"\n[Step 2] 전체 {len(tickers)} 중 이미 수집완료된 종목 제외 -> 수집 대상 {len(remaining_tickers)}개", flush=True)
    
    if remaining_tickers:
        print(f"4년 치 OHLCV 주가 수집 중 ({start_date_str} ~ {end_date_str})...", flush=True)
        completed = 0
        total = len(remaining_tickers)
        
        # 순차적으로 다운로드하며 바로바로 DB 저장 (안전성 최우선)
        for i, ticker in enumerate(remaining_tickers):
            df = fetch_single_ohlcv(ticker, start_date_str, end_date_str)
            if not df.empty:
                # 검증 및 DB 적재
                df = validator.validate_ohlcv(df)
                df = validator.interpolate_missing_dates(df)
                rows = df.to_dict(orient="records")
                mapped = [{
                    "ticker": r["ticker"],
                    "trade_date": r["trade_date"],
                    "open": r["open"],
                    "high": r["high"],
                    "low": r["low"],
                    "close": r["close"],
                    "volume": r["volume"],
                    "value": r["value"]
                } for r in rows]
                
                # 기존 해당 종목 데이터 삭제 후 통째로 교체
                session.execute(text("DELETE FROM daily_ohlcv WHERE ticker = :t"), {"t": ticker})
                session.commit()
                
                manager.upsert_rows(session, DailyOHLCV, mapped, ["ticker", "trade_date"])
                
            completed += 1
            if completed % 50 == 0:
                print(f"  -> 수집 진행률: {completed}/{total} 완료...", flush=True)
            time.sleep(0.05) # Naver IP 차단 방지 딜레이
            
    print("✅ 전체 종목 OHLCV DB 적재 완료!", flush=True)
    
    print("\n[Step 3] 재무 데이터 연동", flush=True)
    try:
        res = session.execute(text("SELECT ticker, revenue, operating_income, net_income, roe_ratio, market_cap FROM fundamentals_snapshot")).fetchall()
        fund_df = pd.DataFrame(res, columns=["ticker", "revenue", "operating_income", "net_income", "roe_ratio", "market_cap"])
    except Exception as e:
        print(f"⚠️ 재무 데이터 로드 실패 (테이블 없음 등). 빈 재무 데이터로 진행합니다. 사유: {e}")
        fund_df = pd.DataFrame(columns=["ticker", "revenue", "operating_income", "net_income", "roe_ratio", "market_cap"])
    
    print("\n[Step 4] 전체 OHLCV DB 로드 후 Polars 3년 치 피처 일괄 연산...", flush=True)
    ohlcv_res = session.execute(text("SELECT ticker, trade_date, open, high, low, close, volume, value FROM daily_ohlcv WHERE trade_date >= :s"), {"s": start_date_str}).fetchall()
    full_ohlcv_df = pd.DataFrame(ohlcv_res, columns=["ticker", "trade_date", "open", "high", "low", "close", "volume", "value"])
    
    start_time = time.time()
    feature_df = calculator.calculate_features(full_ohlcv_df, meta_df, fund_df)
    
    feature_start_date = end_date - timedelta(days=365 * 3) # 3년전
    feature_start_date_str = feature_start_date.strftime("%Y-%m-%d")
    feature_df['trade_date'] = pd.to_datetime(feature_df['trade_date']).dt.date
    feature_df = feature_df[feature_df['trade_date'] >= feature_start_date.date()]
    print(f"✅ 연산 완료! 소요시간: {time.time() - start_time:.2f}초. 적재 대상 피처: {len(feature_df)}행.", flush=True)
    
    print("\n[Step 5] Feature Store DB 전체 덮어쓰기 중...", flush=True)
    feature_rows = feature_df.where(pd.notnull(feature_df), None).to_dict(orient="records")
    mapped_features = []
    for row in feature_rows:
        mapped_features.append({
            "ticker": row["ticker"],
            "base_date": row["trade_date"],
            "close_price": row["close_price"],
            "prev_close": row["prev_close"],
            "change_pct": row["change_pct"],
            "market_cap": row["market_cap"],
            "ma5": row["ma5"], "ma10": row["ma10"], "ma20": row["ma20"], 
            "ma50": row["ma50"], "ma60": row["ma60"], "ma120": row["ma120"], 
            "ma150": row["ma150"], "ma200": row["ma200"], "ma240": row["ma240"],
            "trend_score": row["trend_score"],
            "trend_stage": row["trend_stage"],
            "ma_alignment": row["ma_alignment"],
            "rs_score": row["rs_score"],
            "rsi14": row["rsi14"],
            "roc20": row["roc20"],
            "volume": row["volume"],
            "avg_volume20": row["avg_volume20"],
            "volume_ratio": row["volume_ratio"],
            "volume_dryup": row["volume_dryup"],
            "atr14": row["atr14"],
            "atr_pct": row["atr_pct"],
            "vcp_score": row["vcp_score"],
            "vcp_count": row["vcp_count"],
            "vcp_depth": row["vcp_depth"],
            "vcp_duration": row["vcp_duration"],
            "pivot_price": row["pivot_price"]
        })
        
    session.execute(text("DELETE FROM feature_store"))
    session.commit()
    
    for i, chunk in enumerate(chunker(mapped_features, 50000)):
        manager.upsert_rows(session, FeatureStore, chunk, ["ticker", "base_date"])
        print(f"  - Chunk {i+1} 삽입 완료", flush=True)
        
    session.close()
    print("\n🎉 [완료] 3년 치 전 종목 피처 데이터 구축이 성공적으로 완료되었습니다!", flush=True)

if __name__ == "__main__":
    main()
