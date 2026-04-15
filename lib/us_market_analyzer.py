from lib.data_manager import DataManager
import pandas as pd
import numpy as np

class USMarketAnalyzer:
    def __init__(self):
        self.dm = DataManager()

    def analyze_global_sentiment(self):
        """
        미국 3대 지수와 VIX를 분석하여 글로벌 투자 심리 점수를 산출합니다.
        """
        indices = ['S&P500', 'NASDAQ', 'DOW', 'VIX']
        results = {}
        
        for idx in indices:
            df = self.dm.get_market_index(idx, days=60)
            if df is not None and len(df) > 20:
                try:
                    # yfinance 데이터 구조 대응 (Close 컬럼 추출)
                    close_series = df['Close']
                    if isinstance(close_series, pd.DataFrame):
                        close_series = close_series.iloc[:, 0]
                    
                    current = float(close_series.iloc[-1])
                    prev_5d = float(close_series.iloc[-5])
                    change = (current - prev_5d) / prev_5d
                    
                    # 20일 이동평균선
                    sma20 = float(close_series.rolling(window=20).mean().iloc[-1])
                    above_sma20 = current > sma20
                    
                    results[idx] = {
                        'change_5d': change,
                        'above_sma20': above_sma20,
                        'current': current
                    }
                except Exception as e:
                    print(f"Error analyzing {idx}: {e}")

        if not results:
            return 5, "글로벌 데이터 수집 실패"

        # 점수 산출 로직
        score = 5.0
        
        # S&P500, NASDAQ 가중치 (1% 변동당 1점)
        sp500_chg = results.get('S&P500', {}).get('change_5d', 0)
        nasdaq_chg = results.get('NASDAQ', {}).get('change_5d', 0)
        score += (sp500_chg + nasdaq_chg) / 2 * 100
        
        # VIX는 반대로 작용
        vix_info = results.get('VIX', {})
        if vix_info:
            vix_val = vix_info.get('current', 20)
            if vix_val < 15: score += 1.0
            elif vix_val > 25: score -= 2.0
        
        # S&P500 이평선 정배열 여부
        if results.get('S&P500', {}).get('above_sma20'):
            score += 1.0
        
        final_score = min(max(round(score, 1), 1), 10)
        status = "낙관" if final_score > 7 else ("공포" if final_score < 4 else "중립")
        
        msg = f"미국 시장 {status} 단계 (Score: {final_score})"
        if 'S&P500' in results:
            msg += f" | S&P500 주간: {results['S&P500']['change_5d']*100:.1f}%"
            
        return final_score, msg

if __name__ == "__main__":
    analyzer = USMarketAnalyzer()
    score, msg = analyzer.analyze_global_sentiment()
    print(f"Global Sentiment: {score}, {msg}")
