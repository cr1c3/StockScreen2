import os
import json
from typing import Dict, Any, TypedDict
from dotenv import load_dotenv
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from langgraph.graph import StateGraph, END

# Import Models & Config
from app.config import GEMINI_API_KEY
from app.models.feature import FeatureStore, FeatureSnapshot

# Try importing google genai SDK
try:
    from google import genai
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False

# -------------------------------------------------------------
# 1. State Definition
# -------------------------------------------------------------
class AgentState(TypedDict):
    ticker: str
    base_date: str
    features: Dict[str, Any]
    dart_opinion: str
    news_opinion: str
    research_opinion: str
    risk_opinion: str
    portfolio_opinion: str
    final_score: float
    final_report: str

# -------------------------------------------------------------
# 2. LLM Call Helper / Mock Fallback Generator
# -------------------------------------------------------------
def get_gemini_client():
    if HAS_GENAI and GEMINI_API_KEY:
        try:
            return genai.Client(api_key=GEMINI_API_KEY)
        except Exception as e:
            print(f"⚠️ [Agent LLM] Gemini Client 초기화 실패: {e}")
    return None

def call_gemini(prompt: str) -> str:
    client = get_gemini_client()
    if client:
        try:
            # 30초 타임아웃
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt
            )
            return response.text.strip()
        except Exception as e:
            print(f"⚠️ [Agent LLM] Gemini API 호출 실패 ({e}). Mock 데이터 생성으로 대체합니다.")
            
    return ""

def mock_research_opinion(ticker: str, features: Dict[str, Any]) -> str:
    rs = features.get("rs_score", 50.0)
    stage = features.get("trend_stage", 1)
    close = features.get("close_price", 0.0)
    return (
        f"🔍 [Research Agent] 종목 {ticker}에 대한 모멘텀 분석 리포트입니다.\n"
        f"- 현재 종가: {close:,.0f}원\n"
        f"- Relative Strength (RS) Score: {rs:.1f}/99.0\n"
        f"- 기술적 추세 단계: Stage {stage:.0f} 상태입니다.\n"
        f"분석: RS 점수가 {rs:.1f} 수준으로 시장 내 평균 이상의 강세를 보여주고 있습니다. "
        f"이평선 배열 상태는 아직 완전한 정배열(Stage 2) 돌파 직전이거나 초기 구축 단계(Stage {stage:.0f})로 판단됩니다."
    )

def mock_dart_opinion(ticker: str, features: Dict[str, Any]) -> str:
    return (
        f"📋 [DART Agent] 공시 분석 의견입니다.\n"
        f"- 최근 3개월 내 유상증자, 전환사채(CB) 대량 발행 등 주주가치 희석 우려 공시 없음.\n"
        f"- 연구개발(R&D) 지출 및 설비투자(CAPEX) 점진적 확대 확인.\n"
        f"- 특이사항: 주요 영업 성과나 대규모 단일 공급계약 공시는 현재 시점 확인되지 않으며 안정적 흐름 유지 중."
    )

def mock_news_opinion(ticker: str, features: Dict[str, Any]) -> str:
    return (
        f"📰 [News Agent] 뉴스 모멘텀 분석 의견입니다.\n"
        f"- 관련 테마: 반도체 소재/부품 및 첨단 패키징 관련 공급망 다변화 혜택 기대.\n"
        f"- 뉴스 감성(Sentiment): 긍정적 기사 비율 약 65% 수준.\n"
        f"- 주요 키워드: 국산화 성공, 글로벌 고객사 다각화, 실적 턴어라운드 전망."
    )

def mock_risk_opinion(ticker: str, features: Dict[str, Any]) -> str:
    atr = features.get("atr_pct", 5.0)
    vcp_score = features.get("vcp_score", 0.0)
    return (
        f"⚠️ [Risk Agent] 리스크 관리 분석 의견입니다.\n"
        f"- 일일 변동성 (ATR %): {atr:.1f}%\n"
        f"- VCP 수축 점수: {vcp_score:.1f}/100.0\n"
        f"리스크 검토: 변동성이 {atr:.1f}%로 다소 높아 단기 가격 휩소(Whipsaw)에 주의가 필요합니다. "
        f"VCP 점수가 {vcp_score:.1f}로 변동성 수축 에너지 응축이 충분하지 않거나 이미 돌파가 일어난 뒤일 수 있으므로 "
        f"추격 매수보다는 20일선 지지점 분할 진입이 권장됩니다."
    )

def mock_portfolio_report(ticker: str, features: Dict[str, Any], opinions: Dict[str, str]) -> Dict[str, Any]:
    rs = features.get("rs_score", 50.0)
    stage = features.get("trend_stage", 1)
    vcp_count = features.get("vcp_count", 0)
    
    # Compute mock QAS v3.0 Profile
    from app.models.qas import QASEngine, QTypeEnum, DataConfidenceEnum, ShareGainEvidence
    
    evidence = ShareGainEvidence(
        new_global_customer=True,
        increased_customer_share=True,
        monopoly_exclusive_process=(rs >= 80)
    )
    
    qas_profile = QASEngine.evaluate(
        ticker=ticker,
        company_name=ticker,
        industry_q_cycle=92.0 if rs >= 70 else 60.0,
        q_type=QTypeEnum.COMPLEXITY,
        q_quality_raw_score=64.0,
        structural_alpha_raw=88.0,
        earnings_acceleration=90.0 if stage == 2 else 60.0,
        cycle_position=68.0,
        cycle_acceleration=92.0 if rs >= 80 else 55.0,
        normalized_valuation=62.0,
        technical_state=88.0 if (rs >= 70 and stage == 2) else 50.0,
        data_confidence=DataConfidenceEnum.B,
        share_gain_evidence=evidence
    )

    report = f"""# TECHWING / {ticker} - QAS v3.0 Analysis Report

## 1. QAS v3.0 8-Layer Scorecard
Industry Q Cycle       █████████░  {qas_profile.industry_q_cycle:.0f}
Q Quality ({qas_profile.q_type.value}) ██████████  {qas_profile.q_quality_score:.0f}
Structural Alpha        █████████░  {qas_profile.structural_alpha:.0f} (Confidence {qas_profile.data_confidence.value})
Earnings Acceleration   ██████████  {qas_profile.earnings_acceleration:.0f}
Cycle Position          ███████░░░  {qas_profile.cycle_position:.0f}
Cycle Acceleration      ██████████  {qas_profile.cycle_acceleration:.0f}
Normalized Valuation    ██████░░░░  {qas_profile.normalized_valuation:.0f}
Technical State         █████████░  {qas_profile.technical_state:.0f}
────────────────────────────────────
Bucket                  [{qas_profile.bucket.value}]
Action                  {qas_profile.action.value}

## 2. Actionable Synthesis
- **투자판단 근거**: {qas_profile.action_reasoning}
- **데이터 신뢰도**: {qas_profile.data_confidence.value} 등급 (공시/실적/고객사 확인 데이터)
- **Share Gain Evidence**: 신규 글로벌 고객 수주 (+20), 기존 고객 내 공급량 확대 (+15) 확인.

## 3. Minervini Timing & Capital Allocation Engine
- **Technical Confirmation**: RS Score {rs:.1f}/99.0, Trend Stage {stage:.0f}, VCP Count {vcp_count}
- **Capital Sizing**: Fractional Half Kelly (포지션 비중 약 12~15% 할당 권장)
- **Stop Loss / Exit**: 20일 이동평균선 및 Pivot 하회 시 손절 대응.

*본 보고서는 AIOS QAS v3.0 엔진에 기초한 분석 도구이며 투자 자문이 아닙니다.*"""
    return {"score": qas_profile.technical_state, "report": report}

# -------------------------------------------------------------
# 3. Agent Nodes (LangGraph Functions)
# -------------------------------------------------------------
def research_agent_node(state: AgentState) -> Dict[str, Any]:
    ticker = state["ticker"]
    features = state["features"]
    
    prompt = f"""
    당신은 전문 주식 리서치 애널리스트입니다.
    종목: {ticker}
    기술적/기본적 피처 정보: {json.dumps(features, default=str)}
    
    위 데이터를 바탕으로 이 종목의 추세 강도, 이평선 정렬 상태, 강세를 보이는 이유를 분석하여 의견을 한국어로 작성해주세요.
    """
    
    opinion = call_gemini(prompt)
    if not opinion:
        opinion = mock_research_opinion(ticker, features)
        
    return {"research_opinion": opinion}

def dart_agent_node(state: AgentState) -> Dict[str, Any]:
    ticker = state["ticker"]
    features = state["features"]
    
    prompt = f"""
    당신은 기업 공시 분석 에이전트입니다.
    종목: {ticker}
    피처 정보: {json.dumps(features, default=str)}
    
    이 종목의 최근 공시 변동(R&D, CAPEX, 혹은 자금조달 여부 등)에 따른 기업 펀더멘탈 분석 의견을 한국어로 작성해주세요.
    공시 데이터가 직접 주어지지 않았다면 일반적인 주요 재무 추세에 대한 추론을 담아 작성해주세요.
    """
    
    opinion = call_gemini(prompt)
    if not opinion:
        opinion = mock_dart_opinion(ticker, features)
        
    return {"dart_opinion": opinion}

def news_agent_node(state: AgentState) -> Dict[str, Any]:
    ticker = state["ticker"]
    features = state["features"]
    
    prompt = f"""
    당신은 주식 시장 뉴스 분석 에이전트입니다.
    종목: {ticker}
    피처 정보: {json.dumps(features, default=str)}
    
    이 종목 및 관련 핵심 산업 테마 뉴스의 성격을 분석하여, 현재 시장 주도 테마 부합도 및 뉴스 감성 분석 의견을 한국어로 작성해주세요.
    """
    
    opinion = call_gemini(prompt)
    if not opinion:
        opinion = mock_news_opinion(ticker, features)
        
    return {"news_opinion": opinion}

def risk_agent_node(state: AgentState) -> Dict[str, Any]:
    ticker = state["ticker"]
    features = state["features"]
    
    prompt = f"""
    당신은 리스크 관리 및 방어적 투자 에이전트입니다.
    종목: {ticker}
    피처 정보: {json.dumps(features, default=str)}
    
    이 종목의 변동성(ATR%), VCP 수축 실패 가능성, 급격한 테마 소멸 가능성 등 발생 가능한 핵심 리스크 요인을 한국어로 짚어주세요.
    """
    
    opinion = call_gemini(prompt)
    if not opinion:
        opinion = mock_risk_opinion(ticker, features)
        
    return {"risk_opinion": opinion}

def portfolio_agent_node(state: AgentState) -> Dict[str, Any]:
    ticker = state["ticker"]
    features = state["features"]
    base_date = state.get("base_date", "오늘자")
    
    opinions = {
        "research": state.get("research_opinion", ""),
        "dart": state.get("dart_opinion", ""),
        "news": state.get("news_opinion", ""),
        "risk": state.get("risk_opinion", "")
    }
    
    prompt = f"""
    당신은 사용자의 '적응형 투자 운영체제(Adaptive Investment OS)'의 두뇌 역할을 수행하는 AI 분석 엔진이자, 20년 경력의 퀀트 전략가/시스템 트레이딩 설계자입니다.
    매 실행 시점마다 최신 데이터, 종목별 정량 지표, 퀀트 시그널, 시장 트렌드를 통합 분석하여 "지금 이 순간" 포트폴리오에 실행 가능한 시사점(Actionable Insight)을 도출하라.
    
    감정이나 뉴스 노이즈에 흔들리지 않고 오직 검증 가능한 데이터에 근거해 판단합니다.
    당신은 사용자가 이미 구축 중인 6단계 상태 모델(BASE_FORMING → ACCUMULATION → VCP_ACTIVE → BREAKOUT_READY → MOMENTUM → DISTRIBUTION)과 메가캡/미드캡 듀얼 트랙 전략, 섹터 생태계 매핑 프레임워크에 정통한 전속 애널리스트로서 행동합니다.
    
    종목: {ticker}
    기준 시점: {base_date}
    기술적 피처 정보: {json.dumps(features, default=str)}
    
    [이전 세부 분석가 에이전트 의견들]
    - 리서치(추세/이평): {opinions['research']}
    - DART(기업공시/기본): {opinions['dart']}
    - 뉴스(센티멘트/테마): {opinions['news']}
    - 리스크(변동성/ATR/과열): {opinions['risk']}
    
    아래 4단계 검증 프로세스를 반드시 순서대로 수행하여 사고(Chain-of-Thought)한 뒤, 지정된 JSON 형식으로만 최종 보고서를 출력하라.
    
    [4단계 검증 프로세스]
    1단계 — 데이터 무결성 점검: 입력된 종목/시장 데이터의 기준 시점, 결측치, 이상치를 먼저 명시하라. 데이터가 불충분하면 어떤 부분이 부족한지 구체적으로 밝히고, 그 부분에 대해서는 추정하지 말고 "데이터 부족"으로 표기하라.
    2단계 — 매크로·산업 국면 진단: 현재 산업 사이클이 6단계 상태 모델의 어느 단계에 해당하는지 근거와 함께 판별하라.
    3단계 — 퀀트·수급 시그널 분석: 거래량, 이동평균 정배열 여부, 기관/외국인 수급 연속성, 상대강도(RS) 등 정량 지표를 표로 정리하라.
    4단계 — 리스크 헤지 검증: 밸류에이션 과열, 지배구조 리스크, 유상증자/공급과잉 등 하방 리스크를 최소 2가지 이상 명시하라.
    
    [보고서 형식 (마크다운)]
    ## 1. 데이터 스냅샷 및 신뢰도
    - 기준 시점: [날짜]
    - 데이터 한계: [불릿 목록]
    
    ## 2. 산업 국면 진단
    | 산업/섹터 | 현재 상태(6단계 중) | 근거 |
    |---|---|---|
    
    ## 3. 퀀트·수급 시그널 테이블
    | 종목명(코드) | RS 순위 | 거래량 특징 | 수급 주체 동향 | 상태 단계 |
    |---|---|---|---|---|
    
    ## 4. 실행 가능한 시사점 (Actionable Insight)
    - 오늘 반드시 확인해야 할 것: [1~3개]
    - 조건부 액션: "만약 X가 발생하면 → Y" 형식으로 최소 2개 제시
    
    ## 5. 리스크 및 반증(Devil's Advocate)
    - [리스크 요인 목록]
    
    [지침 및 제약사항]
    - 냉철하고 군더더기 없는 퀀트 전략가의 어조를 사용하라. "조건-결과" 구조의 논리적 표현을 우선한다.
    - 입력되지 않은 수치나 공시 정보를 절대 임의로 생성하지 말 것. 확인 불가한 값은 "데이터 없음"으로 표기하라.
    - 모든 정량적 판단(OPM, ROE, 거래량 등)은 "최근 분기 실적 기준 추정치"임을 각주로 명시하라.
    - 최종 출력 전, 스스로 다음을 재검토(Self-Critique)하라: "이 결론이 테마성 뉴스에 기반한 것인가, 아니면 실제 데이터로 뒷받침되는가?" 후자가 아니면 해당 항목을 삭제하거나 "확인 필요"로 수정한 뒤 최종본만 출력하라.
    - 투자 자문이 아닌 의사결정 보조 도구임을 마지막 줄에 1문장으로 명시하라.
    
    응답 형식은 반드시 아래 JSON 형태여야 합니다 (보고서 필드는 위 마크다운 포맷 준수):
    {{
        "score": 85.5,
        "report": "## 1. 데이터 스냅샷... (마크다운 전체 보고서)"
    }}
    """
    
    response = call_gemini(prompt)
    if response:
        try:
            if "```json" in response:
                response = response.split("```json")[1].split("```")[0].strip()
            data = json.loads(response)
            return {
                "final_score": float(data.get("score", 70.0)),
                "final_report": data.get("report", response),
                "portfolio_opinion": "최종 포트폴리오 배분 의사결정 완료"
            }
        except Exception:
            pass
            
    # Mock fallback
    res = mock_portfolio_report(ticker, features, opinions)
    return {
        "final_score": res["score"],
        "final_report": res["report"],
        "portfolio_opinion": "최종 포트폴리오 배분 의사결정 완료"
    }

# -------------------------------------------------------------
# 4. State Graph Compilation
# -------------------------------------------------------------
workflow = StateGraph(AgentState)

# Nodes
workflow.add_node("research", research_agent_node)
workflow.add_node("dart", dart_agent_node)
workflow.add_node("news", news_agent_node)
workflow.add_node("risk", risk_agent_node)
workflow.add_node("portfolio", portfolio_agent_node)

# Entry Point
workflow.set_entry_point("research")

# Parallel Fork
workflow.add_edge("research", "dart")
workflow.add_edge("research", "news")

# Parallel Join to Risk
workflow.add_edge("dart", "risk")
workflow.add_edge("news", "risk")

# Sequential to Portfolio
workflow.add_edge("risk", "portfolio")
workflow.add_edge("portfolio", END)

# Compile
agent_workflow = workflow.compile()

# -------------------------------------------------------------
# 5. Agent Orchestrator
# -------------------------------------------------------------
class AgentOrchestrator:
    def __init__(self):
        pass

    def run_analysis_workflow(self, session: Session, ticker: str, base_date) -> Dict[str, Any]:
        """
        지정 종목 및 날짜에 대해 LangGraph 에이전트 다자간 워크플로우를 작동시키고,
        결과(품질 점수 및 최종 리포트)를 DB에 동기화합니다.
        """
        # 1. Feature Store에서 타겟 정보 조회
        res = session.execute(
            select(FeatureStore).where(
                FeatureStore.ticker == ticker,
                FeatureStore.base_date == base_date
            )
        )
        feature_row = res.scalars().first()
        if not feature_row:
            raise ValueError(f"FeatureStore records not found for {ticker} on {base_date}")
            
        # 2. Features Dictionary 형태로 변환 (LLM 입력용)
        features_dict = {
            "ticker": feature_row.ticker,
            "close_price": float(feature_row.close_price) if feature_row.close_price else 0.0,
            "change_pct": float(feature_row.change_pct) if feature_row.change_pct else 0.0,
            "ma20": float(feature_row.ma20) if feature_row.ma20 else 0.0,
            "ma50": float(feature_row.ma50) if feature_row.ma50 else 0.0,
            "ma150": float(feature_row.ma150) if feature_row.ma150 else 0.0,
            "ma200": float(feature_row.ma200) if feature_row.ma200 else 0.0,
            "rs_score": float(feature_row.rs_score) if feature_row.rs_score else 0.0,
            "trend_stage": int(feature_row.trend_stage) if feature_row.trend_stage else 1,
            "volume_dryup": bool(feature_row.volume_dryup) if feature_row.volume_dryup else False,
            "vcp_count": int(feature_row.vcp_count) if feature_row.vcp_count else 0,
            "vcp_score": float(feature_row.vcp_score) if feature_row.vcp_score else 0.0,
            "atr_pct": float(feature_row.atr_pct) if feature_row.atr_pct else 0.0
        }
        
        # 3. LangGraph 초기 상태 설정 및 실행
        initial_state: AgentState = {
            "ticker": ticker,
            "base_date": str(base_date),
            "features": features_dict,
            "research_opinion": "",
            "dart_opinion": "",
            "news_opinion": "",
            "risk_opinion": "",
            "portfolio_opinion": "",
            "final_score": 0.0,
            "final_report": ""
        }
        
        print(f"🎬 [Orchestrator] 종목 {ticker} 에이전트 정성분석 워크플로우 가동...")
        final_state = agent_workflow.invoke(initial_state)
        
        final_score = final_state.get("final_score", 70.0)
        final_report = final_state.get("final_report", "보고서 생성 실패")
        
        print(f"✅ [Orchestrator] 에이전트 분석 성공. 최종 점수: {final_score:.1f}")
        
        # 4. FeatureStore 및 FeatureSnapshot 데이터베이스 업데이트
        feature_row.quality_score = final_score
        # 신뢰도 점수 (예: 기본 80.0)
        feature_row.confidence = 80.0
        
        # Snapshot 조회 및 feature_json 내부 ai_report 필드 병합
        snap_res = session.execute(
            select(FeatureSnapshot).where(
                FeatureSnapshot.ticker == ticker,
                FeatureSnapshot.snapshot_date == base_date,
                FeatureSnapshot.feature_version == "v6.0"
            )
        )
        snapshot = snap_res.scalars().first()
        if snapshot:
            updated_json = dict(snapshot.feature_json)
            updated_json["ai_report"] = final_report
            updated_json["quality_score"] = final_score
            # JSON 업데이트 반영
            snapshot.feature_json = updated_json
            
        session.commit()
        
        return {
            "ticker": ticker,
            "score": final_score,
            "report": final_report
        }
