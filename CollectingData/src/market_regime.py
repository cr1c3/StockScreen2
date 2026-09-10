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
import FinanceDataReader as fdr

def fetch_vix_dict() -> dict:
    try:
        df = fdr.DataReader('VIX')
        if not df.empty:
            df = df.sort_index()
            vix_dict = {}
            for dt, row in zip(df.index, df.itertuples()):
                date_str = dt.strftime("%Y-%m-%d")
                vix_dict[date_str] = float(row.Close)
            return vix_dict
    except Exception as e:
        print(f"⚠️ VIX 데이터 페치 실패: {e}")
    return {}

def get_vix_on_or_before(date_str: str, vix_dict: dict) -> float:
    if not vix_dict:
        return None
    if date_str in vix_dict:
        return vix_dict[date_str]
    from datetime import datetime, timedelta
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        for i in range(1, 6):
            prev_dt = dt - timedelta(days=i)
            prev_str = prev_dt.strftime("%Y-%m-%d")
            if prev_str in vix_dict:
                return vix_dict[prev_str]
    except Exception:
        pass
    return None

def fetch_global_market_status(vix_dict=None) -> dict:
    assets = {
        "S&P 500": "US500",
        "Nasdaq": "IXIC",
        "SOXX": "SOXX",
        "VIX": "VIX"
    }
    
    global_data = {
        "risk_level": "MODERATE",
        "risk_desc": "글로벌 공포지수(VIX) 정보 로딩 실패",
        "vix_value": 15.0,
        "indices": {}
    }
    
    for name, symbol in assets.items():
        try:
            df = fdr.DataReader(symbol)
            if df.empty:
                continue
            df = df.sort_index()
            latest = df.iloc[-1]
            prev = df.iloc[-2] if len(df) > 1 else latest
            
            close = float(latest["Close"])
            prev_close = float(prev["Close"])
            daily_change = ((close - prev_close) / prev_close) * 100
            
            if len(df) >= 21:
                close_20d_ago = float(df.iloc[-21]["Close"])
                return_20d = ((close / close_20d_ago) - 1) * 100
            else:
                return_20d = 0.0
                
            latest_date = df.index[-1].strftime("%Y-%m-%d")
            
            global_data["indices"][name] = {
                "close": round(close, 2),
                "daily_change": round(daily_change, 2),
                "return_20d": round(return_20d, 2),
                "date": latest_date
            }
        except Exception as e:
            print(f"⚠️ 글로벌 인덱스 {name} 페치 실패: {e}")
            
    # Compute risk level based on latest VIX
    if "VIX" in global_data["indices"]:
        vix_val = global_data["indices"]["VIX"]["close"]
        global_data["vix_value"] = vix_val
        if vix_val >= 25.0:
            global_data["risk_level"] = "HIGH"
            global_data["risk_desc"] = f"글로벌 시장 변동성 패닉 (VIX {vix_val:.2f} >= 25). 위험 회피가 강력히 권장됩니다."
        elif vix_val >= 20.0:
            global_data["risk_level"] = "ELEVATED"
            global_data["risk_desc"] = f"글로벌 시장 변동성 확대 (VIX {vix_val:.2f} >= 20). 돌파 실패가 잦을 수 있으니 보수적으로 운용하십시오."
        elif vix_val < 14.0:
            global_data["risk_level"] = "LOW"
            global_data["risk_desc"] = f"글로벌 시장의 극도의 안정 상태 (VIX {vix_val:.2f} < 14). 적극적인 모멘텀 트레이딩이 유효합니다."
        else:
            global_data["risk_level"] = "MODERATE"
            global_data["risk_desc"] = f"글로벌 시장 변동성 정상 (VIX {vix_val:.2f}). 정상적인 전략 비중으로 운용 가능합니다."
            
    # Save to global_market.json
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    with open(os.path.join(save_dir, "global_market.json"), "w", encoding="utf-8") as f:
        json.dump(global_data, f, ensure_ascii=False, indent=4)
        
    return global_data

def _compute_regime_at_idx(df: pl.DataFrame, all_dates: pl.DataFrame, idx: int, vix_dict: dict = None) -> dict:
    latest_date = all_dates.row(idx)[0]
    date_20d_ago = all_dates.row(idx - 21)[0] if idx >= 21 else all_dates.row(0)[0]
    date_60d_ago = all_dates.row(idx - 61)[0] if idx >= 61 else all_dates.row(0)[0]
    date_200d_ago = all_dates.row(idx - 201)[0] if idx >= 201 else all_dates.row(0)[0]
    date_252d_ago = all_dates.row(idx - 253)[0] if idx >= 253 else all_dates.row(0)[0]
    date_50d_ago = all_dates.row(idx - 51)[0] if idx >= 51 else all_dates.row(0)[0]

    df_latest = df.filter(pl.col("Date") == latest_date).select(["Ticker", "Close", "Volume", "High", "Low"])
    df_20d = df.filter(pl.col("Date") == date_20d_ago).select(["Ticker", pl.col("Close").alias("Close_20D")])
    df_60d = df.filter(pl.col("Date") == date_60d_ago).select(["Ticker", pl.col("Close").alias("Close_60D")])

    df_high52 = (
        df.filter((pl.col("Date") >= date_252d_ago) & (pl.col("Date") <= latest_date))
        .group_by("Ticker")
        .agg(pl.col("High").max().alias("High_52W"))
    )
    df_ma200 = (
        df.filter((pl.col("Date") >= date_200d_ago) & (pl.col("Date") <= latest_date))
        .group_by("Ticker")
        .agg(pl.col("Close").mean().alias("MA_200"))
    )
    df_ma50 = (
        df.filter((pl.col("Date") >= date_50d_ago) & (pl.col("Date") <= latest_date))
        .group_by("Ticker")
        .agg(pl.col("Close").mean().alias("MA_50"))
    )
    df_vol = (
        df.filter((pl.col("Date") >= date_20d_ago) & (pl.col("Date") <= latest_date))
        .with_columns(
            ((pl.col("High") - pl.col("Low")) / pl.col("Close") * 100).alias("DailyRange")
        )
        .group_by("Ticker")
        .agg(pl.col("DailyRange").mean().alias("Avg_Range"))
    )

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
        return _default_regime()

    df_merged = df_merged.with_columns([
        ((pl.col("Close") / pl.col("Close_20D")) - 1).alias("Return_20D"),
        ((pl.col("Close") / pl.col("Close_60D")) - 1).alias("Return_60D"),
    ])

    above_ma200 = df_merged.filter(pl.col("Close") > pl.col("MA_200")).height
    golden_cross = df_merged.filter(pl.col("MA_50") > pl.col("MA_200")).height
    
    breadth_pct = (above_ma200 / total_stocks) * 100
    golden_pct = (golden_cross / total_stocks) * 100

    median_return_20d = df_merged.select(pl.col("Return_20D").median()).item()
    if median_return_20d is None: median_return_20d = 0.0
    median_return_60d = df_merged.select(pl.col("Return_60D").median()).item()
    if median_return_60d is None: median_return_60d = 0.0

    median_volatility = df_merged.select(pl.col("Avg_Range").median()).item()
    if median_volatility is None:
        median_volatility = 3.0

    try:
        near_high = df_merged.filter(
            pl.col("High_52W").is_not_null() &
            (pl.col("Close") >= pl.col("High_52W") * 0.95)
        ).height
        new_high_ratio = round(near_high / total_stocks * 100, 2)
    except Exception:
        new_high_ratio = 0.0

    try:
        p75_volatility = df_merged.select(
            pl.col("Avg_Range").quantile(0.75)
        ).item()
        if p75_volatility is None:
            p75_volatility = median_volatility
    except Exception:
        p75_volatility = median_volatility

    score = 0.0
    # A. 시장 폭 (30%)
    if breadth_pct >= 60:     score += 30
    elif breadth_pct >= 45:   score += 15
    elif breadth_pct >= 30:   score += 0
    elif breadth_pct >= 20:   score -= 15
    else:                     score -= 30

    # B. 모멘텀 (30%)
    momentum_combined = median_return_20d * 0.6 + median_return_60d * 0.4
    if momentum_combined > 0.03:      score += 30
    elif momentum_combined > 0.01:    score += 15
    elif momentum_combined > -0.01:   score += 0
    elif momentum_combined > -0.03:   score -= 15
    else:                             score -= 30

    # C. 변동성 (20%)
    if median_volatility < 2.0:       score += 20
    elif median_volatility < 3.5:     score += 8
    elif median_volatility < 5.0:     score -= 8
    else:                             score -= 20

    # D. 신고가 비율 (15%)
    if new_high_ratio >= 20:          score += 15
    elif new_high_ratio >= 10:        score += 7
    elif new_high_ratio >= 5:         score += 0
    elif new_high_ratio >= 2:         score -= 7
    else:                             score -= 15

    # E. 75백분위 변동성 (5%)
    if p75_volatility < 3.0:          score += 5
    elif p75_volatility < 5.0:        score += 0
    else:                             score -= 5

    # VIX 글로벌 변동성 페널티/보너스 적용
    latest_date_str = str(latest_date)[:10]
    vix_val = None
    vix_penalty = 0.0
    if vix_dict:
        vix_val = get_vix_on_or_before(latest_date_str, vix_dict)
        if vix_val is not None:
            if vix_val >= 25.0:
                vix_penalty = -25.0
            elif vix_val >= 20.0:
                vix_penalty = -12.0
            elif vix_val < 14.0:
                vix_penalty = 5.0
    score += vix_penalty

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

    latest_date_str = str(latest_date)[:10]

    return {
        "regime": regime,
        "strength": strength,
        "date": latest_date_str,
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
            "composite_score": round(score, 1),
            "vix_value": round(vix_val, 2) if vix_val is not None else None,
            "vix_penalty": vix_penalty
        }
    }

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

    vix_dict = fetch_vix_dict()
    fetch_global_market_status(vix_dict)

    latest_idx = all_dates.height - 1
    result = _compute_regime_at_idx(df, all_dates, latest_idx, vix_dict)

    # ── 히스토리 자동 생성 및 갱신 ──
    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    history_path = os.path.join(save_dir, "market_regime_history.json")

    # 60일치 국면 연산 (1회성 생성 또는 점진적 갱신)
    history = []
    if os.path.exists(history_path):
        try:
            with open(history_path, 'r', encoding='utf-8') as f:
                history = json.load(f)
        except Exception:
            history = []

    # 히스토리가 비었거나 유효하지 않으면 지난 60영업일 데이터 일괄 생성
    if not history or len(history) < 10:
        print("📊 [Market Regime] 히스토리 데이터 생성 중 (60영업일)...")
        history = []
        for idx in range(latest_idx - 59, latest_idx + 1):
            if idx >= 252:
                r = _compute_regime_at_idx(df, all_dates, idx, vix_dict)
                history.append(r)
    else:
        # 최신 결과가 히스토리의 마지막 결과 날짜와 다른 경우만 추가
        last_date = history[-1].get("date")
        if last_date != result["date"]:
            history.append(result)
            history = history[-120:]

    with open(history_path, 'w', encoding='utf-8') as f:
        json.dump(history, f, ensure_ascii=False, indent=4)

    # 개별 market_regime.json 저장
    regime_path = os.path.join(save_dir, "market_regime.json")
    with open(regime_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=4)

    regime = result["regime"]
    strength = result["strength"]
    breadth_pct = result["details"]["breadth_pct"]
    golden_pct = result["details"]["golden_cross_pct"]
    median_return_20d = result["details"]["median_return_20d"] / 100
    median_return_60d = result["details"]["median_return_60d"] / 100
    median_volatility = result["details"]["median_volatility"]
    new_high_ratio = result["details"]["new_high_ratio"]
    p75_volatility = result["details"]["p75_volatility"]
    score = result["details"]["composite_score"]
    advice = result["advice"]

    icon = {"BULL": "🟢", "SIDEWAYS": "🟡", "BEAR": "🔴"}[regime]
    print(f"\n{icon} 현재 시장 국면: {regime} (확신도: {strength}%)")
    print(f"  [A] MA_200 상방 종목 : {breadth_pct:.1f}%")
    print(f"      골든크로스 비율  : {golden_pct:.1f}%")
    print(f"  [B] 20일 중앙 수익률 : {median_return_20d*100:.2f}%")
    print(f"      60일 중앙 수익률 : {median_return_60d*100:.2f}%")
    print(f"  [C] 중앙 변동성      : {median_volatility:.2f}%")
    print(f"  [D] 52주 신고가 근접 : {new_high_ratio:.1f}%")
    print(f"  [E] 75%ile 변동성    : {p75_volatility:.2f}%")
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


def _calc_market_regime_for(df_market_filtered: pl.DataFrame, all_dates: pl.DataFrame, label: str, vix_dict: dict = None) -> dict:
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

        # VIX 글로벌 변동성 페널티/보너스 적용
        latest_date_str = str(latest_date)[:10]
        vix_val = None
        vix_penalty = 0.0
        if vix_dict:
            vix_val = get_vix_on_or_before(latest_date_str, vix_dict)
            if vix_val is not None:
                if vix_val >= 25.0:
                    vix_penalty = -25.0
                    signals.append(f"VIX 공포지수 위험 ({vix_val:.1f}) ❌")
                elif vix_val >= 20.0:
                    vix_penalty = -12.0
                    signals.append(f"VIX 공포지수 상승 ({vix_val:.1f}) ⚠️")
                elif vix_val < 14.0:
                    vix_penalty = 5.0
                    signals.append(f"VIX 공포지수 안정 ({vix_val:.1f}) ✅")
        score += vix_penalty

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
            "vix_value": round(vix_val, 2) if vix_val is not None else None,
            "vix_penalty": vix_penalty,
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

    vix_dict = fetch_vix_dict()

    df_kospi  = df.filter(pl.col("Market") == "KOSPI")
    df_kosdaq = df.filter(pl.col("Market") == "KOSDAQ")

    kospi_result  = _calc_market_regime_for(df_kospi,  all_dates, "KOSPI", vix_dict)
    kosdaq_result = _calc_market_regime_for(df_kosdaq, all_dates, "KOSDAQ", vix_dict)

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

