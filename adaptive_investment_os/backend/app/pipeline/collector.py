import os
import io
import time
import random
import requests
import pandas as pd
import FinanceDataReader as fdr
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional
from app.config import DART_API_KEY, RSS_FEEDS

class Collector:
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        }

    def fetch_stock_metadata(self) -> pd.DataFrame:
        """
        FinanceDataReader를 이용하여 KOSPI 및 KOSDAQ에 상장된 전 종목 리스트를 가져옵니다.
        """
        print("🚀 [Collector] FDR StockListing('KRX-DESC') 호출 중...")
        try:
            df = fdr.StockListing("KRX-DESC")
            if df.empty:
                raise ValueError("FDR StockListing returned an empty DataFrame.")
            
            # 필수 컬럼 가공 및 필터링
            df['Code'] = df['Code'].astype(str).str.zfill(6)
            df = df.rename(columns={
                "Code": "ticker",
                "Name": "company_name",
                "Market": "market",
                "Sector": "sector",
                "Industry": "industry"
            })
            
            # KOSPI, KOSDAQ 종목만 필터링
            df = df[df["market"].isin(["KOSPI", "KOSDAQ"])].copy()
            df["is_active"] = True
            
            # ListingDate 컬럼 파싱
            if "ListingDate" in df.columns:
                df["listing_date"] = pd.to_datetime(df["ListingDate"]).dt.date
            else:
                df["listing_date"] = None
                
            columns_to_keep = ["ticker", "company_name", "market", "sector", "industry", "listing_date", "is_active"]
            return df[columns_to_keep]
        except Exception as e:
            print(f"❌ [Collector] Stock Listing 수집 실패: {e}")
            # 최소한의 기본 종목 리스트 반환 (삼성전자, SK하이닉스)
            return pd.DataFrame([
                {
                    "ticker": "005930",
                    "company_name": "삼성전자",
                    "market": "KOSPI",
                    "sector": "반도체 및 전자부품",
                    "industry": "반도체 제조",
                    "listing_date": datetime(1975, 6, 11).date(),
                    "is_active": True
                },
                {
                    "ticker": "000660",
                    "company_name": "SK하이닉스",
                    "market": "KOSPI",
                    "sector": "반도체 및 전자부품",
                    "industry": "반도체 제조",
                    "listing_date": datetime(1996, 12, 26).date(),
                    "is_active": True
                }
            ])

    def fetch_single_ohlcv(self, ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
        """
        개별 종목의 OHLCV 주가 데이터를 FinanceDataReader를 통해 수집합니다.
        """
        try:
            df = fdr.DataReader(ticker, start_date, end_date)
            if df.empty:
                return pd.DataFrame()
            
            df = df.reset_index()
            # columns: Date, Open, High, Low, Close, Volume, Change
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
            df["value"] = (df["close"] * df["volume"]).astype(int) # 대략적인 거래대금 산출
            
            return df[["ticker", "trade_date", "open", "high", "low", "close", "volume", "value"]]
        except Exception as e:
            return pd.DataFrame()

    def fetch_ohlcv_batch(self, tickers: list, start_date: str, end_date: str, max_workers: int = 15) -> pd.DataFrame:
        """
        여러 종목의 OHLCV 주가 데이터를 ThreadPoolExecutor를 사용해 병렬 수집합니다.
        """
        print(f"🚀 [Collector] {len(tickers)}개 종목의 주가 병렬 수집 중 ({start_date} ~ {end_date})...")
        dfs = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(self.fetch_single_ohlcv, ticker, start_date, end_date): ticker for ticker in tickers}
            for future in as_completed(futures):
                ticker = futures[future]
                try:
                    df = future.result(timeout=10)
                    if not df.empty:
                        dfs.append(df)
                except Exception as e:
                    print(f"⚠️ [Collector] {ticker} 주가 수집 실패/타임아웃: {e}")
                    
        if dfs:
            return pd.concat(dfs, ignore_index=True)
        return pd.DataFrame()

    @staticmethod
    def _parse_signed_int(val) -> int:
        """Parse Naver signed integer strings like '+4,051,865' or '-2,299,994'."""
        if val is None:
            return 0
        s = str(val).strip().replace(",", "").replace("+", "")
        if not s or s in ("-", "N/A", "NaN", "nan"):
            return 0
        try:
            return int(float(s))
        except (ValueError, TypeError):
            return 0

    @staticmethod
    def _parse_ratio_float(val) -> Optional[float]:
        """Parse percentage strings like '45.86%' into float."""
        if val is None:
            return None
        s = str(val).strip().replace("%", "").replace(",", "")
        if not s or s in ("-", "N/A", "NaN", "nan"):
            return None
        try:
            return round(float(s), 2)
        except (ValueError, TypeError):
            return None

    def fetch_investor_flow(self, ticker: str, start_date: str, end_date: str, max_pages: int = 12) -> pd.DataFrame:
        """
        네이버 모바일 증권 trend API를 사용하여 특정 종목의 일별 투자자 수급(기관, 외국인, 개인 순매수량 및 외인 보유비중)을 수집합니다.
        주의: Naver trend API는 page 파라미터 대신 bizdate 커서를 과거로 이동시켜 페이지네이션합니다.
        실패 시 가짜 0값 행을 생성하지 않고 빈 DataFrame을 반환합니다.
        """
        cols = ["ticker", "trade_date", "institution_buy", "foreign_buy", "individual_buy", "foreign_hold_ratio"]
        try:
            start_dt = datetime.strptime(str(start_date)[:10], "%Y-%m-%d").date()
            end_dt = datetime.strptime(str(end_date)[:10], "%Y-%m-%d").date()
        except ValueError:
            return pd.DataFrame(columns=cols)

        if start_dt > end_dt:
            return pd.DataFrame(columns=cols)

        url = f"https://m.stock.naver.com/api/stock/{ticker}/trend"
        headers = {
            **self.headers,
            "Accept": "application/json",
            "Referer": f"https://m.stock.naver.com/domestic/stock/{ticker}/total",
        }
        cursor_bizdate = end_dt.strftime("%Y%m%d")
        collected = {}
        prev_oldest_date = None

        try:
            for _ in range(max_pages):
                res = requests.get(
                    url,
                    params={"pageSize": 60, "bizdate": cursor_bizdate},
                    headers=headers,
                    timeout=6,
                )
                if res.status_code != 200:
                    print(f"⚠️ [Collector] {ticker} 수급 API HTTP {res.status_code}")
                    break

                payload = res.json()
                if not isinstance(payload, list) or not payload:
                    break

                oldest_in_batch = None
                added_count = 0
                for item in payload:
                    bd = str(item.get("bizdate", "")).strip()
                    if len(bd) != 8:
                        continue
                    try:
                        t_date = datetime.strptime(bd, "%Y%m%d").date()
                    except ValueError:
                        continue

                    if oldest_in_batch is None or t_date < oldest_in_batch:
                        oldest_in_batch = t_date

                    if start_dt <= t_date <= end_dt and t_date not in collected:
                        collected[t_date] = {
                            "ticker": ticker,
                            "trade_date": t_date,
                            "institution_buy": self._parse_signed_int(item.get("organPureBuyQuant")),
                            "foreign_buy": self._parse_signed_int(item.get("foreignerPureBuyQuant")),
                            "individual_buy": self._parse_signed_int(item.get("individualPureBuyQuant")),
                            "foreign_hold_ratio": self._parse_ratio_float(item.get("foreignerHoldRatio")),
                        }
                        added_count += 1

                if oldest_in_batch is None or oldest_in_batch <= start_dt:
                    break
                if prev_oldest_date is not None and oldest_in_batch >= prev_oldest_date:
                    break
                if added_count == 0 and oldest_in_batch > end_dt:
                    # Still moving backward toward end_dt; allow cursor shift
                    pass
                elif added_count == 0 and oldest_in_batch <= start_dt:
                    break

                prev_oldest_date = oldest_in_batch
                cursor_bizdate = (oldest_in_batch - timedelta(days=1)).strftime("%Y%m%d")

            if not collected:
                return pd.DataFrame(columns=cols)

            df = pd.DataFrame(list(collected.values()))
            df = df.sort_values("trade_date").reset_index(drop=True)
            return df[cols]
        except Exception as e:
            print(f"⚠️ [Collector] {ticker} 투자자 수급 수집 실패: {e}")
            return pd.DataFrame(columns=cols)

    def _get_empty_flow_df(self, ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
        """[Deprecated] 빈 수급 DataFrame 스키마 반환 (가짜 0행 미생성)"""
        return pd.DataFrame(
            columns=["ticker", "trade_date", "institution_buy", "foreign_buy", "individual_buy", "foreign_hold_ratio"]
        )

    def fetch_investor_flow_batch(self, tickers: list, start_date: str, end_date: str, max_workers: int = 10) -> pd.DataFrame:
        """
        여러 종목의 투자동향 데이터를 병렬 수집합니다.
        """
        print(f"🚀 [Collector] {len(tickers)}개 종목의 투자자 수급 데이터 수집 중...")
        dfs = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(self.fetch_investor_flow, ticker, start_date, end_date): ticker for ticker in tickers}
            for future in as_completed(futures):
                ticker = futures[future]
                try:
                    df = future.result(timeout=15)
                    if not df.empty:
                        dfs.append(df)
                except Exception as e:
                    print(f"⚠️ [Collector] {ticker} 수급 배치 실패: {e}")
        if dfs:
            return pd.concat(dfs, ignore_index=True)
        return pd.DataFrame()

    def fetch_news_rss(self) -> list:
        """
        네이버 경제 및 구글 뉴스 RSS 피드를 파싱하여 주요 시황 뉴스 헤드라인 목록을 수집합니다.
        """
        news_items = []
        for name, url in RSS_FEEDS.items():
            print(f"🚀 [Collector] RSS 피드 파싱 중: {name} ({url})")
            try:
                res = requests.get(url, headers=self.headers, timeout=8)
                if res.status_code != 200:
                    continue
                
                root = ET.fromstring(res.content)
                for item in root.findall(".//item"):
                    title = item.find("title").text if item.find("title") is not None else ""
                    link = item.find("link").text if item.find("link") is not None else ""
                    pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""
                    desc = item.find("description").text if item.find("description") is not None else ""
                    
                    if desc:
                        desc = BeautifulSoup(desc, "html.parser").get_text()
                        
                    news_items.append({
                        "source": name,
                        "title": title.strip(),
                        "link": link.strip(),
                        "published_at": pub_date,
                        "description": desc.strip() if desc else ""
                    })
            except Exception as e:
                print(f"⚠️ [Collector] RSS 피드 수집 실패 ({name}): {e}")
                
        return news_items

    def fetch_dart_disclosures(self, ticker: str, start_date: str) -> list:
        """
        Open DART API를 이용하여 특정 종목의 최근 공시 목록을 가져옵니다.
        인증키가 없거나 API 호출 실패 시 빈 리스트를 반환합니다.
        """
        if not DART_API_KEY:
            return []
            
        bgn_de = start_date.replace("-", "")
        end_de = datetime.now().strftime("%Y%m%d")
        
        url = "https://opendart.fss.or.kr/api/list.json"
        params = {
            "crtfc_key": DART_API_KEY,
            "corp_code": "",
            "bgn_de": bgn_de,
            "end_de": end_de,
            "page_no": 1,
            "page_count": 10,
            "stock_code": ticker
        }
        
        try:
            res = requests.get(url, params=params, timeout=5)
            if res.status_code == 200:
                data = res.json()
                if data.get("status") == "000":
                    return data.get("list", [])
        except Exception as e:
            print(f"⚠️ [Collector] DART 공시 수집 에러 ({ticker}): {e}")
            
        return []

    def fetch_naver_fundamentals(self, ticker: str) -> dict:
        """
        네이버 증권 종목 상세 페이지를 파싱하여 주요 재무 데이터(매출액, 영업이익, 당기순이익, ROE, PER, PBR) 및 시가총액을 크롤링합니다.
        """
        # 요청 분산을 위해 각 스레드별로 아주 짧은 임의 지연 추가
        time.sleep(random.uniform(0.05, 0.15))
        url = f"https://finance.naver.com/item/main.naver?code={ticker}"
        
        try:
            res = requests.get(url, headers=self.headers, timeout=5)
            if res.status_code != 200:
                return {}
            
            tables = pd.read_html(io.StringIO(res.text), encoding='euc-kr')
        except Exception:
            return {}

        market_cap = None
        for t in tables:
            if not isinstance(t.columns, pd.MultiIndex) and t.shape[1] == 2:
                col0_vals = t.iloc[:, 0].astype(str).values
                if any("시가총액" in str(v) for v in col0_vals):
                    try:
                        for _, row in t.iterrows():
                            ind = str(row.iloc[0]).strip()
                            val = str(row.iloc[1]).strip()
                            if ind == "시가총액":
                                import re
                                val_clean = re.sub(r'\s+', '', val)
                                m_jo = re.search(r'([\d,]+)조', val_clean)
                                m_eok = re.search(r'([\d,]+)억', val_clean)
                                jo = int(m_jo.group(1).replace(',', '')) if m_jo else 0
                                eok = int(m_eok.group(1).replace(',', '')) if m_eok else 0
                                market_cap = jo * 1_0000_0000_0000 + eok * 1_0000_0000
                    except:
                        pass

        for t in tables:
            if isinstance(t.columns, pd.MultiIndex):
                col0_vals = t.iloc[:, 0].astype(str).values
                if any("매출액" in str(v) for v in col0_vals):
                    latest_annual_col = t.columns[4]
                    fallback_annual_col = t.columns[3]
                    
                    results = {
                        "ticker": ticker,
                        "year": latest_annual_col[1],
                        "market_cap": market_cap
                    }
                    has_data = False
                    
                    for _, row in t.iterrows():
                        indicator = str(row.iloc[0]).strip()
                        val = row[latest_annual_col]
                        
                        if pd.isna(val) or val == '-' or val == 'NaN' or str(val).strip() == '':
                            val = row[fallback_annual_col]
                            results["year"] = fallback_annual_col[1]
                            
                        if pd.isna(val) or val == '-':
                            val = None
                        else:
                            try:
                                val = float(str(val).replace(',', ''))
                            except:
                                val = None
                                
                        if "매출액" in indicator: results["revenue"] = val
                        elif "영업이익" in indicator: results["operating_income"] = val
                        elif "당기순이익" in indicator: results["net_income"] = val
                        elif "ROE" in indicator: results["roe_ratio"] = val
                        elif "부채비율" in indicator: results["debt_ratio"] = val
                        elif "PER" in indicator: results["per_ratio"] = val
                        elif "PBR" in indicator: results["pbr_ratio"] = val
                        
                        if val is not None:
                            has_data = True
                            
                    if has_data or market_cap is not None:
                        results["market_cap"] = market_cap
                        return results
                    break
        
        if market_cap is not None:
            return {"ticker": ticker, "market_cap": market_cap}
            
        return {}

    def fetch_fundamentals_batch(self, tickers: list, max_workers: int = 15) -> list:
        """
        여러 종목의 재무 데이터를 병렬 크롤링합니다. 차단 회피를 위해 랜덤 슬립이 포함됩니다.
        """
        print(f"🚀 [Collector] {len(tickers)}개 종목의 네이버 재무 데이터 크롤링 중...")
        results = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(self.fetch_naver_fundamentals, ticker): ticker for ticker in tickers}
            for future in as_completed(futures):
                ticker = futures[future]
                try:
                    res = future.result()
                    if res:
                        results.append(res)
                except Exception as e:
                    print(f"⚠️ [Collector] {ticker} 재무 수집 실패: {e}")
                
        return results
