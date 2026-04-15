# StockScreen Next Gen: High-Performance Hybrid Screener (v2.1)

StockScreen Next Gen은 **Python & Rust(Polars) 하이브리드 아키텍처**를 기반으로 한 초고속 주식 분석 시스템입니다. 260만 행 이상의 데이터를 단 수 초 만에 분석하며, 기술적 지표와 Gemini AI의 정성 분석을 결합하여 최적의 주도주를 발굴합니다.

## 🚀 최신 아키텍처 변화 (v2.1)

- **Directory Restructuring:** 프로젝트 구조를 `src`, `lib`, `bin`, `data` 폴더로 모듈화하여 비즈니스 로직과 데이터, 유틸리티 스크립트의 관심사를 명확히 분리했습니다.
- **Smart Data Pipeline:** `pykrx` 연동과 함께 누락된 과거 영업일 데이터를 탐지하고 자동으로 복구하는 **Gap Filler** 로직이 적용되었습니다.
- **AI Batch Analysis:** 10개 종목을 묶어 단일 Prompt로 병렬 처리하여 API 호출 비용을 획기적으로 절감하고, 종목 간 비교 분석 정확도를 높였습니다.
- **Sector Rotation:** `FinanceDataReader`를 통해 상장사 섹터/산업 정보를 병합하고, 실시간 주도 테마 TOP 3를 연산해냅니다.
- **Continuous Backtest Engine:** CLI 파라미터를 통해 지정 기간 내 주기적인 백테스트를 연속 실행하고, JSON 리포트로 누적 분석하는 시스템을 도입했습니다.
- **Polars VCP Engine:** 변동성 수축(VCP) 패턴 탐지를 Polars 벡터 연산으로 처리해 실시간 필터링 성능을 극대화했습니다.

## 📂 핵심 모듈 가이드

### 1. 전역 데이터 및 유틸리티 (`lib/`, `data/`)
- `lib/data_manager.py`: 로컬 주가 데이터 및 주식 종목/섹터 리스트 로딩 관리.
- `lib/technical_analysis_fast.py`: Polars를 이용한 RS(상대강도) 및 VCP 필터링 고속 연산.
- `lib/ai_analysis.py`: 배치(Batch) 처리 기반 Gemini AI 뉴스 모멘텀/테마 정성 분석.
- `data/`: `stock_data.db`, 종목 CSV 파일 및 백테스트 결과 등 데이터 보관.

### 2. 스크리닝 오케스트레이터 (`src/screener.py`)
- **워크플로우:** 글로벌 시황 분석 -> Polars 기술적 필터링 -> 상위 종목 AI 병렬 분석 -> 섹터 로테이션 점수 합산 -> 최종 리포트 생성.

### 3. 백테스트 연속 검증 (`src/backtest_engine.py`)
- 특정한 날짜(혹은 `--batch`를 통한 기간 지정)를 기준으로 과거 시점의 스크리닝을 시뮬레이션하고 전략 승률과 지표를 검증합니다.

### 4. 스마트 동기화 (`src/sync_manager.py`)
- 국내 거래소(KRX) 직접 연동을 통해 데이터 최신화 및 누락분 스캔(`--fill-gaps`) 지원.

## 📈 현재 발굴 전략 (Strategy)

1. **Trend Template:** 미너비니의 8단계 기술적 필터 (이평선 정배열, 52주 고가 근접 등).
2. **Relative Strength:** 전 종목 대비 상대 강도가 상위 10% 이내인 종목 선별.
3. **Volume Momentum:** 거래량 데이터 축적을 통한 에너지 응축 및 돌파 확인.
4. **Sector & AI Qualitative Filter:** 주도 섹터 내에서 현재 시장 모멘텀과 일치하는 종목 검증.

## 💡 향후 개선 계획 (Roadmap)
- **Web Dashboard Enhancement:** 추출된 데이터(보조지표, 섹터 점수 등)를 시각적으로 한눈에 파악할 수 있는 반응형 웹 UI 고도화.
- **Advanced AI Prompts:** 재무제표 요약 프롬프트, 어닝 서프라이즈 분석 프롬프트 등 다각화된 분석 파이프라인.
- **Multi-Factor Scoring:** 가치 평가(PER, PBR) 지표와 기술적 지표를 결합한 복합 팩터 스코어링 시스템 구축.

## 🏃 실행 방법 (프로젝트 루트 경로 기준)
```bash
# 1. 최신 데이터 동기화 및 결측치 복구
python3 src/sync_manager.py --fill-gaps

# 2. 고속 스크리닝, 섹터 로테이션, AI 배치 분석 실행
python3 src/screener.py

# 3. 전략 연속 검증 백테스트 (옵션)
python3 src/backtest_engine.py --batch --start 2024-01-01 --end 2024-10-01 --interval 4

# 4. 웹 대시보드 서버 실행
python3 src/app.py
```
---
*Last Updated: 2026-03-08*
