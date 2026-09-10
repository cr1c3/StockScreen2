import requests
from bs4 import BeautifulSoup

ticker = "005930"
url = f"https://finance.naver.com/item/news_news.naver?code={ticker}"
headers = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
    'Referer': f'https://finance.naver.com/item/main.naver?code={ticker}'
}
res = requests.get(url, headers=headers)
soup = BeautifulSoup(res.text, 'html.parser')

table = soup.find('table', {'class': 'type5'})
if table:
    print("Table found!")
    for a in table.find_all('a'):
        print(a.text.strip(), a.get('href'))
else:
    print("Table class 'type5' not found.")
