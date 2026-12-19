import polars as pl
import pandas as pd
import numpy as np

class Calculator:
    def __init__(self):
        pass

    def calculate_features(
        self,
        df_ohlcv: pd.DataFrame,
        df_metadata: pd.DataFrame = None,
        df_fundamentals: pd.DataFrame = None,
        df_investor_flow: pd.DataFrame = None,
    ) -> pd.DataFrame:
        """
        주가 시세(OHLCV) 및 섹터/재무 메타데이터를 결합하여 Polars 기반으로 피처들을 고속 계산합니다.
        """
        if df_ohlcv.empty:
            return pd.DataFrame()

        # 1. Pandas DataFrame -> Polars DataFrame 변환
        pl_df = pl.from_pandas(df_ohlcv)
        
        # 날짜 타입 보장
        pl_df = pl_df.with_columns(pl.col("trade_date").cast(pl.Date))
        pl_df = pl_df.sort(["ticker", "trade_date"])

        # 2. 이동평균선(SMA) 연산
        pl_df = pl_df.with_columns([
            pl.col("close").rolling_mean(window_size=5).over("ticker").alias("ma5"),
            pl.col("close").rolling_mean(window_size=10).over("ticker").alias("ma10"),
            pl.col("close").rolling_mean(window_size=20).over("ticker").alias("ma20"),
            pl.col("close").rolling_mean(window_size=50).over("ticker").alias("ma50"),
            pl.col("close").rolling_mean(window_size=60).over("ticker").alias("ma60"),
            pl.col("close").rolling_mean(window_size=120).over("ticker").alias("ma120"),
            pl.col("close").rolling_mean(window_size=150).over("ticker").alias("ma150"),
            pl.col("close").rolling_mean(window_size=200).over("ticker").alias("ma200"),
            pl.col("close").rolling_mean(window_size=240).over("ticker").alias("ma240"),
            
            pl.col("volume").rolling_mean(window_size=20).over("ticker").alias("avg_volume20"),
            pl.col("volume").rolling_mean(window_size=50).over("ticker").alias("avg_volume50")
        ])

        # 3. True Range (TR) 및 ATR14 연산
        pl_df = pl_df.with_columns([
            pl.col("close").shift(1).over("ticker").alias("prev_close")
        ])
        
        # TR = max(high - low, abs(high - prev_close), abs(low - prev_close))
        pl_df = pl_df.with_columns([
            pl.max_horizontal([
                pl.col("high") - pl.col("low"),
                (pl.col("high") - pl.col("prev_close")).abs(),
                (pl.col("low") - pl.col("prev_close")).abs()
            ]).alias("tr")
        ])
        
        pl_df = pl_df.with_columns([
            pl.col("tr").rolling_mean(window_size=14).over("ticker").alias("atr14")
        ]).with_columns([
            (pl.col("atr14") / pl.col("close") * 100).alias("atr_pct")
        ])

        # 4. SMA 정배열 상태 판별 (MA5 > 10 > 20 > 60 > 120 > 240)
        pl_df = pl_df.with_columns([
            (
                (pl.col("ma5") > pl.col("ma10")) &
                (pl.col("ma10") > pl.col("ma20")) &
                (pl.col("ma20") > pl.col("ma60")) &
                (pl.col("ma60") > pl.col("ma120")) &
                (pl.col("ma120") > pl.col("ma240"))
            ).alias("ma_alignment")
        ])

        # 5. Momentum 지표 연산 (RSI14, ROC20)
        # RSI14 연산
        pl_df = pl_df.with_columns([
            (pl.col("close") - pl.col("prev_close")).alias("price_diff")
        ])
        pl_df = pl_df.with_columns([
            pl.when(pl.col("price_diff") > 0).then(pl.col("price_diff")).otherwise(0.0).alias("gain"),
            pl.when(pl.col("price_diff") < 0).then(-pl.col("price_diff")).otherwise(0.0).alias("loss")
        ])
        pl_df = pl_df.with_columns([
            pl.col("gain").rolling_mean(window_size=14).over("ticker").alias("avg_gain"),
            pl.col("loss").rolling_mean(window_size=14).over("ticker").alias("avg_loss")
        ])
        pl_df = pl_df.with_columns([
            (pl.col("avg_gain") / pl.when(pl.col("avg_loss") > 0).then(pl.col("avg_loss")).otherwise(1e-10)).alias("rs")
        ]).with_columns([
            (100 - (100 / (1 + pl.col("rs")))).alias("rsi14")
        ])
        
        # ROC20
        pl_df = pl_df.with_columns([
            ((pl.col("close") / pl.col("close").shift(20).over("ticker") - 1) * 100).alias("roc20")
        ])

        # 6. Volume 지표 연산 (Volume Dryup, Volume Ratio)
        pl_df = pl_df.with_columns([
            (pl.col("volume") / pl.when(pl.col("avg_volume20") > 0).then(pl.col("avg_volume20")).otherwise(1.0) * 100).alias("volume_ratio"),
            (pl.col("volume") < pl.col("avg_volume50") * 0.5).alias("volume_dryup")
        ])

        # 7. IBD Style Relative Strength (RS Score) 연산 (과거 3개월, 6개월, 12개월 가중치 부여)
        pl_df = pl_df.with_columns([
            pl.col("close").shift(63).over("ticker").alias("close_3m"),
            pl.col("close").shift(126).over("ticker").alias("close_6m"),
            pl.col("close").shift(252).over("ticker").alias("close_12m")
        ])
        # Null-robust relative strength raw calculation
        pl_df = pl_df.with_columns([
            (pl.col("close") / pl.col("close_3m") - 1).alias("ret_3m"),
            (pl.col("close") / pl.col("close_6m") - 1).alias("ret_6m"),
            (pl.col("close") / pl.col("close_12m") - 1).alias("ret_12m")
        ])
        pl_df = pl_df.with_columns([
            pl.col("ret_12m").fill_null(pl.col("ret_6m")).fill_null(pl.col("ret_3m")).alias("ret_12m_clean"),
            pl.col("ret_6m").fill_null(pl.col("ret_3m")).alias("ret_6m_clean"),
            pl.col("ret_3m").fill_null(0.0).alias("ret_3m_clean")
        ])
        pl_df = pl_df.with_columns([
            (
                (pl.col("ret_3m_clean") * 0.4) +
                (pl.col("ret_6m_clean") * 0.2) +
                (pl.col("ret_12m_clean") * 0.4)
            ).alias("rs_raw_score")
        ])
        
        # 전체 시장 대비 일자별 RS raw_score 백분위(1~99) 랭킹 부여
        pl_df = pl_df.with_columns([
            pl.col("rs_raw_score").fill_null(0.0).alias("rs_raw_clean")
        ]).with_columns([
            (pl.col("rs_raw_clean").rank().over("trade_date") / pl.col("ticker").count().over("trade_date") * 99).alias("rs_score")
        ])

        # 8. 52주 신고가/신저가 대비 이격 계산
        pl_df = pl_df.with_columns([
            pl.col("close").rolling_min(window_size=252).over("ticker").alias("low52"),
            pl.col("close").rolling_max(window_size=252).over("ticker").alias("high52")
        ])

        # 9. Minervini Trend Template 조건 검증 & Stage 2 판단
        # 조건 리스트:
        # c1: Close > MA150 and Close > MA200
        # c2: MA150 > MA200
        # c3: MA200 is trending up (current MA200 > 20 days ago MA200)
        # c4: MA50 > MA150 and MA50 > MA200
        # c5: Close > MA50
        # c6: Close is at least 30% above 52-week low (Close > low52 * 1.3)
        # c7: Close is within 25% of 52-week high (Close > high52 * 0.75)
        # c8: RS Score >= 70
        pl_df = pl_df.with_columns([
            pl.col("ma200").shift(20).over("ticker").alias("ma200_20d_ago")
        ]).with_columns([
            pl.when(pl.col("close") > pl.col("ma150")).then(1).otherwise(0).alias("c1_a"),
            pl.when(pl.col("close") > pl.col("ma200")).then(1).otherwise(0).alias("c1_b"),
            pl.when(pl.col("ma150") > pl.col("ma200")).then(1).otherwise(0).alias("c2"),
            pl.when(pl.col("ma200") > pl.col("ma200_20d_ago")).then(1).otherwise(0).alias("c3"),
            pl.when(pl.col("ma50") > pl.col("ma150")).then(1).otherwise(0).alias("c4_a"),
            pl.when(pl.col("ma50") > pl.col("ma200")).then(1).otherwise(0).alias("c4_b"),
            pl.when(pl.col("close") > pl.col("ma50")).then(1).otherwise(0).alias("c5"),
            pl.when(pl.col("close") > pl.col("low52") * 1.30).then(1).otherwise(0).alias("c6"),
            pl.when(pl.col("close") > pl.col("high52") * 0.75).then(1).otherwise(0).alias("c7"),
            pl.when(pl.col("rs_score") >= 70).then(1).otherwise(0).alias("c8")
        ])
        
        # 총 맞춤 조건 수 (0 ~ 10 점)
        pl_df = pl_df.with_columns([
            (
                pl.col("c1_a") + pl.col("c1_b") + pl.col("c2") + pl.col("c3") + 
                pl.col("c4_a") + pl.col("c4_b") + pl.col("c5") + pl.col("c6") + 
                pl.col("c7") + pl.col("c8")
            ).alias("minervini_conditions_count")
        ])
        
        # 모든 조건(10개 항목 가중) 충족 시 Stage 2 돌입으로 판별
        pl_df = pl_df.with_columns([
            pl.when(pl.col("minervini_conditions_count") == 10).then(2).otherwise(1).alias("trend_stage"),
            pl.col("minervini_conditions_count").cast(pl.Float64).alias("trend_score")
        ])

        # 10. VCP (Volatility Contraction Pattern) 수축 상태 분석
        # 50일, 20일, 10일 가격 변동폭(High-Low Spread)을 계산
        pl_df = pl_df.with_columns([
            ((pl.col("high").rolling_max(window_size=50).over("ticker") - pl.col("low").rolling_min(window_size=50).over("ticker")) / pl.col("close") * 100).alias("vol_50d"),
            ((pl.col("high").rolling_max(window_size=20).over("ticker") - pl.col("low").rolling_min(window_size=20).over("ticker")) / pl.col("close") * 100).alias("vol_20d"),
            ((pl.col("high").rolling_max(window_size=10).over("ticker") - pl.col("low").rolling_min(window_size=10).over("ticker")) / pl.col("close") * 100).alias("vol_10d")
        ])
        
        # 변동폭 수축 조건: vol_50d > vol_20d > vol_10d 이며 최종 수축(vol_10d)이 8% 미만인 상태
        pl_df = pl_df.with_columns([
            (
                (pl.col("vol_50d") > pl.col("vol_20d")) &
                (pl.col("vol_20d") > pl.col("vol_10d")) &
                (pl.col("vol_10d") < 8.0)
            ).alias("vcp_detected")
        ])
        
        pl_df = pl_df.with_columns([
            pl.when(pl.col("vcp_detected"))
            .then(
                pl.when(pl.col("vol_10d") < 4.0).then(3).otherwise(2) # 4% 이하 초극수축 시 3차 수축 판별
            ).otherwise(0).alias("vcp_count"),
            
            pl.when(pl.col("vcp_detected")).then(pl.col("vol_10d")).otherwise(None).alias("vcp_depth"),
            pl.when(pl.col("vcp_detected")).then(50).otherwise(None).alias("vcp_duration"),
            pl.col("high52").alias("pivot_price"),
            pl.when(pl.col("vcp_detected")).then(100.0 - pl.col("vol_10d")).otherwise(0.0).alias("vcp_score")
        ])

        # 11. Pandas 변환
        result_df = pl_df.to_pandas()

        # 12. 메타데이터(시가총액 등) 및 재무 데이터 결합
        if df_metadata is not None and not df_metadata.empty:
            # metadata 에는 ticker, company_name, market, sector, industry, listing_date, is_active 등 존재
            # 시가총액은 daily_ohlcv의 close * metadata 또는 snapshot 정보로부터 병합 가능.
            # 여기서는 metadata 및 fundamentals 정보를 ticker 단위로 병합해줍니다.
            result_df = result_df.merge(
                df_metadata[["ticker", "sector", "industry"]], 
                on="ticker", 
                how="left"
            )
            
        if df_fundamentals is not None and not df_fundamentals.empty:
            # fundamentals 에는 ticker, revenue, operating_income, net_income, roe_ratio 등 존재
            # 최신 연간 재무 스코어를 ticker 단위로 merge
            merge_cols = ["ticker", "revenue", "operating_income", "roe_ratio"]
            if "market_cap" in df_fundamentals.columns:
                merge_cols.append("market_cap")
            result_df = result_df.merge(
                df_fundamentals[merge_cols],
                on="ticker",
                how="left"
            )
        else:
            result_df["revenue"] = np.nan
            result_df["operating_income"] = np.nan
            result_df["roe_ratio"] = np.nan
            result_df["market_cap"] = np.nan

        # 스키마 매핑 정리
        result_df = result_df.rename(columns={
            "close": "close_price"
        })
        
        # change_pct 계산 (Change 컬럼이 없을 경우 prev_close 대비 등락률 직접 산출)
        if "Change" in result_df.columns:
            result_df["change_pct"] = result_df["Change"].fillna(0.0) * 100
        else:
            prev = result_df["prev_close"].replace(0, np.nan)
            result_df["change_pct"] = (((result_df["close_price"] - prev) / prev) * 100.0).fillna(0.0)
        result_df["prev_close"] = result_df["prev_close"].fillna(result_df["close_price"])

        # 투자자 수급 비율(기관/외국인 순매수량 / 거래량) 병합
        if df_investor_flow is not None and not df_investor_flow.empty:
            flow_sub = df_investor_flow[["ticker", "trade_date", "institution_buy", "foreign_buy"]].copy()
            flow_sub["trade_date"] = pd.to_datetime(flow_sub["trade_date"]).dt.date
            result_df["trade_date_key"] = pd.to_datetime(result_df["trade_date"]).dt.date
            result_df = result_df.merge(
                flow_sub,
                left_on=["ticker", "trade_date_key"],
                right_on=["ticker", "trade_date"],
                how="left",
                suffixes=("", "_flow"),
            )
            if "trade_date_flow" in result_df.columns:
                result_df = result_df.drop(columns=["trade_date_flow"])
            result_df = result_df.drop(columns=["trade_date_key"])
            vol_safe = result_df["volume"].replace(0, np.nan)
            result_df["institution_buy_ratio"] = (result_df["institution_buy"] / vol_safe).clip(-1.0, 1.0)
            result_df["foreign_buy_ratio"] = (result_df["foreign_buy"] / vol_safe).clip(-1.0, 1.0)
        else:
            result_df["institution_buy_ratio"] = np.nan
            result_df["foreign_buy_ratio"] = np.nan
        
        # 불필요 중간 열 제거 및 저장 필드 구성
        final_cols = [
            "ticker", "trade_date", "close_price", "prev_close", "change_pct", "market_cap",
            "ma5", "ma10", "ma20", "ma50", "ma60", "ma120", "ma150", "ma200", "ma240", "trend_score", "trend_stage", "ma_alignment",
            "rs_score", "rsi14", "roc20", "volume", "avg_volume20", "volume_ratio", "volume_dryup",
            "atr14", "atr_pct", "institution_buy_ratio", "foreign_buy_ratio",
            "vcp_score", "vcp_count", "vcp_depth", "vcp_duration", "pivot_price"
        ]
        
        # 만약 재무 데이터가 머지되어 존재한다면 필드 추가
        if "revenue" in result_df.columns:
            final_cols.extend(["revenue", "operating_income", "roe_ratio"])
        if "market_cap" in result_df.columns and "market_cap" not in final_cols:
            final_cols.append("market_cap")
            
        # 데이터프레임 필터링
        result_df = result_df[[c for c in final_cols if c in result_df.columns]].copy()
        
        return result_df
