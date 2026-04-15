# StockScreen Data Pipeline (CollectingData)

이 디렉토리는 향후 강력한 주식 로직 서비스 확장을 위한 3년 단위 시장 데이터 및 재무 데이터를 수집/관리하는 독립형 파이프라인 모듈입니다.

## 기능 (Features)
1. **섹터 및 테마 수집**: 한국거래소 KOSPI, KOSDAQ 전 종목의 섹터 및 기본 정보 맵핑.
2. **최근 3년 주가 및 시장 지표**: 매 영업일별 가격, 거래량 등 장내 데이터(OHLCV) 벌크 다운로드 및 `Parquet` 포맷 고속 압축 저장.
3. **핵심 재무제표 수집**: 네이버 증권을 활용해 매출액, 영업이익, 당기순이익, ROE, 부채비율, PER, PBR 자동 크롤링. (향후 Multi-Factor 모델 검증에 활용 가능)

## 데이터 구조 (Output)
수집된 데이터들은 `./data` 경로 하위에 저장됩니다. 기본적으로 Polars 엔진에서 가장 효율적인 읽기/쓰기가 가능한 `.parquet` 형태로 기록됩니다.
* `data/krx_sectors.parquet` - 종목-섹터 매핑 사전
* `data/krx_market_3years.parquet` - 방대한 3년 치 OHLCV 일별 시계열 데이터
* `data/naver_fundamentals.parquet` - 최신 연간 재무제표 및 가치투자 지표 요약본

## 환경 설정 및 빌드 (Setup)
1. Python 가상 환경을 사용하거나, 필요한 라이브러리를 설치합니다.
```bash
pip install -r requirements.txt
```

2. `.env.example` 파일을 복사하여 `.env`로 이름을 바꿉니다. (과거 DART API 방식을 사용할 때 필요했으나 현재는 전면 네이버 자동 크롤링으로 대체되어 별도의 API 키 발급이 불필요해졌습니다.)

## 실행 방법 (Usage)

전체 수집 파이프라인(섹터 -> 가격 시세 -> 재무 데이터)을 일괄 실행하려면 아래 명령을 사용하세요.
```bash
python src/main.py
```
> **Notice**: 최초 실행 시 3년치(약 750영업일) 일별 시세를 모두 다운로드하므로 수 분이 소요될 수 있습니다.

테스트용 옵션 (최근 수일 데이터만 수집하여 파이프라인 정합성 검증)
```bash
python src/main.py --test
```
