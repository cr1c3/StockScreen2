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
import re
from collections import defaultdict
from config import DATA_DIR
from market_regime import load_regime
from swing_score import apply_portfolio_limits, MAX_POSITIONS

def fetch_naver_news_titles(ticker: str) -> list:
    import requests
    from bs4 import BeautifulSoup
    url = f"https://finance.naver.com/item/news_news.naver?code={ticker}"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Referer': f'https://finance.naver.com/item/main.naver?code={ticker}'
    }
    titles = []
    try:
        res = requests.get(url, headers=headers, timeout=5)
        soup = BeautifulSoup(res.text, 'html.parser')
        table = soup.find('table', {'class': 'type5'})
        if table:
            for a in table.find_all('a'):
                title = a.text.strip()
                if title and not title.startswith("관련뉴스") and not title.endswith("더보기") and not title.startswith("정보제공"):
                    titles.append(title)
    except Exception as e:
        print(f"⚠️ News fetch failed for {ticker}: {e}")
    return titles[:8]

def analyze_catalyst(ticker: str, titles: list) -> dict:
    import os
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    
    if api_key:
        try:
            import google.generativeai as genai
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-1.5-flash')
            
            titles_str = "\n".join(f"- {t}" for t in titles)
            prompt = f"""
            아래는 특정 주식 종목의 최근 뉴스 제목들입니다.
            이 뉴스들을 종합하여 기업 가치를 근본적으로 변화시킬 강력한 재료(Catalyst)가 있는지 분석하고 점수와 요약을 제공하십시오.
            
            [뉴스 제목 리스트]
            {titles_str}
            
            [반환 형식]
            JSON 형식으로만 반환하십시오. 다른 설명이나 마크다운 백틱(```json) 없이 순수 JSON만 반환해야 합니다:
            {{
                "score": 0~100 사이의 호재 점수 (강력한 수주, 특허, FDA승인, M&A 등은 80점 이상),
                "summary": "핵심 재료 및 호재 여부에 대한 1-2문장 요약",
                "star_rating": 1~5 사이의 별점 정수
            }}
            """
            response = model.generate_content(prompt)
            clean_text = response.text.replace("```json", "").replace("```", "").strip()
            res_json = json.loads(clean_text)
            return {
                "score": int(res_json.get("score", 50)),
                "summary": res_json.get("summary", "Gemini 분석 완료"),
                "star_rating": int(res_json.get("star_rating", 3))
            }
        except Exception as e:
            print(f"⚠️ Gemini API 분석 실패, 규칙 기반 분석으로 전환합니다: {e}")
            
    # 규칙 기반 폴백 분석
    high_keywords = ["공급계약", "수주", "인수합병", "M&A", "특허", "FDA", "임상 3상", "허가", "승인", "독점", "흑자전환", "최대실적", "협약", "개발", "깐부", "회동", "인수"]
    med_keywords = ["임상", "협력", "MOU", "진출", "상향", "성장", "흑자"]
    neg_keywords = ["유상증자", "횡령", "배임", "소송", "적자", "과징금", "경고", "지연"]
    
    score = 50
    high_matches = []
    med_matches = []
    neg_matches = []
    
    for title in titles:
        for kw in high_keywords:
            if kw in title:
                score += 15
                high_matches.append(kw)
        for kw in med_keywords:
            if kw in title:
                score += 5
                med_matches.append(kw)
        for kw in neg_keywords:
            if kw in title:
                score -= 15
                neg_matches.append(kw)
                
    score = max(0, min(100, score))
    
    if score >= 80:
        star_rating = 5
    elif score >= 65:
        star_rating = 4
    elif score >= 50:
        star_rating = 3
    elif score >= 30:
        star_rating = 2
    else:
        star_rating = 1
        
    summary_parts = []
    if high_matches:
        summary_parts.append(f"핵심 호재 키워드({', '.join(set(high_matches))})가 탐지되었습니다.")
    if med_matches and not high_matches:
        summary_parts.append(f"일반 호재 키워드({', '.join(set(med_matches))})가 탐지되었습니다.")
    if neg_matches:
        summary_parts.append(f"주의 키워드({', '.join(set(neg_matches))})가 탐지되어 리스크 관리가 필요합니다.")
    if not summary_parts:
        summary_parts.append("최근 특이할 만한 메이저 공시 및 돌발 호재 뉴스가 없습니다.")
        
    summary = " ".join(summary_parts)
    
    return {
        "score": score,
        "summary": summary,
        "star_rating": star_rating
    }

def enrich_catalyst_data(picks):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    def enrich_item(item):
        ticker = item["Ticker"]
        try:
            titles = fetch_naver_news_titles(ticker)
            analysis = analyze_catalyst(ticker, titles)
            item["CatalystScore"] = analysis["score"]
            item["CatalystSummary"] = analysis["summary"]
            item["CatalystStars"] = analysis["star_rating"]
        except Exception as e:
            print(f"⚠️ Enrich failed for {ticker}: {e}")
            item["CatalystScore"] = 50
            item["CatalystSummary"] = "최근 뉴스 수집 실패"
            item["CatalystStars"] = 3
        return item

    if not picks:
        return []

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(enrich_item, item) for item in picks]
        for fut in as_completed(futures):
            fut.result()
            
    return picks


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

    # 단기 매매 포트폴리오 (미너비니 VCP 중심)
    short_term_strategies = {
        "미너비니 VCP":       "champ_minervini.json"
    }

    # 장기 보유 포트폴리오 (Stage1→2 전환 스캐너 중심)
    long_term_strategies = {
        "Stage1→2 전환 스캐너": "champ_stage_transition.json"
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

    # 실시간 뉴스 및 Catalyst 모멘텀 데이터 분석 추가
    print("\n🔄 [Meta Score] 최종 선정 종목 실시간 뉴스 수집 및 Catalyst 모멘텀 분석 중...")
    short_term_picks = enrich_catalyst_data(short_term_picks)
    long_term_picks  = enrich_catalyst_data(long_term_picks)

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
