"""
시장 국면(Market Regime) 감지 엔진 (v2 — 5대 지표)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
지표 A (30%): 시장 폭 (MA_200 상방 종목 비율)
지표 B (30%): 시장 모멘텀 (20·60일 중앙 수익률)
지표 C (20%): 시장 변동성 (High-Low 범위 — 역지표)
지표 D (15%): 52주 신고가 근접 비율 (시장 강도 직접 측정)  ← 신규
지표 E (5%) : 전체 지수 단기 변동성 (공포 측정)            ← 신규

결과: BULL / SIDEWAYS / BEAR + 확신도(0~100)
"""

import os
import json
import polars as pl
from config import DATA_DIR, SAVE_FORMAT


def detect_regime():
    print("=" * 60)
    print(" 🌡️ 시장 국면(Market Regime) 감지 엔진 가동")
    print("=" * 60)

    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    
    try:
        if SAVE_FORMAT == "parquet":
            df = pl.read_parquet(market_path)
        else:
            df = pl.read_csv(market_path)
    except Exception as e:
        print(f"❌ 시장 데이터 로드 실패: {e}")
        return _default_regime()

    df = df.sort(["Ticker", "Date"])

    # ── 최신 날짜 및 비교 날짜 추출 ──
    all_dates = df.select(pl.col("Date").unique()).sort("Date")
    if all_dates.height < 250:
        print("❌ 충분한 과거 데이터가 없습니다 (최소 250일 필요).")
        return _default_regime()
    
    latest_date = all_dates.tail(1).item()
    date_20d_ago = all_dates.row(-21)[0] if all_dates.height >= 21 else all_dates.row(0)[0]
    date_60d_ago = all_dates.row(-61)[0] if all_dates.height >= 61 else all_dates.row(0)[0]
    
    print(f"📅 기준일: {latest_date}")
    print(f"📅 20일전: {date_20d_ago}")
    print(f"📅 60일전: {date_60d_ago}")

    # ── 각 시점의 종가 스냅샷 추출 (초고속) ──
    df_latest = df.filter(pl.col("Date") == latest_date).select(["Ticker", "Close", "Volume", "High", "Low"])
    df_20d = df.filter(pl.col("Date") == date_20d_ago).select(["Ticker", pl.col("Close").alias("Close_20D")])
    df_60d = df.filter(pl.col("Date") == date_60d_ago).select(["Ticker", pl.col("Close").alias("Close_60D")])

    # ── 지표 D용: 52주 고가 산출 ──
    date_252d_ago = all_dates.row(-253)[0] if all_dates.height >= 253 else all_dates.row(0)[0]
    df_high52 = (
        df.filter(pl.col("Date") >= date_252d_ago)
        .group_by("Ticker")
        .agg(pl.col("High").max().alias("High_52W"))
    )
    
    # ── 간이 MA_200 계산: 종목별 최근 200일 평균 ──
    # 날짜 역순 200개만 가져와서 평균냄 (rolling window 대비 100x 빠름)
    date_200d_ago = all_dates.row(-201)[0] if all_dates.height >= 201 else all_dates.row(0)[0]
    df_ma200 = (
        df.filter(pl.col("Date") >= date_200d_ago)
        .group_by("Ticker")
        .agg(pl.col("Close").mean().alias("MA_200"))
    )
    
    # ── 간이 MA_50 계산 ──
    date_50d_ago = all_dates.row(-51)[0] if all_dates.height >= 51 else all_dates.row(0)[0]
    df_ma50 = (
        df.filter(pl.col("Date") >= date_50d_ago)
        .group_by("Ticker")
        .agg(pl.col("Close").mean().alias("MA_50"))
    )
    
    # ── 간이 변동성: 최근 20일 (High-Low)/Close 중앙값 ──
    df_vol = (
        df.filter(pl.col("Date") >= date_20d_ago)
        .with_columns(
            ((pl.col("High") - pl.col("Low")) / pl.col("Close") * 100).alias("DailyRange")
        )
        .group_by("Ticker")
        .agg(pl.col("DailyRange").mean().alias("Avg_Range"))
    )

    # ── 병합 ──
    df_merged = (
        df_latest
        .join(df_20d, on="Ticker", how="left")
        .join(df_60d, on="Ticker", how="left")
        .join(df_ma200, on="Ticker", how="left")
        .join(df_ma50, on="Ticker", how="left")
        .join(df_vol, on="Ticker", how="left")
        .join(df_high52, on="Ticker", how="left")
        .drop_nulls(subset=["Close", "Close_20D", "MA_200"])
    )

    total_stocks = df_merged.height
    if total_stocks == 0:
        print("❌ 유효한 종목이 없습니다.")
        return _default_regime()

    # ── 수익률 계산 ──
    df_merged = df_merged.with_columns([
        ((pl.col("Close") / pl.col("Close_20D")) - 1).alias("Return_20D"),
        ((pl.col("Close") / pl.col("Close_60D")) - 1).alias("Return_60D"),
    ])

    # ── 지표 A: 시장 폭 (Breadth) ──
    above_ma200 = df_merged.filter(pl.col("Close") > pl.col("MA_200")).height
    golden_cross = df_merged.filter(pl.col("MA_50") > pl.col("MA_200")).height
    
    breadth_pct = (above_ma200 / total_stocks) * 100
    golden_pct = (golden_cross / total_stocks) * 100

    # ── 지표 B: 시장 모멘텀 ──
    median_return_20d = df_merged.select(pl.col("Return_20D").median()).item()
    median_return_60d = df_merged.select(pl.col("Return_60D").median()).item()

    # ── 지표 C: 시장 변동성 ──
    median_volatility = df_merged.select(pl.col("Avg_Range").median()).item()
    if median_volatility is None:
        median_volatility = 3.0

    # ── 지표 D: 52주 신고가 근접 비율 (신규) ──
    try:
        near_high = df_merged.filter(
            pl.col("High_52W").is_not_null() &
            (pl.col("Close") >= pl.col("High_52W") * 0.95)
        ).height
        new_high_ratio = round(near_high / total_stocks * 100, 2)
    except Exception:
        new_high_ratio = 0.0

    # ── 지표 E: 전체 지수 단기 변동성 (신규) ──
    # 전 종목 20일 변동성 분포의 75백분위수 → 시장 공포 측정
    try:
        p75_volatility = df_merged.select(
            pl.col("Avg_Range").quantile(0.75)
        ).item()
        if p75_volatility is None:
            p75_volatility = median_volatility
    except Exception:
        p75_volatility = median_volatility

    # ── 종합 국면 판단 (5대 지표 가중합) ──
    score = 0.0

    # A. 시장 폭 (30%) — MA_200 상방 비율
    if breadth_pct >= 60:     score += 30
    elif breadth_pct >= 45:   score += 15
    elif breadth_pct >= 30:   score += 0
    elif breadth_pct >= 20:   score -= 15
    else:                     score -= 30

    # B. 모멘텀 (30%) — 20·60일 중앙 수익률
    momentum_combined = median_return_20d * 0.6 + median_return_60d * 0.4
    if momentum_combined > 0.03:      score += 30
    elif momentum_combined > 0.01:    score += 15
    elif momentum_combined > -0.01:   score += 0
    elif momentum_combined > -0.03:   score -= 15
    else:                             score -= 30

    # C. 변동성 (20%) — 역지표 (낮을수록 좋음)
    if median_volatility < 2.0:       score += 20
    elif median_volatility < 3.5:     score += 8
    elif median_volatility < 5.0:     score -= 8
    else:                             score -= 20

    # D. 신고가 비율 (15%) — 시장 강도 직접 측정 (신규)
    if new_high_ratio >= 20:          score += 15
    elif new_high_ratio >= 10:        score += 7
    elif new_high_ratio >= 5:         score += 0
    elif new_high_ratio >= 2:         score -= 7
    else:                             score -= 15

    # E. 75백분위 변동성 (5%) — 공포 역지표 (신규)
    if p75_volatility < 3.0:          score += 5
    elif p75_volatility < 5.0:        score += 0
    else:                             score -= 5

    # 최종 분류
    if score >= 25:
        regime = "BULL"
        strength = min(100, int(50 + score))
        advice = "공격적 모멘텀 전략이 유효합니다. 추세 추종 매수 적극 고려. (최대 5종목 동시 보유 가능)"
    elif score >= -15:
        regime = "SIDEWAYS"
        strength = int(50 + abs(score))
        advice = "박스권 횡보 구간입니다. 포지션 축소, 역추세 반등 매매 또는 밸류 전략 위주 운용. (최대 3종목 동시 보유 권장)"
    else:
        regime = "BEAR"
        strength = min(100, int(50 + abs(score)))
        advice = "하락 추세입니다. 현금 비중 확대를 강력 권장. 방어적 가치주 소량 운용. (최대 2종목, 포지션 50% 축소)"

    result = {
        "regime": regime,
        "strength": strength,
        "date": str(latest_date),
        "advice": advice,
        "max_positions": {"BULL": 5, "SIDEWAYS": 3, "BEAR": 2}.get(regime, 3),
        "details": {
            "total_stocks": total_stocks,
            "breadth_pct": round(breadth_pct, 1),
            "golden_cross_pct": round(golden_pct, 1),
            "median_return_20d": round(median_return_20d * 100, 2),
            "median_return_60d": round(median_return_60d * 100, 2),
            "median_volatility": round(median_volatility, 2),
            "new_high_ratio": round(new_high_ratio, 2),
            "p75_volatility": round(p75_volatility, 2),
            "composite_score": round(score, 1)
        }
    }

    # 저장
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    regime_path = os.path.join(save_dir, "market_regime.json")
    with open(regime_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=4)

    icon = {"BULL": "🟢", "SIDEWAYS": "🟡", "BEAR": "🔴"}[regime]
    print(f"\n{icon} 현재 시장 국면: {regime} (확신도: {strength}%)")
    print(f"  [A] MA_200 상방 종목 : {breadth_pct:.1f}%")
    print(f"      골든크로스 비율  : {golden_pct:.1f}%")
    print(f"  [B] 20일 중앙 수익률 : {median_return_20d*100:.2f}%")
    print(f"      60일 중앙 수익률 : {median_return_60d*100:.2f}%")
    print(f"  [C] 중앙 변동성      : {median_volatility:.2f}%")
    print(f"  [D] 52주 신고가 근접 : {new_high_ratio:.1f}%  ← 신규")
    print(f"  [E] 75%ile 변동성    : {p75_volatility:.2f}%  ← 신규")
    print(f"  복합 스코어 : {score:.1f}")
    print(f"  최대 포지션 : {result['max_positions']}개")
    print(f"  → {advice}")

    return result


def load_regime():
    """저장된 국면 데이터를 로드합니다. 없으면 기본값(SIDEWAYS) 반환."""
    regime_path = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")
    if os.path.exists(regime_path):
        with open(regime_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return _default_regime()


def _default_regime():
    return {
        "regime": "SIDEWAYS",
        "strength": 50,
        "date": "",
        "advice": "시장 국면 데이터를 아직 산출하지 못했습니다.",
        "details": {}
    }


def _calc_market_regime_for(df_market_filtered: pl.DataFrame, all_dates: pl.DataFrame, label: str) -> dict:
    """특정 시장(KOSPI/KOSDAQ) 필터링된 데이터로 국면 산출"""
    if df_market_filtered.height == 0:
        return {"regime": "SIDEWAYS", "strength": 50, "breadth_pct": 50.0, "signals": []}

    latest_date = all_dates.tail(1).item()
    date_20d_ago = all_dates.row(-21)[0] if all_dates.height >= 21 else all_dates.row(0)[0]
    date_60d_ago = all_dates.row(-61)[0] if all_dates.height >= 61 else all_dates.row(0)[0]
    date_200d_ago = all_dates.row(-201)[0] if all_dates.height >= 201 else all_dates.row(0)[0]

    try:
        df_latest = df_market_filtered.filter(pl.col("Date") == latest_date).select(["Ticker", "Close", "Volume", "High", "Low"])
        df_20d    = df_market_filtered.filter(pl.col("Date") == date_20d_ago).select(["Ticker", pl.col("Close").alias("Close_20D")])
        df_60d    = df_market_filtered.filter(pl.col("Date") == date_60d_ago).select(["Ticker", pl.col("Close").alias("Close_60D")])
        df_ma200  = (
            df_market_filtered.filter(pl.col("Date") >= date_200d_ago)
            .group_by("Ticker").agg(pl.col("Close").mean().alias("MA_200"))
        )
        df_vol = (
            df_market_filtered.filter(pl.col("Date") >= date_20d_ago)
            .with_columns(((pl.col("High") - pl.col("Low")) / pl.col("Close") * 100).alias("DailyRange"))
            .group_by("Ticker").agg(pl.col("DailyRange").mean().alias("Avg_Range"))
        )

        df_merged = (
            df_latest
            .join(df_20d, on="Ticker", how="left")
            .join(df_60d, on="Ticker", how="left")
            .join(df_ma200, on="Ticker", how="left")
            .join(df_vol, on="Ticker", how="left")
            .drop_nulls(subset=["Close", "Close_20D", "MA_200"])
        )

        if df_merged.height == 0:
            return {"regime": "SIDEWAYS", "strength": 50, "breadth_pct": 50.0, "signals": []}

        df_merged = df_merged.with_columns([
            ((pl.col("Close") / pl.col("Close_20D")) - 1).alias("Return_20D"),
            ((pl.col("Close") / pl.col("Close_60D")) - 1).alias("Return_60D"),
        ])

        total = df_merged.height
        above_ma200 = df_merged.filter(pl.col("Close") > pl.col("MA_200")).height
        breadth_pct = round((above_ma200 / total) * 100, 1)
        median_ret_20d = df_merged.select(pl.col("Return_20D").median()).item() or 0.0
        median_ret_60d = df_merged.select(pl.col("Return_60D").median()).item() or 0.0
        median_vol = df_merged.select(pl.col("Avg_Range").median()).item() or 3.0

        score = 0.0
        signals = []

        # A. Breadth (30%)
        if breadth_pct >= 60:   score += 30; signals.append(f"MA200 상방 {breadth_pct:.0f}% ✅")
        elif breadth_pct >= 45: score += 15; signals.append(f"MA200 상방 {breadth_pct:.0f}% ⚠️")
        elif breadth_pct >= 30: score += 0;  signals.append(f"MA200 상방 {breadth_pct:.0f}% ⚠️")
        else:                   score -= 25; signals.append(f"MA200 상방 {breadth_pct:.0f}% ❌")

        # B. Momentum (30%)
        momentum = median_ret_20d * 0.6 + median_ret_60d * 0.4
        if momentum > 0.03:    score += 30; signals.append(f"20/60일 수익률 강세 ({momentum*100:.1f}%) ✅")
        elif momentum > 0.01:  score += 15; signals.append(f"20/60일 수익률 중립 ({momentum*100:.1f}%) ⚠️")
        elif momentum > -0.01: score += 0
        elif momentum > -0.03: score -= 15; signals.append(f"20/60일 수익률 약세 ({momentum*100:.1f}%) ❌")
        else:                  score -= 30; signals.append(f"20/60일 수익률 강세하락 ({momentum*100:.1f}%) ❌")

        # C. Volatility (20%)
        if median_vol < 2.0:   score += 20; signals.append(f"변동성 안정 ({median_vol:.1f}%) ✅")
        elif median_vol < 3.5: score += 8
        elif median_vol < 5.0: score -= 8;  signals.append(f"변동성 상승 ({median_vol:.1f}%) ⚠️")
        else:                  score -= 20; signals.append(f"변동성 위험 ({median_vol:.1f}%) ❌")

        if score >= 25:
            regime = "BULL"
            strength = min(100, int(50 + score))
        elif score >= -15:
            regime = "SIDEWAYS"
            strength = int(50 + abs(score) * 0.5)
        else:
            regime = "BEAR"
            strength = min(100, int(50 + abs(score)))

        return {
            "market": label,
            "regime": regime,
            "strength": strength,
            "breadth_pct": breadth_pct,
            "median_return_20d": round(median_ret_20d * 100, 2),
            "median_return_60d": round(median_ret_60d * 100, 2),
            "median_volatility": round(median_vol, 2),
            "composite_score": round(score, 1),
            "signals": signals
        }
    except Exception as e:
        return {"regime": "SIDEWAYS", "strength": 50, "breadth_pct": 50.0, "signals": [str(e)]}


def detect_regime_split() -> dict:
    """
    KOSPI / KOSDAQ 분리 시장 국면 산출.
    krx_sectors.parquet의 Market 컬럼을 이용해 분리.
    """
    market_path  = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path  = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")

    try:
        df = pl.read_parquet(market_path) if SAVE_FORMAT == "parquet" else pl.read_csv(market_path)
        df_s = pl.read_parquet(sector_path) if SAVE_FORMAT == "parquet" else pl.read_csv(sector_path)
    except Exception as e:
        return {"error": str(e), "kospi": _default_regime(), "kosdaq": _default_regime()}

    df = df.sort(["Ticker", "Date"])

    all_dates = df.select(pl.col("Date").unique()).sort("Date")
    if all_dates.height < 210:
        return {"kospi": _default_regime(), "kosdaq": _default_regime()}

    # Market 분류 조인
    df_market_label = df_s.select(["Code", "Market"])
    df = df.join(df_market_label, left_on="Ticker", right_on="Code", how="left")

    df_kospi  = df.filter(pl.col("Market") == "KOSPI")
    df_kosdaq = df.filter(pl.col("Market") == "KOSDAQ")

    kospi_result  = _calc_market_regime_for(df_kospi,  all_dates, "KOSPI")
    kosdaq_result = _calc_market_regime_for(df_kosdaq, all_dates, "KOSDAQ")

    latest_date = str(all_dates.tail(1).item())[:10]

    return {
        "date": latest_date,
        "kospi": kospi_result,
        "kosdaq": kosdaq_result
    }


def calc_ftd_info() -> dict:
    """
    Follow Through Day (FTD) 및 Distribution Day 정보 계산.
    시장 국면 히스토리 데이터 또는 현재 국면으로 추정.
    """
    regime_path = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")
    history_path = os.path.join(DATA_DIR, "strategy_results", "market_regime_history.json")

    current_regime = _default_regime()
    if os.path.exists(regime_path):
        with open(regime_path, 'r', encoding='utf-8') as f:
            current_regime = json.load(f)

    history = []
    if os.path.exists(history_path):
        with open(history_path, 'r', encoding='utf-8') as f:
            history = json.load(f)

    # Distribution Day: 최근 25거래일 데이터 내 하락(breadth 10% 이상 감소) 카운트
    dist_days = 0
    ftd_date = None
    last_ftd_found = False

    if history and len(history) > 1:
        recent = history[-25:] if len(history) >= 25 else history
        for i in range(1, len(recent)):
            prev_b = (recent[i-1].get("details") or {}).get("breadth_pct", 50)
            curr_b = (recent[i].get("details") or {}).get("breadth_pct", 50)
            if prev_b - curr_b >= 3:  # 3% 이상 폭 하락
                dist_days += 1
        # FTD는 breadth가 50% 이하 → 이상으로 2% 이상 회복된 날
        for i in range(len(recent)-1, 0, -1):
            prev_b = (recent[i-1].get("details") or {}).get("breadth_pct", 50)
            curr_b = (recent[i].get("details") or {}).get("breadth_pct", 50)
            if prev_b < 50 and curr_b - prev_b >= 2:
                ftd_date = recent[i].get("date", "")[:10]
                last_ftd_found = True
                break
    else:
        # 히스토리 없으면 현재 국면으로 추정
        breadth = current_regime.get("details", {}).get("breadth_pct", 50)
        score = current_regime.get("details", {}).get("composite_score", 0)
        if score < -20:
            dist_days = 5
        elif score < 0:
            dist_days = 3
        else:
            dist_days = 1

    regime_label = current_regime.get("regime", "SIDEWAYS")
    has_ftd = last_ftd_found or (regime_label == "BULL")

    return {
        "has_ftd": has_ftd,
        "last_ftd_date": ftd_date or ("현재 Bull 국면 지속 중" if regime_label == "BULL" else "미확인"),
        "distribution_days": dist_days,
        "distribution_warning": dist_days >= 4,
        "regime": regime_label,
        "interpretation": (
            f"분배일 {dist_days}개 탐지 — {'주의 요망, 시장 천정 가능성' if dist_days >= 4 else '정상 범위'}"
            if dist_days > 0 else "분배일 없음 — 건전한 상승"
        )
    }


if __name__ == "__main__":
    detect_regime()

