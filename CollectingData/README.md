# StockScreen Next Gen: High-Performance Hybrid Screener (v2.1)

StockScreen Next Gen은 **Python & Rust(Polars) 하이브리드 아키텍처**를 기반으로 한 국내 주식시장 초고속 분석 및 백테스트 시스템입니다. 260만 행 이상의 시세 데이터를 단 수 초 만에 고속 연산하며, 정량적 기술 지표 필터링과 Gemini AI의 뉴스·테마 모멘텀 정성 분석을 결합하여 최적의 시장 주도주를 선별합니다.

---

## 📉 한국형 VCP 트레이딩 핵심 규칙

본 시스템은 마크 미너비니의 VCP(변동성 수축 패턴) 이론을 한국 주식시장에 맞게 최적화하여 상시 준수하고 있습니다.

### 1. 시장 국면 판단 (Market Regime)
시스템은 매 영업일 기준 시장의 기술적 건전성을 진단하여 세 가지 국면으로 정의하고, 각 국면에 따라 리스크 버퍼 및 베팅 강도를 조절합니다.
- **강세장 (BULL)**: 주도 섹터가 뚜렷하며 돌파 성공률이 높은 상태.
  - *대응*: 적극적 진입 허용, 손절폭 버퍼 확대 (-6% ~ -8%).
- **중립/혼조장 (SIDEWAYS)**: 순환매 속도가 빠르고 잦은 위아래 흔들기가 발생하는 상태.
  - *대응*: 손절폭 단축 (-4% ~ -5%), 수익 도달 시 신속한 부분 익절.
- **약세장/테마 순환장 (BEAR)**: 갭하락이 빈번하고 돌파 실패 확률이 매우 높은 상태.
  - *대응*: 짧은 스윙 위주 대응, 손절폭 극단 압축 (-2% ~ -3%), 포지션 규모 50% 축소.

### 2. 종목 선정 5대 팩터
1. **거래대금 및 유동성**: 충분한 거래가 보장되며 당일 거래대금 및 거래량이 급증한 종목.
2. **업종 주도성**: 실시간 섹터 로테이션 점수가 상위권에 위치한 주도 업종 내 종목.
3. **수급 집중**: 기관/외국인 순매수세 유입 또는 강력한 매집 거래량 확인.
4. **실적 모멘텀**: 매출액과 영업이익의 성장이 뒷받침되거나 적자 탈출(흑자 전환)을 증명한 종목.
5. **차트 구조**: 변동성 수축(VCP)이 충분히 진행되어 저점이 점점 높아지고 이평선이 정배열된 구조.

### 3. 포지션 관리 및 자금 규칙
- **1% 룰**: 1회 트레이딩으로 인한 최대 손실 금액이 **전체 계좌 자산의 1%**를 초과하지 않도록 진입 포지션 크기를 엄격하게 계산합니다.
  $$\text{포지션 크기} = \frac{\text{전체 계좌의 1\% (허용 손실금액)}}{\text{진입가} - \text{손절가}}$$
- **익절 및 추세 추종**:
  - **1차 분할 익절**: 수익률 $+15\% \sim +20\%$ 도달 시 보유 물량의 50%를 분할 매도하여 원금 리스크를 선회수합니다.
  - **잔량 추세 매도**: 종목의 강도에 따라 **10일선**(초강세), **21일선**(보통), **50일선**(장기)을 이탈할 때 잔량을 최종 전량 청산합니다.

---

## 📂 핵심 디렉토리 및 구성

- [src/](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src): 핵심 비즈니스 로직 및 실행 스크립트
  - [sync_manager.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/sync_manager.py): 국내 거래소 직접 연동 및 데이터 누락 복구
  - [screener.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/screener.py): 기술 필터링 + AI 병렬 분석 오케스트레이터
  - [backtest_engine.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/backtest_engine.py): 과거 시점 스크리닝 연속 검증 엔진
  - [active_fund_advanced.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/active_fund_advanced.py): VCP 리스크 관리 및 동적 전략 스위칭 백테스터
  - [web_app.py](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/web_app.py): FastAPI 대시보드 웹 서버
- [lib/](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/lib): 범용 데이터 매니저 및 기술 연산 라이브러리
- [data/](file:///Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/data): Parquet 포맷 주가 데이터 및 백테스트/전략 JSON 결과 저장소

---

## 🚀 환경 설정 및 설치

### 1. 패키지 설치
Python 3.9 이상 환경을 권장하며, 의존 패키지들을 설치합니다.
```bash
pip install -r requirements.txt
```

### 2. 가상 환경 구성 (권장)
```bash
python3 -m venv venv
source venv/bin/activate
pip install -U pip setuptools
pip install -r requirements.txt
```

---

## 🏃 실행 가이드 (CLI)

모든 명령어는 프로젝트 **루트 디렉토리**를 기준으로 실행합니다.

### 1. 데이터 최신화 및 결측치 복구
과거 영업일 데이터 중 누락된 부분이 있으면 자동으로 스캔하여 메워주는 `Gap Filler`를 구동합니다.
```bash
python3 src/sync_manager.py --fill-gaps
```

### 2. 고속 스크리닝 및 AI 분석 실행
글로벌 시황과 기술 필터링을 한 차례 연산하고, 유망 후보군 종목들에 대해 AI로 테마 모멘텀을 분석하여 대시보드용 최신 픽을 생성합니다.
```bash
python3 src/screener.py
```

### 3. 전략 연속 검증 백테스트
특정 기간 동안 정기적인 간격으로 과거 시점의 스크리닝 성과를 연속 추적하고 검증합니다.
```bash
# 2024년 1월부터 10월까지 4영업일 간격으로 연속 백테스트 수행
python3 src/backtest_engine.py --batch --start 2024-01-01 --end 2024-10-01 --interval 4
```

### 4. 웹 대시보드 서버 가동
대시보드를 열어 시각적으로 데이터를 조회하고 백테스트 시뮬레이터를 조작할 수 있는 로컬 웹 서버를 실행합니다.
```bash
python3 src/web_app.py
```
서버가 켜지면 브라우저를 열어 `http://localhost:8000`에 접속합니다.

---

## 🖥️ 웹 대시보드 주요 기능 및 사용법

### 1. 실시간 시장 국면 (Market Regime) 모니터링
- 대시보드 상단에서 현재 시장이 **BULL / SIDEWAYS / BEAR** 중 어느 단계에 머무르고 있는지 정량 점수와 함께 한눈에 제공합니다.
- 제시되는 리스크 조언(현금 비중 조절 및 권장 보유 종목 개수)을 확인하여 운용 강도를 재설정할 수 있습니다.

### 2. 6대 마스터 스크리너 및 메타 픽
- 래리 윌리엄스, 미너비니 VCP, 댄 잔거, 윌리엄 오닐, 소형 가치투자, 데이빗 라이언 등의 필터를 통과한 종목 목록을 탭별로 조회합니다.
- 교차 검증을 통해 시스템이 최종 압축한 **단기/장기 주도주 (Meta Picks)** 목록을 검토할 수 있습니다.

### 3. 개별 종목 차트 및 AI 모멘텀 리포트
- 종목명을 클릭하면 TradingView 스타일의 OHLCV 캔들 차트와 이동평균선이 렌더링됩니다.
- 하단 재무제표와 함께, 최근 20일간의 가격 흐름 및 거래량 데이터에 기반해 Gemini AI가 생성한 정성 요약 모멘텀 리포트를 즉각 제공받을 수 있습니다.

### 4. 액티브 펀드 백테스트 시뮬레이터 (Active Fund Simulator)
- 대시보드에서 `Dynamic Switching`(시장 국면에 따른 전략 자동 전환), `Minervini v2` 등의 전략을 선택해 가상 백테스트를 실행(Run)할 수 있습니다.
- 백테스트 완료 시 **누적 수익률, MDD(최대 낙폭), 승률, 평균 보유 일수** 등의 상세 성과 지표와 계좌 자산 곡선 그래프를 확인할 수 있습니다.
