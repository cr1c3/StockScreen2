import sys

files = [
    ("README.md", "DART OpenAPI를 활용해 지난 3개년의 매출액, 영업이익, 당기순이익 추출.", "네이버 증권을 활용해 매출액, 영업이익, 당기순이익, ROE, 부채비율, PER, PBR 자동 크롤링."),
    ("README.md", "dart_fundamentals.parquet", "naver_fundamentals.parquet"),
    ("README.md", "최근 3개 사업년도 주요 재무제표 요약", "최신 연간 재무제표 및 가치투자 지표 요약본"),
    ("requirements.txt", "opendartreader", "# opendartreader"),
    (".env.example", "DART_API_KEY", "# DART_API_KEY (No longer needed)"),
]

for fn, old, new in files:
    with open(fn, 'r') as f:
        content = f.read()
    
    if old in content:
        content = content.replace(old, new)
        with open(fn, 'w') as f:
            f.write(content)
        print(f"Updated {fn}")
    else:
        print(f"NOT FOUND in {fn}: {old}")
