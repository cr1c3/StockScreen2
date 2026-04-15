import FinanceDataReader as fdr
from pykrx import stock
import pandas as pd
import yfinance as yf
from datetime import datetime, timedelta
import os
import requests
from bs4 import BeautifulSoup

class DataManager:
    def __init__(self, data_dir="data/cache"):
        self.data_dir = data_dir
        if not os.path.exists(self.data_dir):
            os.makedirs(self.data_dir)
        self._latest_biz_day = None
        self._volume_fetch_fails = 0

    def get_latest_business_day(self):
        """실제 데이터가 존재하는 최신 영업일을 찾습니다. (미래 날짜 대응을 위해 탐색 범위 대폭 확대)"""
        if self._latest_biz_day: return self._latest_biz_day
        for i in range(15):
            target_date = (datetime.now() - timedelta(days=i)).strftime('%Y%m%d')
            try:
                tickers = stock.get_market_ticker_list(date=target_date, market="KOSPI")
                if tickers and len(tickers) > 500:
                    self._latest_biz_day = target_date
                    return target_date
            except:
                continue
        
        # PyKRX 완전히 고장났을 경우 폴백
        self._latest_biz_day = (datetime.now() - timedelta(days=1)).strftime('%Y%m%d')
        return self._latest_biz_day

    def get_market_snapshot(self):
        """전 종목의 현재가/거래량/시가총액 스냅샷을 가져옵니다."""
        target_date = self.get_latest_business_day()
        try:
            df_kospi = stock.get_market_ohlcv(target_date, market="KOSPI")
            df_kosdaq = stock.get_market_ohlcv(target_date, market="KOSDAQ")
            if df_kospi is None or df_kospi.empty: return None
            df_ohlcv = pd.concat([df_kospi, df_kosdaq])
            
            df_kospi_cap = stock.get_market_cap(target_date, market="KOSPI")
            df_kosdaq_cap = stock.get_market_cap(target_date, market="KOSDAQ")
            df_cap = pd.concat([df_kospi_cap, df_kosdaq_cap])
            
            df_total = df_ohlcv.join(df_cap[['시가총액']])
            return df_total
        except Exception as e:
            print(f"Snapshot error: {e}")
            return None

    def get_stock_list(self):
        """로컬에 저장된 전 종목 리스트(data/all_tickers_naver.csv)를 로드하고 Sector/Industry 정보를 결합합니다."""
        csv_path = "data/all_tickers_naver.csv"
        if os.path.exists(csv_path):
            try:
                df = pd.read_csv(csv_path)
                # Symbol 6자리 패딩 처리
                df['Symbol'] = df['Symbol'].astype(str).str.zfill(6)
                
                # fdr을 통해 섹터/산업 정보 추가
                try:
                    desc_df = fdr.StockListing('KRX-DESC')
                    if not desc_df.empty:
                        desc_df['Symbol'] = desc_df['Code'].astype(str).str.zfill(6)
                        desc_mapping = desc_df[['Symbol', 'Sector', 'Industry']]
                        df = df.merge(desc_mapping, on='Symbol', how='left')
                        df['Sector'] = df['Sector'].fillna("기타")
                        df['Industry'] = df['Industry'].fillna("기타")
                except Exception as e:
                    print(f"Sector info fetch error: {e}")
                    df['Sector'] = "알수없음"
                    df['Industry'] = "알수없음"
                    
                return df
            except Exception as e:
                print(f"CSV load error: {e}")
        
        # CSV가 없을 경우를 대비한 최소한의 폴백
        return pd.DataFrame([{"Symbol": "005930", "Name": "삼성전자", "Market": "KOSPI", "Sector": "알수없음", "Industry": "알수없음"}])

    def get_ohlcv(self, symbol, days=365, use_cache=True):
        """주가 데이터를 가져옵니다. (로컬 캐시 확인 -> yfinance 수집 -> 로컬 저장)"""
        cache_path = os.path.join(self.data_dir, f"{symbol}.csv")
        if use_cache and os.path.exists(cache_path):
            try:
                df = pd.read_csv(cache_path, index_col=0, parse_dates=True)
                if not df.empty and (datetime.now() - df.index[-1]).days < 1:
                    return df
            except:
                pass
        
        yf_symbol = f"{symbol}.KS" if symbol.isdigit() and len(symbol) == 6 else symbol
        try:
            df = yf.download(yf_symbol, period=f"{days}d", progress=False)
            if df.empty and ".KS" in yf_symbol:
                yf_symbol = f"{symbol}.KQ"
                df = yf.download(yf_symbol, period=f"{days}d", progress=False)
            if not df.empty:
                df.to_csv(cache_path)
                return df
        except Exception as e:
            print(f"yfinance error for {symbol}: {e}")
        return None

    def get_market_index(self, market='KOSPI', days=365):
        """지수 데이터를 yfinance를 통해 수집합니다."""
        symbols = {'KOSPI': '^KS11', 'KOSDAQ': '^KQ11', 'S&P500': '^GSPC', 'NASDAQ': '^IXIC', 'DOW': '^DJI', 'VIX': '^VIX'}
        yf_symbol = symbols.get(market.upper(), '^KS11')
        try:
            df = yf.download(yf_symbol, period=f"{days}d", progress=False)
            return df
        except Exception as e:
            print(f"Index fetching error ({market}): {e}")
            return None

    def get_trading_volume(self, symbol, days=5):
        """최근 수급 정보(외국인, 기관 순매수량)를 가져옵니다."""
        if self._volume_fetch_fails > 3:
            return False, False
            
        target_date = self.get_latest_business_day()
        start_date = (datetime.strptime(target_date, '%Y%m%d') - timedelta(days=days)).strftime('%Y%m%d')
        try:
            investor_df = stock.get_market_trading_volume_by_investor(start_date, target_date, symbol)
            is_foreign_buying, is_inst_buying = False, False
            if not investor_df.empty:
                total_net = investor_df.sum()
                if '외국인' in total_net and total_net['외국인'] > 0: is_foreign_buying = True
                if '기관합계' in total_net and total_net['기관합계'] > 0: is_inst_buying = True
            return is_foreign_buying, is_inst_buying
        except:
            self._volume_fetch_fails += 1
            return False, False

    def get_latest_news_headlines(self):
        """네이버 금융 주요 속보 헤드라인을 크롤링합니다."""
        url = "https://finance.naver.com/news/mainnews.naver"
        headers = {"User-Agent": "Mozilla/5.0"}
        try:
            res = requests.get(url, headers=headers, timeout=5)
            soup = BeautifulSoup(res.text, 'html.parser')
            news_list = soup.select(".newsList .articleSubject a")
            headlines = [news.text.strip() for news in news_list][:10]
            return " | ".join(headlines) if headlines else "뉴스 없음"
        except:
            return "뉴스 수집 실패"

if __name__ == "__main__":
    dm = DataManager()
    print(f"Valid Date: {dm.get_latest_business_day()}")
    samsung = dm.get_ohlcv('005930')
    if samsung is not None:
        print("Samsung Data Tail:")
        print(samsung.tail())
