import requests
from bs4 import BeautifulSoup

ticker = "005930"
url = f"https://finance.naver.com/item/news_news.naver?code={ticker}"
headers = {'User-Agent': 'Mozilla/5.0'}
res = requests.get(url, headers=headers)
soup = BeautifulSoup(res.text, 'html.parser')

print("Classes or tables found:")
for t in soup.find_all('table'):
    print(t.get('class'))

print("\nPrinting first 500 characters of text:")
print(soup.text[:500])
