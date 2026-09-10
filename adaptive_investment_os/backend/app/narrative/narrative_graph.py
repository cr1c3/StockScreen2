from typing import Dict, Any, List

class NarrativeGraphBuilder:
    """
    서사의 시작점(Weak Signal / Trigger Event)부터 최종 밸류체인 및 수혜/피해 종목까지의
    파급 효과를 Knowledge Graph 구조로 시각화 및 노드/엣지 데이터로 연결하는 엔진
    """
    
    def __init__(self):
        pass

    def build_narrative_graph(self, cluster_id: str = "AI_SEARCH_REVOLT") -> Dict[str, Any]:
        """
        주어진 내러티브 클러스터에 대한 파급효과 지식 그래프(Knowledge Graph) 데이터를 구축합니다.
        """
        if cluster_id == "TRANSFORMER_POWER_CRISIS":
            nodes = [
                {"id": "n1", "label": "AI GPU Cluster Expand", "type": "Event", "desc": "NVIDIA Blackwell / Rubin 서버 랙 출하 폭발", "color": "#3b82f6"},
                {"id": "n2", "label": "100kW+ Rack Density", "type": "Technology", "desc": "랙 당 전력 소비 10kW -> 100kW로 10배 폭증", "color": "#8b5cf6"},
                {"id": "n3", "label": "Grid Power Bottleneck", "type": "Industry", "desc": "Hyperscaler 데이터센터 전력 수급 난항", "color": "#ef4444"},
                {"id": "n4", "label": "Ultra-High Voltage Transformer", "type": "SupplyChain", "desc": "초고압 변압기 리드타임 3년 돌파 및 수주 잔고 급증", "color": "#f59e0b"},
                {"id": "n5", "label": "HD현대일렉트릭 / LS 일렉트릭", "type": "Ticker", "desc": "변압기 사상 최대 실적 및 주도주 재평가", "color": "#10b981"},
                {"id": "n6", "label": "Nuclear / SMR Energy", "type": "SupplyChain", "desc": "24/7 기저 전원 공급을 위한 원전/SMR 계약", "color": "#06b6d4"}
            ]
            edges = [
                {"from": "n1", "to": "n2", "relation": "drives_density", "label": "전력밀도 폭증"},
                {"from": "n2", "to": "n3", "relation": "causes_bottleneck", "label": "전력망 병목"},
                {"from": "n3", "to": "n4", "relation": "requires_equipment", "label": "변압기 필수"},
                {"from": "n4", "to": "n5", "relation": "direct_beneficiary", "label": "수주 독점 (Winner)"},
                {"from": "n3", "to": "n6", "relation": "energy_shift", "label": "원전 전원 확보"}
            ]
        else: # Default: AI_SEARCH_REVOLT
            nodes = [
                {"id": "n1", "label": "Publisher Revolt", "type": "Event", "desc": "언론사/출판사의 Open Web 기사 크롤링 블록 선언", "color": "#ef4444"},
                {"id": "n2", "label": "Open Web Collapse", "type": "Industry", "desc": "전통 검색 트래픽 및 링크 기반 광고 모델 붕괴", "color": "#f59e0b"},
                {"id": "n3", "label": "AI Search Shift", "type": "Technology", "desc": "대화형/생성형 AI Assistant 중심 검색 재편", "color": "#3b82f6"},
                {"id": "n4", "label": "Inference Demand 10x", "type": "Technology", "desc": "검색 1회 당 컴퓨팅 추론 자원 소모 10배 급증", "color": "#8b5cf6"},
                {"id": "n5", "label": "Cloud CAPEX Expansion", "type": "Industry", "desc": "Google/Microsoft/Amazon의 인프라 투자 대폭 상향", "color": "#06b6d4"},
                {"id": "n6", "label": "HBM3E / HBM4 Memory", "type": "SupplyChain", "desc": "인퍼런스 메모리 병목 완화를 위한 HBM 수요 폭발", "color": "#10b981"},
                {"id": "n7", "label": "SK하이닉스 / 한미반도체", "type": "Ticker", "desc": "HBM 패키징 독점 공급 수혜 (Winner)", "color": "#10b981"},
                {"id": "n8", "label": "Data Center Power Supply", "type": "SupplyChain", "desc": "초고압 변압기 및 전력 망 과부하 발생", "color": "#f97316"},
                {"id": "n9", "label": "HD현대일렉트릭 / 원전", "type": "Ticker", "desc": "전력 설비 및 에너지 수혜 (Winner)", "color": "#10b981"}
            ]
            edges = [
                {"from": "n1", "to": "n2", "relation": "triggers", "label": "Open Web 붕괴"},
                {"from": "n2", "to": "n3", "relation": "accelerates", "label": "AI Search 전환"},
                {"from": "n3", "to": "n4", "relation": "causes", "label": "추론 수요 10배"},
                {"from": "n4", "to": "n5", "relation": "forces_capex", "label": "클라우드 투자 상향"},
                {"from": "n5", "to": "n6", "relation": "drives_hbm", "label": "HBM 탑재량 폭증"},
                {"from": "n6", "to": "n7", "relation": "beneficiary", "label": "HBM 대장주 수혜"},
                {"from": "n5", "to": "n8", "relation": "power_surge", "label": "전력 소비 급증"},
                {"from": "n8", "to": "n9", "relation": "beneficiary", "label": "전력망 대장주 수혜"}
            ]

        return {
            "cluster_id": cluster_id,
            "nodes": nodes,
            "edges": edges,
            "total_nodes": len(nodes),
            "total_edges": len(edges)
        }
