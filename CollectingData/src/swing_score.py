"""
swing_score.py — 주간 스윙 투자 복합 엔트리 스코어 라이브러리
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
모든 전략 모듈에서 임포트하여 사용하는 공통 유틸리티.

핵심 기능:
  1. ATR-14 계산 (True Range 기반 평균 변동성)
  2. 동적 손절가 / 목표가 산출 (RRR 2:1 고정)
  3. 주봉(5거래일) 추세 강도 점수
  4. SwingScore 복합 지표 정규화 (0~100 척도)
  5. 포트폴리오 레벨 섹터 집중 한도 필터
"""

import math
import polars as pl
import pandas as pd
from market_regime import load_regime

# ──────────────────────────────────────────────────────────
# 상수 정의
# ──────────────────────────────────────────────────────────
ATR_PERIOD = 14          # ATR 계산 기간 (거래일)
ATR_STOP_MULT = 1.5      # 손절: 현재가 - ATR × 1.5
ATR_TARGET_MULT = 3.0    # 목표: 현재가 + ATR × 3.0   → RRR = 2:1 보장
WEEKLY_WINDOW = 5        # 주봉 근사: 5거래일 = 1주

# 국면별 최대 동시 보유 종목 수
MAX_POSITIONS = {
    "BULL":     5,
    "SIDEWAYS": 3,
    "BEAR":     2,
}

# 단일 섹터 최대 편입 종목 수
MAX_PER_SECTOR = 2

# ──────────────────────────────────────────────────────────
# 1. ATR 계산
# ──────────────────────────────────────────────────────────
def add_atr(df: pl.DataFrame, period: int = ATR_PERIOD) -> pl.DataFrame:
    """
    Polars DataFrame에 ATR(Average True Range)을 추가합니다.
    DataFrame은 반드시 Ticker, Date, High, Low, Close 컬럼을 포함해야 합니다.
    종목별(over 'Ticker') ATR을 계산합니다.
    True Range = max(High-Low, |High-PrevClose|, |Low-PrevClose|)
    """
    df = df.sort(["Ticker", "Date"])
    df = df.with_columns([
        pl.col("Close").shift(1).over("Ticker").alias("_prev_close")
    ]).with_columns([
        pl.max_horizontal([
            pl.col("High") - pl.col("Low"),
            (pl.col("High") - pl.col("_prev_close")).abs(),
            (pl.col("Low")  - pl.col("_prev_close")).abs(),
        ]).alias("_true_range")
    ]).with_columns([
        pl.col("_true_range")
          .rolling_mean(window_size=period)
          .over("Ticker")
          .alias(f"ATR_{period}")
    ]).drop(["_prev_close", "_true_range"])
    return df


# ──────────────────────────────────────────────────────────
# 2. ATR 기반 동적 손절/목표가
# ──────────────────────────────────────────────────────────
def calc_atr_stops(
    close: float,
    atr: float,
    stop_mult: float = ATR_STOP_MULT,
    target_mult: float = ATR_TARGET_MULT,
) -> dict:
    """
    종목 단위로 ATR 기반 손절가/목표가를 계산합니다.
    Returns:
        {
          "atr_stop":   손절가 (int),
          "atr_target": 목표가 (int),
          "rrr":        손익비  (float),
          "stop_pct":   손절 % (float),
          "target_pct": 목표 % (float),
        }
    """
    if atr is None or math.isnan(atr) or atr <= 0 or close <= 0 or math.isnan(close):
        safe_close = close if (pd.notna(close) and close > 0) else 0
        return {
            "atr_stop":   int(safe_close * 0.93),
            "atr_target": int(safe_close * 1.20),
            "rrr":        2.0,
            "stop_pct":   -7.0,
            "target_pct": 20.0,
        }
    stop   = close - atr * stop_mult
    target = close + atr * target_mult
    stop_pct   = (stop   / close - 1) * 100
    target_pct = (target / close - 1) * 100
    rrr = abs(target_pct / stop_pct) if stop_pct != 0 else 0.0
    return {
        "atr_stop":   int(stop),
        "atr_target": int(target),
        "rrr":        round(rrr, 2),
        "stop_pct":   round(stop_pct, 2),
        "target_pct": round(target_pct, 2),
    }


# ──────────────────────────────────────────────────────────
# 3. 주봉 추세 점수 계산 (Polars 벡터 연산)
# ──────────────────────────────────────────────────────────
def add_weekly_trend_score(df: pl.DataFrame) -> pl.DataFrame:
    """
    일봉 데이터에서 5일(1주) 단위 이평선을 계산하고,
    주봉 MA 정배열 여부 + 주봉 거래량 강도를 점수화합니다.

    추가되는 컬럼:
      - WMA_10  : 10주 이평선 (50거래일 이동평균)
      - WMA_30  : 30주 이평선 (150거래일 이동평균)
      - WVol_MA4: 4주 평균 거래량 (20거래일 이동평균)
      - weekly_trend_score: 0~100 (주봉 추세 강도)
    """
    df = df.with_columns([
        pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("WMA_10"),
        pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("WMA_30"),
        pl.col("Volume").rolling_mean(window_size=20).over("Ticker").alias("WVol_MA4"),
    ])

    # 주봉 정배열: WMA_10 > WMA_30 → 가산 40
    # 주봉 거래량: 현재 Volume >= WVol_MA4 × 1.2 → 가산 30
    # 주가 > WMA_10 → 가산 30
    df = df.with_columns(
        (
            pl.when(pl.col("WMA_10") > pl.col("WMA_30")).then(pl.lit(40)).otherwise(pl.lit(0)) +
            pl.when(pl.col("Volume") >= pl.col("WVol_MA4") * 1.2).then(pl.lit(30)).otherwise(pl.lit(0)) +
            pl.when(pl.col("Close") > pl.col("WMA_10")).then(pl.lit(30)).otherwise(pl.lit(0))
        ).alias("weekly_trend_score")
    )
    return df


# ──────────────────────────────────────────────────────────
# 4. 복합 SwingScore 계산 (Polars 벡터 연산)
# ──────────────────────────────────────────────────────────
def add_swing_score(df: pl.DataFrame, regime: str = "SIDEWAYS") -> pl.DataFrame:
    """
    다음 팩터들의 가중합으로 SwingScore(0~100)를 계산합니다.

    | 팩터                   | 가중치 | 컬럼 전제         |
    |------------------------|--------|------------------|
    | RS 상대강도 (3M 백분위) | 30%    | RS_Rank_Pct      |
    | 주봉 추세 강도          | 25%    | weekly_trend_score|
    | 거래량 모멘텀 (Spike)   | 20%    | Vol_Spike_Pct    |
    | 재무 안전성            | 15%    | ROE, Debt_Ratio  |
    | 시장 국면 보정          | 10%    | regime 파라미터  |

    국면 보정값: BULL=10, SIDEWAYS=5, BEAR=0
    """
    # 국면 보정 상수
    regime_bonus = {"BULL": 10.0, "SIDEWAYS": 5.0, "BEAR": 0.0}.get(regime, 5.0)

    # RS 점수 정규화 (RS_Rank_Pct: 낮을수록 상위 → 반전)
    # RS_Rank_Pct = 상위 X% → RS 점수 = (100 - X) / 100 * 100
    rs_col = (
        pl.when(pl.col("RS_Rank_Pct").is_not_null())
          .then((100.0 - pl.col("RS_Rank_Pct")))    # 0~100
          .otherwise(pl.lit(50.0))
    )

    # 주봉 추세 (0~100)
    wt_col = (
        pl.when(pl.col("weekly_trend_score").is_not_null())
          .then(pl.col("weekly_trend_score").cast(pl.Float64))
          .otherwise(pl.lit(50.0))
    )

    # 거래량 모멘텀 정규화 (Vol_Spike_Pct: 100% 기준, cap 300)
    vol_col = (
        pl.when(pl.col("Vol_Spike_Pct").is_not_null())
          .then(
              pl.min_horizontal([pl.col("Vol_Spike_Pct") / 300.0 * 100.0, pl.lit(100.0)])
          ).otherwise(pl.lit(30.0))
    )

    # 재무 안전성 점수 (ROE > 10 → 60점, > 5 → 40점, else 0; Debt < 200 → +30, < 300 → +10)
    fin_col = (
        pl.when(pl.col("ROE").is_not_null() & (pl.col("ROE") > 10)).then(pl.lit(60.0))
          .when(pl.col("ROE").is_not_null() & (pl.col("ROE") > 5)).then(pl.lit(40.0))
          .otherwise(pl.lit(20.0))
        +
        pl.when(pl.col("Debt_Ratio").is_not_null() & (pl.col("Debt_Ratio") < 200)).then(pl.lit(30.0))
          .when(pl.col("Debt_Ratio").is_not_null() & (pl.col("Debt_Ratio") < 300)).then(pl.lit(10.0))
          .otherwise(pl.lit(0.0))
    )

    df = df.with_columns(
        (
            rs_col  * 0.30 +
            wt_col  * 0.25 +
            vol_col * 0.20 +
            fin_col * 0.15 +
            pl.lit(regime_bonus) * 1.0  # 10% (이미 절대값)
        ).alias("swing_score")
    )
    return df


# ──────────────────────────────────────────────────────────
# 5. 포트폴리오 섹터 집중 한도 필터
# ──────────────────────────────────────────────────────────
def apply_portfolio_limits(
    picks: list[dict],
    regime: str = "SIDEWAYS",
    max_per_sector: int = MAX_PER_SECTOR,
) -> list[dict]:
    """
    메타스코어 픽 리스트에 포트폴리오 제약을 적용합니다.

    Args:
        picks: 딕셔너리 리스트 (Name, Ticker, Sector, Score 포함)
        regime: 현재 시장 국면
        max_per_sector: 단일 섹터 최대 종목 수 (기본 2)
    Returns:
        제약 적용 후 최종 종목 리스트
    """
    max_positions = MAX_POSITIONS.get(regime, 3)
    sector_count: dict[str, int] = {}
    result = []

    for pick in sorted(picks, key=lambda x: x.get("Score", 0), reverse=True):
        if len(result) >= max_positions:
            break
        sector = pick.get("Sector", "기타")
        cnt = sector_count.get(sector, 0)
        if cnt >= max_per_sector:
            continue  # 섹터 한도 초과 → 스킵
        sector_count[sector] = cnt + 1
        result.append(pick)

    return result


# ──────────────────────────────────────────────────────────
# 6. 일별 신고가 비율 계산 (market_regime.py 용)
# ──────────────────────────────────────────────────────────
def calc_new_high_ratio(df_merged: pl.DataFrame) -> float:
    """
    전체 종목 중 52주 신고가에 근접(95% 이내)한 종목 비율을 반환합니다.
    df_merged 에는 Close, High_52W 컬럼이 필요합니다.
    """
    total = df_merged.height
    if total == 0:
        return 0.0
    near_high = df_merged.filter(
        pl.col("Close") >= pl.col("High_52W") * 0.95
    ).height
    return round(near_high / total * 100, 2)


# ──────────────────────────────────────────────────────────
# 유닛 테스트 (독립 실행 시)
# ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 60)
    print(" 🧪 swing_score.py 유닛 테스트")
    print("=" * 60)

    # ATR 손절/목표가 테스트
    test_cases = [
        (50_000, 1_500),   # 삼성전자급
        (10_000, 300),     # 중소형주
        (200_000, 5_000),  # 고가주
        (5_000, 0),        # ATR 없음 → 기본값 폴백
    ]
    print("\n[1] ATR 기반 손절/목표가 테스트")
    for close, atr in test_cases:
        result = calc_atr_stops(close, atr)
        print(f"  현재가 {close:>7,}원 | ATR {atr:>5,}  →  "
              f"손절 {result['atr_stop']:>7,}원 ({result['stop_pct']:+.1f}%)  "
              f"목표 {result['atr_target']:>7,}원 ({result['target_pct']:+.1f}%)  "
              f"RRR {result['rrr']:.2f}:1")

    # 포트폴리오 집중 한도 테스트
    print("\n[2] 포트폴리오 섹터 집중 한도 테스트 (SIDEWAYS → 최대 3종목)")
    dummy_picks = [
        {"Name": "A", "Ticker": "000001", "Sector": "반도체", "Score": 95},
        {"Name": "B", "Ticker": "000002", "Sector": "반도체", "Score": 90},
        {"Name": "C", "Ticker": "000003", "Sector": "반도체", "Score": 85},  # 섹터 한도 초과
        {"Name": "D", "Ticker": "000004", "Sector": "바이오",  "Score": 80},
        {"Name": "E", "Ticker": "000005", "Sector": "IT",     "Score": 75},
    ]
    filtered = apply_portfolio_limits(dummy_picks, regime="SIDEWAYS")
    print(f"  입력: {len(dummy_picks)}개 → 출력: {len(filtered)}개")
    for p in filtered:
        print(f"    [{p['Score']}점] {p['Name']} ({p['Sector']})")

    # RRR 검증
    print("\n[3] RRR 검증 (정답: ≈ 2.0:1)")
    r = calc_atr_stops(100_000, 2_000)
    assert abs(r["rrr"] - 2.0) < 0.1, f"RRR 계산 오류: {r['rrr']}"
    print(f"  ✅ RRR = {r['rrr']:.2f}:1 — PASS")

    print("\n✅ 모든 유닛 테스트 통과!")
