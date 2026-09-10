import requests
from bs4 import BeautifulSoup
import re

ticker = "005930" # Samsung Electronics
url = f"https://finance.naver.com/item/news_news.naver?code={ticker}"
headers = {'User-Agent': 'Mozilla/5.0'}

res = requests.get(url, headers=headers)
soup = BeautifulSoup(res.text, 'html.parser')

print("Fetching news links...")
links = soup.find_all('a', href=re.compile(r'/item/news_read\.naver\?'))
for link in links[:10]:
    title = link.text.strip()
    href = link['href']
    print(f"Title: {title}")
    print(f"Link: https://finance.naver.com{href}")
    print("-" * 40)
