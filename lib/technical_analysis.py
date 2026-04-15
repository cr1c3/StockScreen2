import pandas as pd
import numpy as np
from abc import ABC, abstractmethod

class BaseStrategy(ABC):
    @abstractmethod
    def check(self, df):
        """종목이 전략 조건에 부합하는지 확인하고 (True/False, 상세정보)를 반환합니다."""
        pass

class MinerviniStrategy(BaseStrategy):
    """마크 미너비니의 트렌드 템플릿 전략"""
    def check(self, df):
        if df is None or len(df) < 260:
            return False, {}

        try:
            # yfinance 데이터는 Close 컬럼을 사용
            # 간혹 MultiIndex로 들어오는 경우 대응
            if isinstance(df.columns, pd.MultiIndex):
                close = df['Close'].iloc[:, 0]
                low = df['Low'].iloc[:, 0]
                high = df['High'].iloc[:, 0]
            else:
                close = df['Close']
                low = df['Low']
                high = df['High']

            low_52w = close.tail(252).min()
            high_52w = close.tail(252).max()
            
            sma50 = close.rolling(window=50).mean()
            sma150 = close.rolling(window=150).mean()
            sma200 = close.rolling(window=200).mean()
            
            sma200_trend = sma200.iloc[-1] > sma200.iloc[-22]
            current_price = close.iloc[-1]
            
            conditions = {
                "1. 현재가 > 150일 & 200일 SMA": current_price > sma150.iloc[-1] and current_price > sma200.iloc[-1],
                "2. 150일 SMA > 200일 SMA": sma150.iloc[-1] > sma200.iloc[-1],
                "3. 200일 SMA 1개월 상승": sma200_trend,
                "4. 50일 SMA > 150일 & 200일 SMA": sma50.iloc[-1] > sma150.iloc[-1] and sma50.iloc[-1] > sma200.iloc[-1],
                "5. 현재가 > 50일 SMA": current_price > sma50.iloc[-1],
                "6. 현재가 > 52주 최저가 + 30%": current_price > (low_52w * 1.3),
                "7. 현재가 >= 52주 최고가 - 25%": current_price >= (high_52w * 0.75)
            }

            is_pattern = all(list(conditions.values()))
            return is_pattern, conditions
        except Exception as e:
            print(f"Minervini check error: {e}")
            return False, {}

class TechnicalAnalysis:
    def __init__(self, strategy: BaseStrategy = None):
        self.strategy = strategy or MinerviniStrategy()

    def set_strategy(self, strategy: BaseStrategy):
        self.strategy = strategy

    def calculate_rs_score(self, stock_df, market_df):
        """상대강도(RS) 점수 계산"""
        try:
            if stock_df is None or market_df is None: return 0
            
            # Close 컬럼 추출 (MultiIndex 대응)
            s_close = stock_df['Close'].iloc[:, 0] if isinstance(stock_df.columns, pd.MultiIndex) else stock_df['Close']
            m_close = market_df['Close'].iloc[:, 0] if isinstance(market_df.columns, pd.MultiIndex) else market_df['Close']

            def get_ret(series, months):
                days = months * 21
                if len(series) < days: return 0
                return (series.iloc[-1] / series.iloc[-days]) - 1

            s_perf = (0.4 * get_ret(s_close, 3)) + (0.2 * get_ret(s_close, 6)) + (0.2 * get_ret(s_close, 9)) + (0.2 * get_ret(s_close, 12))
            m_perf = (0.4 * get_ret(m_close, 3)) + (0.2 * get_ret(m_close, 6)) + (0.2 * get_ret(m_close, 9)) + (0.2 * get_ret(m_close, 12))

            return s_perf - m_perf
        except:
            return 0

    def detect_vcp(self, df):
        """변동성 수축 패턴(VCP) 탐지"""
        try:
            if df is None or len(df) < 20: return False, []
            
            high = df['High'].iloc[:, 0] if isinstance(df.columns, pd.MultiIndex) else df['High']
            low = df['Low'].iloc[:, 0] if isinstance(df.columns, pd.MultiIndex) else df['Low']
            
            recent_20_high = high.tail(20)
            recent_20_low = low.tail(20)
            volatilities = []
            
            for i in range(4):
                h = recent_20_high.iloc[i*5 : (i+1)*5].max()
                l = recent_20_low.iloc[i*5 : (i+1)*5].min()
                if l == 0: continue
                volatilities.append(((h - l) / l) * 100)
            
            if len(volatilities) == 4:
                past_avg = sum(volatilities[:3]) / 3
                current = volatilities[3]
                is_vcp = current < (past_avg * 0.7) and current < 10.0
                return is_vcp, volatilities
            return False, volatilities
        except:
            return False, []

if __name__ == "__main__":
    ta = TechnicalAnalysis(MinerviniStrategy())
    print("TechnicalAnalysis Strategy Pattern Initialized.")
