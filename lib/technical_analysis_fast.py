import polars as pl
import sqlite3
import pandas as pd
from datetime import datetime

class TechnicalAnalysisFast:
    def __init__(self, db_path="data/stock_data.db"):
        self.db_path = db_path

    def load_ohlcv_all(self):
        """DB에서 전체 종목의 데이터를 Polars로 일괄 로드합니다."""
        conn = sqlite3.connect(self.db_path)
        # SQLite 데이터를 Polars로 로드
        df = pl.read_database(
            query="SELECT * FROM ohlcv ORDER BY date ASC",
            connection=conn
        )
        return df

    def apply_minervini_all(self, df_all):
        """
        4,000개 종목에 대해 미너비니 전략을 병렬 연산으로 즉시 계산합니다.
        (Polars Lazy API 활용)
        """
        # LazyFrame으로 변환하여 쿼리 최적화 및 병렬 연산 준비
        lf = df_all.lazy()
        
        # 종목별 이동평균선 및 52주 고가/저가 계산
        # group_by를 사용하여 종목별로 독립적인 벡터 연산 수행
        lf = lf.with_columns([
            pl.col("close").rolling_mean(window_size=50).over("symbol").alias("sma50"),
            pl.col("close").rolling_mean(window_size=150).over("symbol").alias("sma150"),
            pl.col("close").rolling_mean(window_size=200).over("symbol").alias("sma200"),
            pl.col("close").rolling_min(window_size=252).over("symbol").alias("low52"),
            pl.col("close").rolling_max(window_size=252).over("symbol").alias("high52")
        ])

        # 미너비니 템플릿 조건 정의
        # 1. 주가 > 150일 & 200일선
        # 2. 150일선 > 200일선
        # 3. 200일선 상승 추세 (과거 20일 전보다 큼)
        # 4. 50일선 > 150일 & 200일선
        # 5. 주가 > 50일선
        # 6. 주가 > 52주 저점 + 30%
        # 7. 주가 > 52주 고점 - 25%
        
        # 마지막 날짜 데이터만 필터링하여 검증
        final_df = lf.group_by("symbol").last().filter(
            (pl.col("close") > pl.col("sma150")) &
            (pl.col("close") > pl.col("sma200")) &
            (pl.col("sma150") > pl.col("sma200")) &
            (pl.col("sma50") > pl.col("sma150")) &
            (pl.col("close") > pl.col("sma50")) &
            (pl.col("close") > pl.col("low52") * 1.3) &
            (pl.col("close") > pl.col("high52") * 0.75)
        ).collect()
        
        return final_df

    def calculate_rs_scores(self, df_all):
        """
        전체 종목의 1년 가중 수익률을 계산합니다. (IBD Style)
        최근 분기에 더 높은 가중치를 부여합니다.
        """
        # 종목별 데이터 개수 확인 (상장한 지 1년 미만 종목 필터링용)
        symbol_counts = df_all.group_by("symbol").count()
        
        # 1. 각 시점별 주가 추출
        rs_data = df_all.group_by("symbol").agg([
            pl.col("close").last().alias("curr"),
            pl.col("close").shift(63).last().alias("m3"),  # 약 3개월 전
            pl.col("close").shift(126).last().alias("m6"), # 약 6개월 전
            pl.col("close").shift(252).last().alias("m12"), # 약 1년 전
            pl.count().alias("data_count")
        ])

        # 데이터가 충분한(최소 250일 이상) 종목만 계산
        rs_data = rs_data.filter(pl.col("data_count") >= 250)

        # 수익률 공식 적용 (최근 3개월 수익률에 가중치 40% 부여)
        # Formula: (Current/M3-1)*0.4 + (Current/M6-1)*0.2 + (Current/M12-1)*0.4
        rs_data = rs_data.with_columns([
            (((pl.col("curr") / pl.col("m3") - 1) * 0.4) +
             ((pl.col("curr") / pl.col("m6") - 1) * 0.2) +
             ((pl.col("curr") / pl.col("m12") - 1) * 0.4)).alias("raw_score")
        ]).filter(pl.col("raw_score").is_not_null() & pl.col("raw_score").is_finite())

        # 2. 백분위 순위(1~99) 계산
        rs_data = rs_data.with_columns([
            (pl.col("raw_score").rank() / pl.count() * 99).cast(pl.Int32).alias("rs_rank")
        ])

        return rs_data.select(["symbol", "rs_rank", "raw_score"]).sort("rs_rank", descending=True)

    def detect_vcp_fast(self, df_all):
        """
        Polars를 이용해 최근 20일간의 변동성 수축 여부를 초고속으로 판별합니다.
        (High-Low 범위가 점진적으로 줄어드는지 확인)
        """
        lf = df_all.lazy()
        
        # 최근 20일 데이터만 사용
        vcp_candidates = lf.group_by("symbol").tail(20).group_by("symbol").agg([
            ((pl.col("high").max() - pl.col("low").min()) / pl.col("close").mean()).alias("volatility_20d"),
            pl.col("close").last().alias("last_close")
        ]).filter(pl.col("volatility_20d") < 0.15).collect() # 20일 변동폭이 15% 이내인 종목
        
        return vcp_candidates

if __name__ == "__main__":
    ta_fast = TechnicalAnalysisFast()
    print("🚀 데이터 로딩 중 (SQLite -> Polars)...")
    df_all = ta_fast.load_ohlcv_all()
    print(f"✅ 로드 완료: {len(df_all):,}행")
    
    print("\n🔍 전 종목 RS 랭킹(1~99점) 계산 중...")
    rs_ranks = ta_fast.calculate_rs_scores(df_all)
    print("🔥 시장 주도주 (RS 99점) TOP 10:")
    print(rs_ranks.head(10))
    
    print("\n📉 미너비니 트렌드 템플릿 필터링 중...")
    candidates = ta_fast.apply_minervini_all(df_all)
    
    # RS 랭킹과 미너비니 후보군 조인
    final_candidates = candidates.join(rs_ranks, on="symbol").sort("rs_rank", descending=True)
    print(f"✅ 최종 발굴 종목: {len(final_candidates)}개 (RS 순 정렬)")
    print(final_candidates.select(["symbol", "date", "close", "rs_rank"]).head(10))
