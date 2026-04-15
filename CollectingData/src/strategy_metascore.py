"""
strategy_metascore.py — 메타스코어 v2 (포트폴리오 제약 + 국면별 최대 종목 수)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
개선 사항:
  1. 섹터 집중 한도: 단일 섹터 최대 2종목 (apply_portfolio_limits)
  2. 국면별 최대 동시 보유 종목 수: BULL=5, SIDEWAYS=3, BEAR=2
  3. meta_picks.json에 max_positions 필드 추가
  4. 포트폴리오 제약 적용 전/후 종목 수 출력
"""
import os
import json
from collections import defaultdict
from config import DATA_DIR
from market_regime import load_regime
from swing_score import apply_portfolio_limits, MAX_POSITIONS


def load_json(filepath):
    if os.path.exists(filepath):
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def calculate_meta_scores(strategy_files, weight_multiplier=1.0):
    """ 전략별 JSON 리스트를 돌면서 메타 득점 계산 """
    results = defaultdict(lambda: {
        "Name": "",
        "Ticker": "",
        "Sector": "기타",
        "Score": 0,
        "Reasons": [],
        "Sources_Count": 0
    })

    for strategy_name, filename in strategy_files.items():
        filepath = os.path.join(DATA_DIR, "strategy_results", filename)
        data = load_json(filepath)

        for item in data:
            ticker = item["Ticker"]
            rank = item.get("Rank", 30)

            if not results[ticker]["Name"]:
                results[ticker]["Name"] = item["Name"]
                results[ticker]["Ticker"] = ticker
                results[ticker]["Sector"] = item.get("Sector", "기타")

            rank_score = (31 - min(rank, 30))
            points = (30 + rank_score) * weight_multiplier

            if results[ticker]["Sources_Count"] > 0:
                points += 20

            results[ticker]["Score"] += points
            results[ticker]["Sources_Count"] += 1
            results[ticker]["Reasons"].append(f"{strategy_name} (Top {rank})")

    final_list = list(results.values())

    if final_list:
        max_score = max(x["Score"] for x in final_list)
        if max_score > 0:
            for x in final_list:
                normalized = 70 + (x["Score"] / max_score) * 29
                x["Score"] = int(normalized)

    final_list.sort(key=lambda x: x["Score"], reverse=True)
    return final_list[:10]  # 제약 적용 전 후보 10개 유지


def run_meta_scoring():
    print("=" * 60)
    print(" 🧠 메타스코어 v2 (포트폴리오 제약 + 다중 알고리즘 교차 검증)")
    print("=" * 60)

    # 시장 국면 로드
    regime_data = load_regime()
    regime = regime_data.get("regime", "SIDEWAYS")
    max_pos = MAX_POSITIONS.get(regime, 3)
    print(f"🌡️ 현재 시장 국면: {regime}  |  최대 동시 보유: {max_pos}종목")

    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    # 국면별 가중치 조정
    # ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    if regime == "BULL":
        short_weight = 1.2
        long_weight = 0.8
        print("  → [BULL] 단기 공격 전략 1.2x / 장기 방어 전략 0.8x")
    elif regime == "SIDEWAYS":
        short_weight = 1.0
        long_weight = 1.0
        print("  → [SIDEWAYS] 단기/장기 동일 가중치 1.0x")
    else:  # BEAR
        short_weight = 0.5
        long_weight = 1.5
        print("  → [BEAR] 단기 공격 전략 0.5x / 장기 방어 전략 1.5x")

    # 단기 매매 포트폴리오
    short_term_strategies = {
        "래리윌리엄스 돌파": "champ_larry.json",
        "미너비니 VCP":       "champ_minervini.json",
        "댄잔거 수급돌파":    "champ_zanger.json",
        "단기 폭발 스윙":     "swing_top30.json",
        "볼륨 RS 점돌파(JDL)": "champ_ryan_jdl.json"
    }

    # 장기 보유 포트폴리오
    long_term_strategies = {
        "주도 섹터 순환매":     "sector_rotation_top30.json",
        "윌리엄오닐 초강세(RS)": "champ_oneil.json",
        "K-퀀트 소형가치":      "champ_kquant.json"
    }

    # 1차: 메타스코어 계산 (후보 10개)
    short_term_picks_raw = calculate_meta_scores(short_term_strategies, short_weight)
    long_term_picks_raw  = calculate_meta_scores(long_term_strategies, long_weight)

    # ──────────────────────────────────────────────────
    # 2차: 포트폴리오 제약 적용
    #   - 섹터 집중 한도: 단일 섹터 최대 2종목
    #   - 국면별 최대 동시 보유 종목 수: BULL=5, SW=3, BEAR=2
    # ──────────────────────────────────────────────────
    short_term_picks = apply_portfolio_limits(short_term_picks_raw, regime=regime, max_per_sector=2)
    long_term_picks  = apply_portfolio_limits(long_term_picks_raw,  regime=regime, max_per_sector=2)

    print(f"\n  포트폴리오 제약 적용:")
    print(f"    - 가능 최대 보유 : {max_pos}종목 (국면: {regime})")
    print(f"    - 섹터 집중 한도 : 단일 섹터 ≤ 2종목")
    print(f"    - 단기 픽: 후보 {len(short_term_picks_raw)}개 → 제약 후 {len(short_term_picks)}개")
    print(f"    - 장기 픽: 후보 {len(long_term_picks_raw)}개 → 제약 후 {len(long_term_picks)}개")

    # 총 결과 종목 수 체크 → 시장 비관 구간 경고
    total_source_files = list(short_term_strategies.values()) + list(long_term_strategies.values())
    total_stocks_found = 0
    for filename in total_source_files:
        filepath = os.path.join(DATA_DIR, "strategy_results", filename)
        data = load_json(filepath)
        total_stocks_found += len(data)

    warning_msg = None
    if total_stocks_found < 10:
        warning_msg = (
            "⚠️ 전체 전략에서 총 10개 미만의 종목만 발견되었습니다. "
            "시장 비관 구간으로 판단되며, 전략적 관망(현금 보유)을 강력히 권장합니다."
        )
        print(f"\n{warning_msg}")

    if regime == "BEAR" and len(short_term_picks) == 0:
        warning_msg = (warning_msg or "") + " BEAR 국면에서 단기 조건을 충족하는 종목이 없습니다. 현금 100% 유지를 권장합니다."
        print("  ⚠️ BEAR 국면: 단기 매수 후보 없음 → 현금 보유 권장")

    meta_results = {
        "short_term": short_term_picks,
        "long_term":  long_term_picks,
        "regime":     regime,
        "regime_detail": regime_data,
        "max_positions": max_pos,
        "total_stocks_found": total_stocks_found,
        "warning": warning_msg
    }

    save_dir = os.path.join(DATA_DIR, "strategy_results")
    os.makedirs(save_dir, exist_ok=True)
    meta_path = os.path.join(save_dir, "meta_picks.json")

    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta_results, f, ensure_ascii=False, indent=4)

    print("\n✅ 단기 TOP 픽 :", [s["Name"] for s in short_term_picks])
    print("✅ 장기 TOP 픽 :", [l["Name"] for l in long_term_picks])
    print(f"\n  현재 시장 국면 [{regime}] 기준, 권장 동시 보유 종목 수: {max_pos}개")
    print(f"\n🚀 [단/장기 찐 주도주 압축 추출 및 {meta_path} 저장 완료]")


if __name__ == "__main__":
    run_meta_scoring()
