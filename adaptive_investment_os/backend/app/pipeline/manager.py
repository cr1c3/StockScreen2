import os
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import text

from app.database import SessionLocal, is_sqlite
from app.models.stock import StockMetadata, DailyOHLCV, InvestorFlow, CorporateActions
from app.models.feature import FeatureStore, FeatureSnapshot

from app.pipeline.collector import Collector
from app.pipeline.validator import Validator
from app.pipeline.calculator import Calculator

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

class PipelineManager:
    def __init__(self):
        self.collector = Collector()
        self.validator = Validator()
        self.calculator = Calculator()

    def upsert_rows(self, session: Session, model, rows: list, keys: list):
        """
        PostgreSQL 또는 SQLite의 dialect에 맞춰 대량 Upsert를 안전하게 수행합니다.
        """
        if not rows:
            return
            
        dialect = session.bind.dialect.name
        # SQLite 변수 제한 오류 방지를 위해 청크 분할
        chunk_size = 500 if dialect == "sqlite" else 5000
        
        for i in range(0, len(rows), chunk_size):
            chunk = rows[i:i+chunk_size]
            
            if dialect == "postgresql":
                stmt = pg_insert(model).values(chunk)
                update_dict = {c.name: stmt.excluded[c.name] for c in model.__table__.columns if c.name not in keys}
                stmt = stmt.on_conflict_do_update(
                    index_elements=keys,
                    set_=update_dict
                )
                session.execute(stmt)
            else:  # sqlite
                stmt = sqlite_insert(model).values(chunk)
                update_dict = {c.name: stmt.excluded[c.name] for c in model.__table__.columns if c.name not in keys}
                stmt = stmt.on_conflict_do_update(
                    index_elements=keys,
                    set_=update_dict
                )
                session.execute(stmt)
                
        session.commit()

    def run_daily_pipeline(self, target_date_str: str = None, days_back: int = 365, custom_tickers: list = None):
        """
        일일 데이터 수집, 검증, 피처 연산 및 데이터베이스 적재 과정을 조율합니다.
        """
        # 날짜 설정
        if target_date_str is None:
            # 장이 마감된 이후(16시 이후)이면 오늘, 아니면 어제 날짜 기준
            now = datetime.now()
            if now.hour < 16:
                target_date = now - timedelta(days=1)
            else:
                target_date = now
            # 주말 조정
            while target_date.weekday() >= 5:
                target_date -= timedelta(days=1)
            target_date_str = target_date.strftime("%Y-%m-%d")
            
        target_date = datetime.strptime(target_date_str, "%Y-%m-%d").date()
        start_date_str = (target_date - timedelta(days=days_back)).strftime("%Y-%m-%d")
        
        print("=" * 60)
        print(f" 📈 [Pipeline Manager] Pipeline 시작 (기준일: {target_date_str})")
        print(f" 📅 시계열 분석 범위: {start_date_str} ~ {target_date_str}")
        print("=" * 60)
        
        session = SessionLocal()
        try:
            # 1. 종목 메타데이터 수집 및 적재
            print("\nStep 1. 종목 메타데이터 수집 중...")
            meta_df = self.collector.fetch_stock_metadata()
            
            # 테스트 모드 여부 확인 (삼전, 하이닉스만 수집하여 테스트 속도 향상)
            # 여기서는 편의상 상위 15개 종목만 샘플링하여 파이프라인 수동 테스트 시 과도한 시간 소요 방지
            import sys
            is_test = "--test" in sys.argv or "--quick-test" in sys.argv
            if is_test:
                print("⚠️ [Test Mode] 상위 5개 종목만 샘플링하여 속도 최적화 테스트를 수행합니다.")
                meta_df = meta_df.head(5)
            elif custom_tickers:
                print(f"ℹ️ [Custom Mode] 지정된 {len(custom_tickers)}개 종목에 대해서만 데이터를 수집합니다.")
                # 외부 수집 실패로 2개 종목만 있는 경우 DB에서 다량 로드
                if len(meta_df) <= 2:
                    try:
                        res = session.execute(text("SELECT ticker, market, company_name, sector, industry FROM stock_metadata")).fetchall()
                        db_meta_df = pd.DataFrame(res, columns=["ticker", "market", "company_name", "sector", "industry"])
                        meta_df = db_meta_df[db_meta_df["ticker"].isin(custom_tickers)].copy()
                        print(f"✅ DB에서 {len(meta_df)}개 종목의 메타데이터를 성공적으로 로드했습니다.")
                    except Exception as e:
                        print(f"⚠️ [Pipeline Manager] DB 메타데이터 로드 실패: {e}")
                    
                    if meta_df.empty:
                        meta_df = pd.DataFrame([{"ticker": t, "market": "KOSPI", "company_name": t, "sector": None, "industry": None} for t in custom_tickers])
                else:
                    meta_df = meta_df[meta_df["ticker"].isin(custom_tickers)].copy()
                
            # NaN / NaT 결측치를 파이썬 None으로 일괄 전환하여 SQLAlchemy insert 에러 방지
            meta_df = meta_df.where(pd.notnull(meta_df), None)
            meta_rows = meta_df.to_dict(orient="records")
            self.upsert_rows(session, StockMetadata, meta_rows, ["ticker"])
            print(f"✅ StockMetadata 적재 완료 ({len(meta_rows)}개 종목)")

            # 2. OHLCV 주가 수집 및 적재
            tickers = meta_df["ticker"].tolist()
            print(f"\nStep 2. {len(tickers)}개 종목의 주가(OHLCV) 수집 중...")
            ohlcv_df = self.collector.fetch_ohlcv_batch(tickers, start_date_str, target_date_str)
            
            if ohlcv_df.empty:
                print("❌ 수집된 주가 데이터가 없습니다. 파이프라인을 종료합니다.")
                return
                
            # 데이터 검증 (이상치 교정 등)
            print("🔍 수집된 주가 데이터 검증 및 보정 중...")
            validated_ohlcv_df = self.validator.validate_ohlcv(ohlcv_df)
            validated_ohlcv_df = self.validator.interpolate_missing_dates(validated_ohlcv_df)
            
            ohlcv_rows = validated_ohlcv_df.to_dict(orient="records")
            # 스키마 컬럼과 DB 컬럼 매핑
            mapped_ohlcv_rows = []
            for row in ohlcv_rows:
                mapped_ohlcv_rows.append({
                    "ticker": row["ticker"],
                    "trade_date": row["trade_date"],
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                    "value": row["value"]
                })
                
            self.upsert_rows(session, DailyOHLCV, mapped_ohlcv_rows, ["ticker", "trade_date"])
            print(f"✅ DailyOHLCV 적재 완료 ({len(mapped_ohlcv_rows)}행)")

            # 3. 투자자 수급 동향 수집 및 적재
            print(f"\nStep 3. 수급(기관/외국인) 데이터 수집 중...")
            flow_df = self.collector.fetch_investor_flow_batch(tickers, start_date_str, target_date_str)
            if not flow_df.empty:
                flow_rows = flow_df.to_dict(orient="records")
                self.upsert_rows(session, InvestorFlow, flow_rows, ["ticker", "trade_date"])
                print(f"✅ InvestorFlow 적재 완료 ({len(flow_rows)}행)")

            # 4. 재무/가치 지표 크롤링 및 수집 (네이버 금융 스크래퍼)
            print(f"\nStep 4. 기업 주요 재무 지표 크롤링 중...")
            # 캐싱 로직: 데이터베이스에 이미 존재하는 종목은 올해 재무 데이터가 있다면 스킵
            # 테스트 모드 시 바로 수집
            fundamentals_to_fetch = []
            
            # DB에서 기존 재무 정보 조회 (SQLite/PG 공통)
            existing_fundamental_tickers = set()
            try:
                # 최근 수집된 feature_store의 영업이익률/실적이 있는 ticker 목록 조회
                res = session.execute(text("SELECT DISTINCT ticker FROM feature_store WHERE operating_margin IS NOT NULL")).fetchall()
                existing_fundamental_tickers = {r[0] for r in res}
            except Exception:
                pass
                
            for t in tickers:
                if is_test or t not in existing_fundamental_tickers:
                    fundamentals_to_fetch.append(t)
                    
            if fundamentals_to_fetch:
                print(f"🔄 이미 최신 재무가 캐시된 종목을 제외한 {len(fundamentals_to_fetch)}개 종목 크롤링을 시작합니다...")
                # 재무 수집은 속도 지연을 최소화하기 위해 15개 병렬 스레드로 가동
                fundamentals_list = self.collector.fetch_fundamentals_batch(fundamentals_to_fetch, max_workers=15)
            else:
                print("✅ 모든 종목의 최신 재무 정보가 이미 적재되어 있습니다. 크롤링을 건너뜁니다.")
                fundamentals_list = []
                
            # DB에서 기존 캐싱된 재무정보 및 시가총액을 FeatureSnapshot JSON에서 로드하여 병합
            cached_fundamentals = []
            try:
                query = """
                    SELECT f.ticker, f.feature_json
                    FROM feature_snapshot f
                    INNER JOIN (
                        SELECT ticker, MAX(snapshot_date) as max_date 
                        FROM feature_snapshot 
                        GROUP BY ticker
                    ) m ON f.ticker = m.ticker AND f.snapshot_date = m.max_date
                """
                db_res = session.execute(text(query)).fetchall()
                for r in db_res:
                    ticker = r[0]
                    fj = r[1]
                    import json
                    if isinstance(fj, str):
                        try:
                            fj = json.loads(fj)
                        except:
                            fj = {}
                    
                    if isinstance(fj, dict) and ("revenue" in fj or "market_cap" in fj):
                        cached_fundamentals.append({
                            "ticker": ticker,
                            "revenue": fj.get("revenue"),
                            "operating_income": fj.get("operating_income"),
                            "net_income": fj.get("net_income"),
                            "roe_ratio": fj.get("roe_ratio"),
                            "debt_ratio": fj.get("debt_ratio"),
                            "per_ratio": fj.get("per_ratio"),
                            "pbr_ratio": fj.get("pbr_ratio"),
                            "market_cap": fj.get("market_cap")
                        })
            except Exception as e:
                print(f"⚠️ [Pipeline Manager] DB 재무 캐시 로드 실패: {e}")

            new_fundamentals_df = pd.DataFrame(fundamentals_list)
            cached_fundamentals_df = pd.DataFrame(cached_fundamentals)
            
            if not new_fundamentals_df.empty and not cached_fundamentals_df.empty:
                cached_fundamentals_df = cached_fundamentals_df[~cached_fundamentals_df["ticker"].isin(new_fundamentals_df["ticker"])]
                fundamentals_df = pd.concat([new_fundamentals_df, cached_fundamentals_df], ignore_index=True)
            elif not new_fundamentals_df.empty:
                fundamentals_df = new_fundamentals_df
            else:
                fundamentals_df = cached_fundamentals_df

            # 5. 피처 계산 및 Feature Store 적재
            print(f"\nStep 5. Polars 기반 고속 기술적/기본적 피처(VCP, RS 등) 연산 중...")
            # DB에서 과거 {days_back}일 간의 전체 데이터를 불러와 피처 연산에 제공
            # (MA, RSI, RS Score 등을 정확히 계산하기 위해 과거 시계열 전체가 필요함)
            res = session.execute(
                text("SELECT ticker, trade_date, open, high, low, close, volume, value FROM daily_ohlcv WHERE trade_date >= :start_date AND trade_date <= :end_date"),
                {"start_date": start_date_str, "end_date": target_date_str}
            )
            db_ohlcv_df = pd.DataFrame(res.fetchall(), columns=["ticker", "trade_date", "open", "high", "low", "close", "volume", "value"])

            flow_res = session.execute(
                text("SELECT ticker, trade_date, institution_buy, foreign_buy FROM investor_flow WHERE trade_date >= :start_date AND trade_date <= :end_date"),
                {"start_date": start_date_str, "end_date": target_date_str}
            )
            db_flow_df = pd.DataFrame(flow_res.fetchall(), columns=["ticker", "trade_date", "institution_buy", "foreign_buy"])
            
            # 계산기 가동
            features_df = self.calculator.calculate_features(
                df_ohlcv=db_ohlcv_df,
                df_metadata=meta_df,
                df_fundamentals=fundamentals_df,
                df_investor_flow=db_flow_df,
            )
            
            # Convert trade_date to datetime.date to match target_date type
            features_df["trade_date"] = pd.to_datetime(features_df["trade_date"]).dt.date
            features_target_df = features_df[features_df["trade_date"] == target_date].copy()
            
            if features_target_df.empty:
                print(f"⚠️ 기준일({target_date_str})에 대한 신규 피처 데이터가 없습니다. (오늘 장이 열리지 않았거나 데이터 누락)")
                return
                
            print(f"📊 피처 스토어 적재용 대상 행 수: {len(features_target_df)}건")
            
            feature_rows = []
            snapshot_rows = []
            
            for _, row in features_target_df.iterrows():
                # FeatureStore ORM 객체와 필드 매칭
                # nan 값은 None으로 보정
                def val_or_none(v):
                    if pd.isna(v) or (isinstance(v, float) and not np.isfinite(v)):
                        return None
                    return v
                    
                # fundamentals 매핑
                operating_margin = None
                if "operating_income" in row and "revenue" in row:
                    rev = val_or_none(row["revenue"])
                    op_inc = val_or_none(row["operating_income"])
                    if rev and op_inc and rev > 0:
                        operating_margin = (op_inc / rev) * 100
                
                f_store_row = {
                    "ticker": row["ticker"],
                    "base_date": target_date,
                    "close_price": val_or_none(row["close_price"]),
                    "prev_close": val_or_none(row["prev_close"]),
                    "change_pct": val_or_none(row["change_pct"]),
                    "market_cap": val_or_none(row.get("market_cap")),
                    "turnover": None,
                    
                    "ma5": val_or_none(row["ma5"]),
                    "ma10": val_or_none(row["ma10"]),
                    "ma20": val_or_none(row["ma20"]),
                    "ma50": val_or_none(row["ma50"]),
                    "ma60": val_or_none(row["ma60"]),
                    "ma120": val_or_none(row["ma120"]),
                    "ma150": val_or_none(row["ma150"]),
                    "ma200": val_or_none(row["ma200"]),
                    "ma240": val_or_none(row["ma240"]),
                    "trend_score": val_or_none(row["trend_score"]),
                    "trend_stage": val_or_none(row["trend_stage"]),
                    "ma_alignment": bool(row["ma_alignment"]) if "ma_alignment" in row else None,
                    
                    "rs_score": val_or_none(row["rs_score"]),
                    "rsi14": val_or_none(row["rsi14"]),
                    "roc20": val_or_none(row["roc20"]),
                    "relative_strength": None,
                    
                    "volume": val_or_none(row["volume"]),
                    "avg_volume20": val_or_none(row["avg_volume20"]),
                    "volume_ratio": val_or_none(row["volume_ratio"]),
                    "volume_dryup": bool(row["volume_dryup"]) if "volume_dryup" in row else None,
                    
                    "atr14": val_or_none(row["atr14"]),
                    "atr_pct": val_or_none(row["atr_pct"]),

                    "institution_buy_ratio": val_or_none(row.get("institution_buy_ratio")),
                    "foreign_buy_ratio": val_or_none(row.get("foreign_buy_ratio")),
                    
                    "vcp_score": val_or_none(row["vcp_score"]),
                    "vcp_count": val_or_none(row["vcp_count"]),
                    "vcp_depth": val_or_none(row["vcp_depth"]),
                    "vcp_duration": val_or_none(row["vcp_duration"]),
                    "pivot_price": val_or_none(row["pivot_price"]),
                    
                    "operating_margin": val_or_none(operating_margin),
                    "eps_revision": None,
                    "sales_growth": None,
                    "quality_score": None,
                    "confidence": None
                }
                feature_rows.append(f_store_row)
                
                # Snapshot 직렬화 (JSON 저장)
                # JSONB 저장을 위해 DataFrame 행 전체를 clean dict로 변환
                clean_json = {k: val_or_none(v) for k, v in row.to_dict().items()}
                # datetime/date 오브젝트 문자열 변환
                clean_json["trade_date"] = str(clean_json["trade_date"])
                
                snapshot_rows.append({
                    "snapshot_date": target_date,
                    "ticker": row["ticker"],
                    "feature_version": "v6.0",
                    "feature_json": clean_json
                })
                
            # Bulk Upsert 실행
            self.upsert_rows(session, FeatureStore, feature_rows, ["ticker", "base_date"])
            self.upsert_rows(session, FeatureSnapshot, snapshot_rows, ["snapshot_date", "ticker", "feature_version"])
            print(f"✅ FeatureStore 및 FeatureSnapshot 적재 완료 ({len(feature_rows)}행)")
            
            # 5-2. 시장 건전성 지표 (Market Health Regime) 연산 및 저장
            print("\nStep 5-2. 시장 건전성 지표 (Market Health Regime) 연산 중...")
            try:
                from app.portfolio.market_health_engine import MarketHealthEngine
                health_engine = MarketHealthEngine()
                health_engine.run_market_health_check(session, target_date)
            except Exception as e:
                print(f"⚠️ [Pipeline Manager] 시장 건전성 연산 실패: {e}")
                import traceback
                traceback.print_exc()

            # 6. 실시간 경제 뉴스 수집 현황 요약
            print("\nStep 6. 실시간 경제/주요 뉴스 수집 중...")
            news_items = self.collector.fetch_news_rss()
            if news_items:
                print(f"📰 경제 RSS 속보 {len(news_items)}건 수집 완료 (Sample: '{news_items[0]['title']}')")
            else:
                print("ℹ️ 수집된 새로운 뉴스가 없습니다.")

            print("\n" + "="*60)
            print(" 🎉 [Pipeline Manager] 모든 일일 파이프라인 연산 및 동기화가 성공했습니다!")
            print("="*60)

        except Exception as e:
            session.rollback()
            print(f"❌ [Pipeline Manager] 파이프라인 가동 에러: {e}")
            import traceback
            traceback.print_exc()
        finally:
            session.close()

if __name__ == "__main__":
    manager = PipelineManager()
    # 특정일 시뮬레이션 테스트 (2026-07-03 금요일 데이터 수집)
    manager.run_daily_pipeline("2026-07-03")
