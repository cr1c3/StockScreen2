from pykrx import stock
import pandas as pd
from datetime import datetime

def get_all_tickers():
    # 실제 데이터가 존재하는 과거의 평일 (2024년 6월 3일) 지정
    target_date = "20240603"
    print(f"[{target_date}] 기준 전 종목 리스트 수집 시도...")
    
    try:
        kospi = stock.get_market_ticker_list(target_date, market="KOSPI")
        kosdaq = stock.get_market_ticker_list(target_date, market="KOSDAQ")
        
        all_tickers = []
        for t in kospi:
            all_tickers.append({"Symbol": t, "Name": stock.get_market_ticker_name(t), "Market": "KOSPI"})
        for t in kosdaq:
            all_tickers.append({"Symbol": t, "Name": stock.get_market_ticker_name(t), "Market": "KOSDAQ"})
            
        df = pd.DataFrame(all_tickers)
        if not df.empty:
            df.to_csv("all_tickers.csv", index=False)
            print(f"성공! 총 {len(df)}개 종목 리스트가 all_tickers.csv에 저장되었습니다.")
            return True
    except Exception as e:
        print(f"에러 발생: {e}")
    return False

if __name__ == "__main__":
    get_all_tickers()
