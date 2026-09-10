from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from app.database import get_db
from app.narrative.narrative_analyzer import NarrativeSignalAnalyzer
from app.narrative.weak_signal_detector import WeakSignalDetector
from app.narrative.narrative_graph import NarrativeGraphBuilder
from app.narrative.fusion_engine import NarrativeDataFusionEngine

router = APIRouter(prefix="/api/narrative", tags=["narrative"])

class ArticleAnalyzeRequest(BaseModel):
    title: str
    content: str
    source: str
    ticker: Optional[str] = ""

class FetchURLRequest(BaseModel):
    url: str

class FusionEvalRequest(BaseModel):
    signal_score: float
    weak_signal_strength: float
    target_date: Optional[str] = "2026-07-22"
    ticker: Optional[str] = ""

analyzer = NarrativeSignalAnalyzer()
detector = WeakSignalDetector()
graph_builder = NarrativeGraphBuilder()
fusion_engine = NarrativeDataFusionEngine()


@router.post("/fetch-url")
def fetch_url_endpoint(req: FetchURLRequest):
    """
    뉴스 기사 URL 링크를 받아 기사 제목, 매체명, 본문 텍스트를 자동으로 추출합니다.
    """
    from app.narrative.url_fetcher import ArticleURLFetcher
    try:
        fetcher = ArticleURLFetcher()
        result = fetcher.fetch_article(req.url)
        if "error" in result and not result.get("title"):
            raise HTTPException(status_code=400, detail=result["error"])
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"URL 기사 추출 중 오류 발생: {e}")


@router.post("/analyze")
def analyze_article_endpoint(req: ArticleAnalyzeRequest):
    """
    뉴스 기사 텍스트를 받아 17단계 Narrative Intelligence Analyst 기준에 맞춰 정성 분석합니다.
    """
    try:
        res = analyzer.analyze_article(req.title, req.content, req.source, req.ticker or "")
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Narrative analysis failed: {e}")


@router.get("/weak-signals")
def get_weak_signals_endpoint():
    """
    독립/소형 매체에서 감지된 약한 신호(Weak Signals) 및 내러티브 강화 타임라인을 조회합니다.
    """
    try:
        signals = detector.get_sample_weak_signals()
        return {
            "total_clusters": len(signals),
            "clusters": signals
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch weak signals: {e}")


@router.get("/graph")
def get_narrative_graph_endpoint(cluster_id: str = Query("AI_SEARCH_REVOLT")):
    """
    특정 서사 클러스터의 파급 효과 지식 그래프(Knowledge Graph) 노드 및 엣지 데이터를 조회합니다.
    """
    try:
        graph_data = graph_builder.build_narrative_graph(cluster_id)
        return graph_data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to build narrative graph: {e}")


@router.post("/fusion-eval")
def evaluate_fusion_endpoint(req: FusionEvalRequest, db: Session = Depends(get_db)):
    """
    Narrative Signal Score와 정량 Market Health Engine 상태를 결합하여 최종 자산 배분 가이드를 연산합니다.
    """
    from app.portfolio.market_health_engine import MarketHealthEngine
    from datetime import datetime
    
    try:
        t_date = datetime.strptime(req.target_date, "%Y-%m-%d").date()
    except ValueError:
        t_date = datetime.strptime("2026-07-22", "%Y-%m-%d").date()
        
    try:
        health_eng = MarketHealthEngine()
        # 최근 시장 건전성 연산
        mh_record = health_eng.run_market_health_check(db, t_date)
        
        details = mh_record.details_json if isinstance(mh_record.details_json, dict) else {}
        mh_score = details.get("health_score", 50.0)
        regime = mh_record.market_regime
        
        result = fusion_engine.evaluate_fusion(
            signal_score=req.signal_score,
            weak_signal_strength=req.weak_signal_strength,
            market_health_score=float(mh_score),
            market_regime=regime,
            target_ticker=req.ticker or ""
        )
        result["market_regime"] = regime
        result["market_health_score"] = round(float(mh_score), 1)
        return result
    except Exception as e:
        # Fallback if db empty or calculation fails
        result = fusion_engine.evaluate_fusion(
            signal_score=req.signal_score,
            weak_signal_strength=req.weak_signal_strength,
            market_health_score=50.0,
            market_regime="Constructive",
            target_ticker=req.ticker or ""
        )
        result["market_regime"] = "Constructive"
        result["market_health_score"] = 50.0
        return result


@router.get("/presets")
def get_presets_endpoint():
    """
    서사 분석 벤치마크 테스트를 위한 대표 기사 데모 프리셋을 반환합니다.
    """
    return [
        {
            "id": "preset_google_publisher",
            "name": "Google Publisher Exit & Open Web AI Shift (Signal Score 92점 ★★★★★)",
            "title": "Major Publishers Withdraw Content Agreements with Google Search",
            "source": "Semafor",
            "ticker": "GOOGL",
            "content": "Leading digital publishing consortiums have begun terminating content distribution agreements with Google, refusing to allow AI crawlers to index Open Web articles without direct licensing royalties. Inside sources confirm Google AI Search referral traffic to external websites has plummeted by over 20% in Q2."
        },
        {
            "id": "preset_nvlink_power",
            "name": "NVIDIA NVLink Interconnect & Data Center Transformer Bottleneck (Signal Score 88점 ★★★★☆)",
            "title": "Data Center Infrastructure Hits Power Transformer Delivery Lead-Time Wall",
            "source": "The Information",
            "ticker": "059300",
            "content": "Hyperscaler engineers report that high-density NVLink GPU cluster deployment is now bottlenecked by 3-year lead times on 100kW+ ultra-high voltage power transformers, forcing data center providers to secure specialized power equipment and high-bandwidth memory packaging years in advance."
        },
        {
            "id": "preset_google_eps",
            "name": "Google Q2 EPS 2% Beat (Noise Score 82점 ★)",
            "title": "Alphabet Reports Q2 Earnings: Revenue Up 14%, EPS Beats Consensus by 2%",
            "source": "CNBC",
            "ticker": "GOOGL",
            "content": "Alphabet Inc. announced its Q2 financial results today, reporting revenue of $84.7B, up 14% year-over-year. Diluted EPS came in at $1.89, slightly exceeding Wall Street consensus estimates of $1.85 per share."
        }
    ]

class ReportGenerateRequest(BaseModel):
    market_health: Dict[str, Any]
    candidates: List[Dict[str, Any]]

@router.post("/report")
def generate_analyst_report(req: ReportGenerateRequest):
    """
    시장 건전성 데이터와 스크리닝 종목 데이터를 기반으로 애널리스트 리포트(HTML)를 생성합니다.
    """
    try:
        from google import genai
    except ImportError:
        raise HTTPException(status_code=500, detail="google-genai package not installed")
        
    from app.config import GEMINI_API_KEY
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="Gemini API Key missing")
        
    client = genai.Client(api_key=GEMINI_API_KEY)
    
    prompt = f"""[ROLE]
너는 최고 수준의 수석 주식 애널리스트(Senior Quantitative Analyst)이다.
다음 제공된 '시장 건전성 데이터'와 'VCP/스테이지 돌파 스윙 종목 상위 10개' 데이터를 바탕으로,
전문적이고 신뢰감 있는 애널리스트 리포트를 작성해라.

리포트는 반드시 HTML 형식으로 작성하며, 다음 구조를 따라야 한다:
1. <div class="report-header"> : 보고서 제목 (예: "Investment OS 일일 시황 및 스윙 유망주 리포트") 및 생성 일자
2. <div class="market-overview"> : 시장 건전성 (Market Health) 분석. 현재 Regime, 점수, 그리고 이에 따른 자금 배분 전략을 상세히 서술할 것.
3. <div class="stock-picks"> : 스크리닝된 종목 리스트 리뷰. 상위 종목들의 RS 점수, VCP 상태 등을 짚어가며 왜 이 종목들이 유망한지 분석할 것.
4. 디자인이 깔끔하게 보이도록 적절한 <h2>, <h3>, <p>, <ul>, <li>, <strong> 태그를 활용할 것. 인라인 스타일 속성은 제외하고 태그 구조만 반환할 것.
코드블록(```html) 등은 제외하고 순수 HTML 텍스트만 리턴해라.

[Data]
- Market Health: {req.market_health}
- Screened Stocks (Top 10): {req.candidates}
"""
    
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        html_report = response.text.replace("```html", "").replace("```", "").strip()
        return {"report_html": html_report}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Report generation failed: {e}")
