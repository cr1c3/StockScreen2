import pandas as pd
import numpy as np

class Validator:
    def __init__(self):
        pass

    def validate_ohlcv(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        주가 시세(OHLCV) 데이터를 검증하고 이상치 교정 및 정합성을 점검합니다.
        """
        if df.empty:
            return df
            
        # 1. 필수 컬럼 및 정렬 확인
        df = df.copy()
        df = df.sort_values(by=["ticker", "trade_date"]).reset_index(drop=True)
        
        # 2. 가격 음수 혹은 결측치 값 확인 및 필터링
        initial_count = len(df)
        df = df[
            (df["open"] > 0) & 
            (df["high"] > 0) & 
            (df["low"] > 0) & 
            (df["close"] > 0)
        ].copy()
        
        filtered_count = initial_count - len(df)
        if filtered_count > 0:
            print(f"⚠️ [Validator] 음수 또는 결측 주가 데이터 {filtered_count}행이 제거되었습니다.")
            
        if df.empty:
            return df
            
        # 3. 고가/저가 논리적 모순 보정 (High >= Open/Close/Low, Low <= Open/Close/High)
        # 만약 고가가 Open, High, Low, Close 중 최댓값보다 작거나 저가가 최솟값보다 크다면 이를 보정해줍니다.
        df["max_val"] = df[["open", "high", "low", "close"]].max(axis=1)
        df["min_val"] = df[["open", "high", "low", "close"]].min(axis=1)
        
        logical_errors_high = (df["high"] < df["max_val"]).sum()
        logical_errors_low = (df["low"] > df["min_val"]).sum()
        
        if logical_errors_high > 0 or logical_errors_low > 0:
            # print(f"⚠️ [Validator] 고가/저가 정합성 오류 보정 중: 고가 오류 {logical_errors_high}건, 저가 오류 {logical_errors_low}건")
            df["high"] = df["max_val"]
            df["low"] = df["min_val"]
            
        df = df.drop(columns=["max_val", "min_val"])
        
        # 4. 등락률 이상점 체크 (하루 등락폭이 상한가/하한가 제한선인 30%를 극단적으로 초과하는 경우 경고 및 가공)
        # 이전 영업일 종가 대비 당일 종가 확인
        df["prev_close"] = df.groupby("ticker")["close"].shift(1)
        df["daily_change_pct"] = ((df["close"] - df["prev_close"]) / df["prev_close"] * 100).abs()
        
        # 30.5%를 초과하는 등락은 무상증자나 액면분할 등이 수정주가에 반영되지 않은 비정상 데이터일 가능성이 큼
        anomalies = df[df["daily_change_pct"] > 30.5]
        if not anomalies.empty:
            print(f"⚠️ [Validator] 한국 시장 가격제한폭(30%)을 초과하는 비정상 등락 {len(anomalies)}건 감지.")
            # 필요할 경우 경고를 출력하되, 데이터를 강제 수정하는 것보다는 
            # 분석 결과의 왜곡을 방지하기 위해 경고 처리 후 진행합니다.
            
        df = df.drop(columns=["prev_close", "daily_change_pct"])
        
        # 5. 거래량 음수 보정
        negative_vol = (df["volume"] < 0).sum()
        if negative_vol > 0:
            print(f"⚠️ [Validator] 음수 거래량 {negative_vol}건을 0으로 보정했습니다.")
            df.loc[df["volume"] < 0, "volume"] = 0
            df["value"] = (df["close"] * df["volume"]).astype(int)
            
        return df

    def interpolate_missing_dates(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        휴장일 등이 아닌 정상 거래일 중 특정 종목의 이빨 빠진 날짜(Missing gap)가 있을 경우,
        직전 가격 정보를 기준으로 FFill(Forward Fill)하여 데이터 무결성을 채워넣습니다.
        """
        if df.empty:
            return df
            
        df = df.copy()
        df["trade_date"] = pd.to_datetime(df["trade_date"])
        
        # 전체 영업일 기준 리스트 생성 (삼성전자 등 대형주의 거래일 목록을 기준으로 삼음)
        # 여기서는 df 전체에 등장하는 모든 고유 날짜를 기준력으로 삼습니다.
        all_trading_days = df["trade_date"].unique()
        all_trading_days = sorted(all_trading_days)
        
        tickers = df["ticker"].unique()
        completed_dfs = []
        
        for ticker in tickers:
            ticker_df = df[df["ticker"] == ticker].copy()
            ticker_df = ticker_df.set_index("trade_date")
            
            # 이 종목의 첫 거래일과 마지막 거래일 사이의 기준 영업일들만 재인덱싱
            min_date = ticker_df.index.min()
            max_date = ticker_df.index.max()
            expected_days = [d for d in all_trading_days if min_date <= d <= max_date]
            
            # 재인덱싱을 통해 빈 영업일 생성
            reindexed_df = ticker_df.reindex(expected_days)
            reindexed_df["ticker"] = ticker
            
            # 수치형 컬럼 FFill (가격은 직전 가격 계승, 거래량 및 거래대금은 0으로 설정)
            reindexed_df["close"] = reindexed_df["close"].ffill()
            reindexed_df["open"] = reindexed_df["open"].fillna(reindexed_df["close"])
            reindexed_df["high"] = reindexed_df["high"].fillna(reindexed_df["close"])
            reindexed_df["low"] = reindexed_df["low"].fillna(reindexed_df["close"])
            reindexed_df["volume"] = reindexed_df["volume"].fillna(0).astype(int)
            reindexed_df["value"] = reindexed_df["value"].fillna(0).astype(int)
            
            completed_dfs.append(reindexed_df.reset_index())
            
        result_df = pd.concat(completed_dfs, ignore_index=True)
        result_df["trade_date"] = result_df["trade_date"].dt.date
        return result_df
