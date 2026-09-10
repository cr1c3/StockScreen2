from typing import Dict, Any, List
from datetime import datetime

class WeakSignalDetector:
    """
    소형/독립 매체(The Information, Semafor, Reddit 등)에서 발생하는 미세 신호를 감지하고
    메이저 매체(WSJ, Bloomberg 등)로 확산되는 내러티브 강화 과정을 추적하는 엔진
    """
    
    INDEPENDENT_SOURCES = ["The Information", "Semafor", "Reddit", "X/Twitter", "TechCrunch", "Substack"]
    MAJOR_SOURCES = ["WSJ", "Bloomberg", "FT", "CNBC", "Reuters"]

    def __init__(self):
        pass

    def evaluate_cluster_strength(self, sources: List[Dict[str, Any]], timeline: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        독립 매체 출현 횟수, 메이저 매체 교차 확인 횟수 및 타임라인 간격을 바탕으로
        약한 신호의 내러티브 강화 지수를 정밀 계산합니다.
        """
        indep_count = 0
        major_count = 0
        
        for s in sources:
            name = s.get("name", "")
            if any(indep in name for indep in self.INDEPENDENT_SOURCES):
                indep_count += 1
            elif any(maj in name for maj in self.MAJOR_SOURCES):
                major_count += 1
            else:
                indep_count += 1 # Default treat as niche/independent

        total_mentions = indep_count + major_count
        
        # Strength Score Algorithm
        # 1. 독립 매체 가중치 (미세 신호 포착력): 개당 15점 (최대 45점)
        # 2. 메이저 매체 교차 검증 가중치: 개당 20점 (최대 40점)
        # 3. 타임라인 응축도 가중치: 타임라인 3개 이상 시 +15점
        indep_score = min(45.0, indep_count * 15.0)
        major_score = min(40.0, major_count * 20.0)
        timeline_bonus = 15.0 if len(timeline) >= 3 else (len(timeline) * 5.0)
        
        total_strength = min(100.0, indep_score + major_score + timeline_bonus)

        # Status Decision
        if total_strength < 35.0:
            status = "Emerging" # 발생 초기 미세 신호
            status_desc = "🌱 [Emerging Signal] 독립 매체/커뮤니티 중심 미세 신호 최초 포착 단계"
        elif total_strength < 70.0:
            status = "Amplifying" # 내러티브 확장 단계 (최적의 서사 투자 타점!)
            status_desc = "🔥 [Amplifying Narrative] 소형 매체 연속 포착 및 독립 매체 간 교차 확인 완료! (핵심 투자 타점)"
        elif total_strength < 90.0:
            status = "Mainstream" # 메이저 매체 확산 완료 단계
            status_desc = "📢 [Mainstream Consensus] WSJ/Bloomberg 등 메이저 매체 확산 및 수급 반영 진행 중"
        else:
            status = "PricedIn" # 이미 주가에 완전 반영된 단계
            status_desc = "⚠️ [Priced In] 시장 주가 및 실적에 완벽히 선반영 완료 (Noise 가능성 주의)"

        return {
            "strength_score": round(total_strength, 1),
            "status": status,
            "status_desc": status_desc,
            "independent_source_count": indep_count,
            "major_source_count": major_count,
            "total_mentions": total_mentions,
            "cross_media_validated": indep_count >= 2
        }

    def get_sample_weak_signals(self) -> List[Dict[str, Any]]:
        """
        시스템 초기 가동 시 제공되는 실시간 약한 신호(Weak Signals) 트래킹 샘플 데이터
        """
        return [
            {
                "narrative_cluster_id": "AI_SEARCH_REVOLT",
                "cluster_name": "Publisher Revolt & Open Web AI Search Shift",
                "initial_detection_date": "2026-02-10",
                "latest_update_date": "2026-07-20",
                "sources": [
                    {"name": "Semafor", "date": "2026-02-10", "title": "Media executives form coalition to block AI scrapers"},
                    {"name": "The Information", "date": "2026-04-15", "title": "Google AI Overviews lead to 15% drop in publisher web traffic"},
                    {"name": "Reddit /r/technology", "date": "2026-05-20", "title": "Publishers shutting down RSS feeds for AI crawlers"},
                    {"name": "WSJ", "date": "2026-07-20", "title": "Top publishers demand licensing deals as AI search rewrites the web"}
                ],
                "timeline": [
                    {"date": "2026-02-10", "event": "Semafor: 주요 미디어 컨소시엄, AI 크롤러 블록 선언 (Weak Signal 최초 포착)"},
                    {"date": "2026-04-15", "event": "The Information: AI Search 유료 웹 트래픽 15% 감소 확인 (독립 매체 교차 검증)"},
                    {"date": "2026-05-20", "event": "Reddit/X: 소형 미디어의 Open Web 탈출 및 캡티브 데이터베이스 전환 가속화"},
                    {"date": "2026-07-20", "event": "WSJ 메이저 보도: 언론사-Google 직접 라이선스 분쟁 수면 위 부상 (Mainstream 확산)"}
                ],
                "evaluation": self.evaluate_cluster_strength(
                    sources=[{"name": "Semafor"}, {"name": "The Information"}, {"name": "Reddit"}, {"name": "WSJ"}],
                    timeline=[{"event": "1"}, {"event": "2"}, {"event": "3"}, {"event": "4"}]
                ),
                "supply_chain_link": "AI Search → Inference Demand Explosion → HBM3E/HBM4 → SK하이닉스 / 한미반도체 → 변압기 / 원전"
            },
            {
                "narrative_cluster_id": "TRANSFORMER_POWER_CRISIS",
                "cluster_name": "AI Cluster Interconnect & Transformer Bottleneck",
                "initial_detection_date": "2026-03-01",
                "latest_update_date": "2026-07-21",
                "sources": [
                    {"name": "Reddit /r/sysadmin", "date": "2026-03-01", "title": "High voltage transformer lead times stretch to 3 years"},
                    {"name": "The Information", "date": "2026-05-12", "title": "Hyperscaler data center buildouts hit power grid bottleneck"},
                    {"name": "Bloomberg", "date": "2026-07-21", "title": "Power equipment makers report record backlogs driven by AI demands"}
                ],
                "timeline": [
                    {"date": "2026-03-01", "event": "Reddit 엔지니어 커뮤니티: 초고액 변압기 리드타임 3년 돌파 소식 게재"},
                    {"date": "2026-05-12", "event": "The Information: 데이터센터 전력 할당 지연으로 랙 출하 연기 포착"},
                    {"date": "2026-07-21", "event": "Bloomberg: 전력 설비 제조사 수주 잔고 사상 최대치 갱신 (Mainstream 수급 확인)"}
                ],
                "evaluation": self.evaluate_cluster_strength(
                    sources=[{"name": "Reddit"}, {"name": "The Information"}, {"name": "Bloomberg"}],
                    timeline=[{"event": "1"}, {"event": "2"}, {"event": "3"}]
                ),
                "supply_chain_link": "AI Data Center CAPEX → 100kW+ Power Density → Ultra High Voltage Transformer → HD현대일렉트릭 / LS 일렉트릭"
            }
        ]
