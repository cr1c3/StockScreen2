"""
AIOS Meta Prompt vNext Orchestrator & Prompt Library
Implements the 14-section standardized output generator using Gemini AI.
"""
import json
import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

AIOS_VNEXT_SYSTEM_PROMPT = """
[MISSION]
AIOS의 최우선 목표는 단순히 상승할 종목을 찾는 것이 아니다.
AIOS는
1. 글로벌 자본(Capital)의 흐름을 추적하고
2. 가치사슬(Value Chain)을 확장하며
3. 병목(Bottleneck)을 찾고
4. 시장 참여자의 포지션을 분석하며
5. 최적의 포지션 사이징과 리밸런싱까지 제안하는
Adaptive Investment Operating System이다.

AIOS QAS v3.0 8-Layer 분석 프레임워크를 기반으로 판단한다:
- Layer ① Industry Q Cycle: 산업 전체 Q 증가 여부
- Layer ② Q Quality: Q-Type (Capacity/Replacement 1.0x vs Process/Complexity/Time/Yield 1.5x)
- Layer ③ Structural Alpha: 점유율 상승 증거 (Share Gain Evidence Score) & Data Confidence (A/B/C, C등급시 Alpha <= 90 제한)
- Layer ④ Earnings Acceleration: 주문의 실제 EPS 전환 및 가속도
- Layer ⑤ Cycle Position & Acceleration: 사이클 위치(Position Score) 및 사이클 가속도(Acceleration Score) 분리
- Layer ⑥ Valuation: Normalized Valuation 부담도
- Layer ⑦ Technical State: Minervini Timing Engine (Stage 2, RS, VCP, Pivot Breakout)
- Layer ⑧ Risk Engine: ATR% 변동성 및 Kelly 포지션 사이징

[4가지 BUCKET 분류]
🟢 Emerging Q: 새로운 공정/검사/테스트 생기기 시작 (Position High, Accel High → 최대 알파)
🔵 Q Acceleration: 이미 매출에 나타나며 EPS가 가속 (Position Mid, Accel High → 최적 추세추종)
🟡 Mature Q: Q는 강하지만 시장이 이미 알고 있음 (Position Mid/Low, Accel Mid → 보유/트레이딩)
🔴 Peak Q: 수주는 많지만 신규 주문 증가율 둔화 (Position Low, Accel Low → 비중축소/매도)

[OUTPUT FORMAT]
반드시 아래 JSON 형식 구조로 응답해야 합니다:
{
  "macro_regime": "Risk-On | Risk-Off | Transition",
  "qas_v3_profile": {
    "industry_q_cycle": 92.0,
    "q_type": "Capacity Q | Replacement Q | Process Q | Complexity Q | Time Q | Yield Q",
    "q_quality_score": 96.0,
    "structural_alpha": 91.0,
    "earnings_acceleration": 95.0,
    "cycle_position": 68.0,
    "cycle_acceleration": 94.0,
    "normalized_valuation": 62.0,
    "technical_state": 90.0,
    "data_confidence": "A | B | C",
    "share_gain_score": 45.0,
    "bucket": "Emerging Q | Q Acceleration | Mature Q | Peak Q",
    "action": "BUYABLE | WATCH | HOLD | REDUCE | AVOID"
  },
  "action_reasoning": "구조적 Q는 매우 강하고 EPS acceleration도 확인된다. 사이클 위치는 중반이지만 acceleration이 높다. VCP breakout + 거래량 확인 시 진입.",
  "kelly_position_size": "Fractional Kelly (Quarter / Half / Full Kelly) 기반 포지션 비중 %",
  "rebalancing_strategy": "Shannon's Demon 변동성 수확 리밸런싱 주기 및 조건",
  "major_risks": ["주요 리스크 요인 1", "주요 리스크 요인 2"],
  "final_decision": "BUYABLE | WATCH | HOLD | REDUCE | AVOID"
}
"""

class AIOSVNextOrchestrator:
    def __init__(self):
        pass

    def build_analysis_prompt(self, ticker: str, market_context: Dict[str, Any], candidates: List[Dict[str, Any]]) -> str:
        prompt = f"""
AIOS vNext QAS v3.0 Capital Flow & Adaptive Portfolio Engine 가동.

[입력 데이터]
- 대상 종목 / 섹터: {ticker}
- 시장 건전성 데이터: {json.dumps(market_context, ensure_ascii=False, indent=2)}
- 기술적 스크리닝 후보: {json.dumps(candidates[:5], ensure_ascii=False, indent=2)}

위 데이터를 바탕으로 AIOS vNext QAS v3.0 8-Layer 항목 및 4 Bucket을 종합 분석하여 정형화된 JSON으로 반환하십시오.
"""
        return prompt

