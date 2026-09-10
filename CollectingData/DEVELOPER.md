# StockScreen Next Gen: Developer Guide (v2.1)

본 문서는 StockScreen 시스템의 고성능 하이브리드 아키텍처 설계, Polars 벡터 연산 상세, 백테스트 엔진 구조, 그리고 API 엔드포인트 세부 명세를 다루는 개발자용 기술 명세서입니다.

---

## 1. 시스템 아키텍처 및 데이터 흐름

StockScreen Next Gen은 빠른 연산을 위해 데이터 수집과 전략 연산, 그리고 서빙 레이어를 유기적으로 분리하였습니다.

### 1) 모듈 구조도

```mermaid
graph TD
    subgraph Data Sources
        KRX[KRX API / pykrx]
        Naver[네이버 증권 크롤러]
        FDR[FinanceDataReader]
    end

    subgraph Data Pipeline
        sync_manager[sync_manager.py]
        market_fetcher[market_fetcher.py]
        fundamental_fetcher[fundamental_fetcher.py]
    end

    subgraph Storage (data/)
        parquet_market[krx_market_3years.parquet]
        parquet_sector[krx_sectors.parquet]
        parquet_fundamental[naver_fundamentals.parquet]
        strategy_json[strategy_results / *.json]
    end

    subgraph Execution Engines
        screener[screener.py]
        backtest_engine[backtest_engine.py]
        active_fund[active_fund_advanced.py]
    end

    subgraph Web Server
        web_app[web_app.py / FastAPI]
        Dashboard[Web Front / Templates & Static]
    end

    %% Data collection flow
    KRX --> sync_manager
    FDR --> sync_manager
    sync_manager --> market_fetcher
    Naver --> fundamental_fetcher
    
    market_fetcher --> parquet_market
    fundamental_fetcher --> parquet_fundamental
    sync_manager --> parquet_sector

    %% Calculation flow
    parquet_market & parquet_sector & parquet_fundamental --> screener
    parquet_market --> backtest_engine
    parquet_market --> active_fund

    %% Web server flow
    parquet_market & parquet_sector & parquet_fundamental --> web_app
    active_fund -.->|triggers via API| web_app
    strategy_json --> web_app
    web_app --> Dashboard
```

### 2) 핵심 관심사 분리 (SoC)
- **`lib/`**: 비즈니스 도메인과 서빙 프레임워크에 의존하지 않는 순수 수학/통계 연산 알고리즘 및 데이터 파일 로더를 관리합니다.
  - [data_manager.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/lib/data_manager.py): 로컬 DB 및 Parquet 데이터 파일을 통합 로딩하여 메모리 캐싱을 수행합니다.
  - [technical_analysis_fast.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/lib/technical_analysis_fast.py): Polars를 활용한 상대강도(RS), 지수이평(EMA), 변동성 수축(VCP)의 고속 벡터 계산을 담당합니다.
- **`src/`**: 어플리케이션 오케스트레이터 및 실행 진입점들의 모임입니다.
  - [web_app.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/web_app.py): 비동기 멀티스레드 기반의 FastAPI 백엔드 엔드포인트와 대시보드 웹 서빙을 제어합니다.
  - [active_fund_advanced.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/active_fund_advanced.py): 백테스트에 리스크 수축(VCP) 및 자금 규칙(1% Rule)을 대입하여 시뮬레이션하는 최종 액티브 펀드 엔진입니다.

---

## 2. 데이터 파이프라인 및 캐싱 전략

### 1) Parquet 데이터 스키마
Polars에서 디스크 I/O 병목을 줄이고 고속 연산을 달성하기 위해 모든 주가 및 재무 데이터를 `.parquet` 포맷으로 기록합니다.
- **`krx_market_3years.parquet`**: 약 260만 행의 3개년 KOSPI, KOSDAQ 종목 시계열.
  - `Date` (Datetime), `Ticker` (String), `Open` (Int64), `High` (Int64), `Low` (Int64), `Close` (Int64), `Volume` (Int64), `Amount` (Int64), `Change` (Float64)
- **`naver_fundamentals.parquet`**: 네이버 증권에서 스크래핑한 기업별 가치평가 및 성장 지표.
  - `Ticker` (String), `Revenue_Y` (Int64), `OpProfit_Y` (Int64), `NetIncome_Y` (Int64), `ROE` (Float64), `DebtRatio` (Float64), `PER` (Float64), `PBR` (Float64)

### 2) 스마트 갱신 및 Gap Filler 로직
1. **갱신 유무 판단**: `web_app.py` 구동 시 또는 스크리너 파이프라인 가동 시, Parquet에 저장된 마지막 시계열 날짜(`market_data_date`)를 오늘 날짜 및 최근 거래 영업일과 비교하여 실시간 수집 필요 여부를 자동으로 판단합니다.
2. **과거 영업일 Gap Filler**: `sync_manager.py` 실행 시 과거 영업일 목록 중 누락된 데이터 블록을 자동으로 찾아내고, `pykrx` 연동을 통해 해당 일자의 시세를 조회하여 Parquet 시계열 중간에 동적으로 채워 넣습니다.
3. **크롤링 지연 방어**: 네이버 및 KRX 직접 스크래핑 시 봇 차단을 사전에 예방하기 위해 API 호출 사이에 `time.sleep(random.uniform(0.3, 0.8))`의 불규칙한 딜레이를 부여합니다.

---

## 3. Polars 기반 고속 VCP 연산 설계

VCP(변동성 수축 패턴) 필터링은 260만 행 시계열 데이터에 이동평균선 정배열과 거래량 메마름(Dryness), 기간 대비 변동성 폭의 연속적인 수축을 판정해야 하므로 전통적인 Pandas `apply` 연산으로는 병목이 극심합니다. 본 시스템은 이를 Polars의 **LazyFrame** 및 **Expression**으로 완전 벡터화하여 처리합니다.

### 1) 이동평균선 정배열 벡터 연산
```python
# Polars Expression 기반 고속 MA 정배열 검사 예시
df = df.with_columns([
    pl.col("Close").rolling_mean(window_size=10).over("Ticker").alias("MA10"),
    pl.col("Close").rolling_mean(window_size=20).over("Ticker").alias("MA20"),
    pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("MA50"),
    pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA150"),
    pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA200"),
])

# 정배열 조건: Close > MA20 > MA50 > MA150 > MA200
# 52주 고가 근접 조건: Close >= (52주 고가 * 0.75)
vcp_template_filter = (
    (pl.col("Close") > pl.col("MA20")) &
    (pl.col("MA20") > pl.col("MA50")) &
    (pl.col("MA50") > pl.col("MA150")) &
    (pl.col("MA150") > pl.col("MA200")) &
    (pl.col("Close") >= pl.col("High").rolling_max(window_size=250).over("Ticker") * 0.75)
)
```

### 2) 수축 타이트니스(Tightness) 및 ATR 변동성 계산
- ATR(Average True Range)을 활용하여 주가의 변동폭 수준을 동적으로 계산합니다.
- 최근 N일간의 주가 등락률 표준편차와 거래량의 상대적 수준을 Polars의 `over("Ticker")` 윈도우 함수로 연산하여 최종 점수를 할당합니다.

---

## 4. API 엔드포인트 명세 (`web_app.py`)

FastAPI 서버는 프론트엔드 대시보드와의 통신을 위해 JSON 기반의 REST API 엔드포인트를 제공합니다.

### 1) `/api/status` (GET)
서버 구동 상태와 Parquet 데이터의 동기화 상태를 가져옵니다.
- **응답 예시**:
  ```json
  {
    "is_updating": false,
    "market_data_date": "2026-05-22",
    "strategy_date": "2026-05-22",
    "data_is_fresh": false,
    "strategy_is_fresh": false
  }
  ```

### 2) `/api/regime` (GET)
현재 검출된 종합 시장 국면 정보를 반환합니다.
- **응답 예시**:
  ```json
  {
    "regime": "BEAR",
    "strength": 97,
    "date": "2026-05-22",
    "advice": "하락 추세입니다. 현금 비중 확대를 강력 권장. 방어적 가치주 소량 운용. (최대 2종목, 포지션 50% 축소)",
    "max_positions": 2,
    "details": {
      "total_stocks": 2621,
      "breadth_pct": 47.7,
      "golden_cross_pct": 56.8,
      "median_return_20d": -8.23,
      "median_return_60d": -7.41,
      "median_volatility": 5.58,
      "new_high_ratio": 4.08,
      "p75_volatility": 7.49,
      "composite_score": -47
    }
  }
  ```

### 3) `/api/stock/{ticker}` (GET)
개별 종목의 실시간 데이터 요약 및 최근 20일간의 시세를 이용해 Gemini AI가 생성한 정성 분석 결과를 반환합니다.
- **응답 예시**:
  ```json
  {
    "ticker": "005930",
    "name": "삼성전자",
    "date": "2026-05-22",
    "metrics": {
      "종가": "292,500 원",
      "등락률": "-2.34%",
      "거래량": "18,194,628 주",
      "고가/저가": "300,500 / 292,000 원",
      "섹터 분류": "통신 및 방송 장비 제조업",
      "세부 산업": "반도체 제조(메모리) 제품 등",
      "매출액 (연간)": "5,231,547 억",
      "영업이익": "1,979,997 억",
      "당기순이익": "1,680,822 억",
      "ROE (자본이익률)": "33.0 %",
      "부채비율": "29.9 %",
      "PER (주가수익비율)": "7.34 x",
      "PBR (주가순자산비율)": "2.06 x"
    },
    "ai_analysis": "🚀 최근 20일간 강력한 수급과 함께 급등세를 보이고 있습니다. 💎 높은 ROE를 기록 중인 우량한 수익성 지표를 보유하고 있습니다."
  }
  ```

### 4) `/api/run-active-fund` (POST)
`active_fund_advanced.py` 엔진을 백그라운드 태스크로 연동하여 가상 자산 시뮬레이션을 실행합니다.
- **쿼리 파라미터**:
  - `strategy` (String): 실행할 전략명 (`dynamic_switching` / `minervini_v2` / `pullback` / `larry_v2`)
- **응답 예시**:
  ```json
  {
    "status": "success",
    "strategy": "dynamic_switching"
  }
  ```

### 5) `/api/active-fund-results/{strategy}` (GET)
백그라운드에서 완료된 시뮬레이션 결과를 가져옵니다.
- **응답 예시**:
  ```json
  {
    "summary": {
      "strategy": "dynamic_switching",
      "start_date": "2025-05-26",
      "end_date": "2026-05-26",
      "initial_capital": 100000000,
      "final_equity": 148226598.73,
      "total_return": 48.23,
      "mdd": -16.20,
      "total_trades": 169,
      "win_rate": 36.69,
      "avg_hold_days": 6.01
    },
    "equity_curve": [
      {"Date": "2025-05-26", "Equity": 100000000.0, "Cash": 100000000.0},
      {"Date": "2025-05-27", "Equity": 100120500.0, "Cash": 92300000.0}
      ...
    ],
    "kospi_benchmark": [
      {"Date": "2025-05-26", "Close": 2500.0, "Return": 0.0}
      ...
    ],
    "trades": [
      {
        "ticker": "005930",
        "entry_date": "2025-06-01",
        "entry_price": 280000.0,
        "exit_date": "2025-06-15",
        "exit_price": 320000.0,
        "pnl_pct": 14.28,
        "reason": "1차 목표가 달성 및 분할익절 후 추세 이탈"
      }
      ...
    ]
  }
  ```

---

## 5. 백테스트 및 시뮬레이션 엔진 내부 상세

`ActiveFundBacktester`는 리스크 관리 및 한국형 VCP 규칙을 시계열 연속 상태 기계로 구현한 백테스트 모듈입니다.

### 1) 1% 자금 관리 공식 구현
각 거래 시점별 자산(`Equity`)을 기반으로, 허용 가능한 최대 손실액(자산의 1%) 대비 손절 폭(ATR 또는 고정 비율 적용)을 역산하여 매수 수량을 결정합니다.
```python
# active_fund_advanced.py 내부 로직 발췌
max_loss_capital = current_equity * 0.01  # 1% Rule

# BEAR 시장 국면의 경우 베팅 자산 한도를 50% 추가 감축
if current_regime == "BEAR":
    max_loss_capital *= 0.5

# 손절폭 (예: -5% 또는 2 * ATR)
stop_loss_pct = 0.05
allowed_shares = max_loss_capital / (entry_price * stop_loss_pct)
position_value = allowed_shares * entry_price
```

### 2) 동적 전략 스위칭 (`dynamic_switching`) 알고리즘
주기적으로 갱신되는 `market_regime.json` 또는 시계열 내 매 영업일의 시장 진단 결과를 참조하여 가용 스크리너 필터를 스위칭합니다.
```
                  [매 영업일 시장 국면 확인]
                              │
               ┌──────────────┴──────────────┐
         (Regime = BULL)              (Regime = BEAR/SIDEWAYS)
               │                             │
    [minervini_v2 전략 적용]               [pullback 전략 적용]
   - VCP 변동성 수축 돌파                 - MA20 지지선 부근 눌림목 스윙
   - 공격적인 추세 추종                   - 짧은 익절/손절 엄격 제한
   - 손절폭 버퍼 확대 (-7%)               - 손절폭 극단 압축 및 현금 확보
```

---

## 6. 유지보수 및 디버깅 가이드

### 1) 누락 데이터 발생 시 조치법
- 주가 데이터 파일의 크기가 비정상적으로 작거나, 특정 날짜의 데이터가 누락된 경우 아래 스크립트를 수동 실행하여 데이터를 보정합니다.
  ```bash
  python3 src/sync_manager.py --fill-gaps
  ```
- 재무 데이터의 경우 크롤링 장애가 의발생하면 `data/naver_fundamentals.parquet`을 백업하고 아래 명령어로 싱글톤 재배포를 트리거할 수 있습니다.
  ```bash
  python3 -c "import fundamental_fetcher; fundamental_fetcher.fetch_all_fundamentals()"
  ```

### 2) 메모리 누수 방지 조치
- `web_app.py`는 시작 시 대용량 Parquet 데이터를 메모리에 로딩하여 변수 `GLOBAL_MARKET_DF`로 관리합니다.
- 데이터 갱신 시 기존 DataFrame의 GC(Garbage Collection)가 원활히 동작하도록 갱신 스레드 내부에서 `gc.collect()`를 명시적으로 호출하고 있으므로 안심하고 운영해도 좋습니다.
