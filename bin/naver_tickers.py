import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
import sys

def get_naver_tickers(sosok=0): # sosok=0: KOSPI, sosok=1: KOSDAQ
    tickers = []
    # 첫 페이지를 읽어 마지막 페이지 번호 확인
    url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page=1"
    headers = {"User-Agent": "Mozilla/5.0"}
    res = requests.get(url, headers=headers)
    soup = BeautifulSoup(res.text, 'html.parser')
    
    # 마지막 페이지 번호 추출
    last_page_node = soup.select_one("td.pgRR a")
    if last_page_node:
        last_page = int(last_page_node['href'].split('page=')[-1])
    else:
        last_page = 1

    market_name = "KOSPI" if sosok == 0 else "KOSDAQ"
    print(f"{market_name} 수집 시작 (총 {last_page} 페이지)...")

    for page in range(1, last_page + 1):
        page_url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
        res = requests.get(page_url, headers=headers)
        soup = BeautifulSoup(res.text, 'html.parser')
        
        # 종목명과 링크(코드 포함) 추출
        items = soup.select("table.type_2 tbody tr")
        for item in items:
            name_node = item.select_one("a.tltle")
            if name_node:
                name = name_node.text.strip()
                code = name_node['href'].split('code=')[-1]
                tickers.append({"Symbol": code, "Name": name, "Market": market_name})
        
        sys.stdout.write(f"\r{market_name} 진행 중: {page}/{last_page} 페이지 완료")
        sys.stdout.flush()
        time.sleep(0.1)
    
    print(f"\n{market_name} 완료 (수집된 종목: {len(tickers)})")
    return tickers

def collect_all():
    print("네이버 금융으로부터 전 종목 리스트를 수집합니다...")
    kospi = get_naver_tickers(0)
    kosdaq = get_naver_tickers(1)
    
    all_df = pd.DataFrame(kospi + kosdaq)
    all_df.to_csv("data/all_tickers_naver.csv", index=False)
    print(f"저장 완료: data/all_tickers_naver.csv (총 {len(all_df)} 종목)")

if __name__ == "__main__":
    collect_all()
