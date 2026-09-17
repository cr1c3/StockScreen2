from enum import Enum
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field

class NodeTypeEnum(str, Enum):
    EVENT = "Event"
    INDUSTRY = "Industry"
    CONSTRAINT = "Constraint"
    BOTTLENECK = "Bottleneck"
    VARIABLE = "Variable"
    COMPANY = "Company"

@dataclass
class GraphNode:
    id: str
    name: str
    node_type: NodeTypeEnum
    description: str = ""
    ticker: Optional[str] = None
    metrics: Dict[str, Any] = field(default_factory=dict)

@dataclass
class GraphEdge:
    source: str
    target: str
    relation: str
    weight: float = 1.0

class ConstraintKnowledgeGraph:
    """
    QAS v4.0 Constraint-Driven Knowledge Graph
    경로: Event -> Industry -> Constraint -> Bottleneck -> Variable -> Company
    """
    def __init__(self):
        self.nodes: Dict[str, GraphNode] = {}
        self.edges: List[GraphEdge] = []
        self._adj: Dict[str, List[GraphEdge]] = {}
        self._reverse_adj: Dict[str, List[GraphEdge]] = {}
        self._build_default_seed_graphs()

    def add_node(self, node: GraphNode):
        self.nodes[node.id] = node
        if node.id not in self._adj:
            self._adj[node.id] = []
        if node.id not in self._reverse_adj:
            self._reverse_adj[node.id] = []

    def add_edge(self, source: str, target: str, relation: str, weight: float = 1.0):
        edge = GraphEdge(source=source, target=target, relation=relation, weight=weight)
        self.edges.append(edge)
        if source not in self._adj:
            self._adj[source] = []
        self._adj[source].append(edge)
        if target not in self._reverse_adj:
            self._reverse_adj[target] = []
        self._reverse_adj[target].append(edge)

    def _build_default_seed_graphs(self):
        """
        QAS v4.0 핵심 3대 실사례 시드 그래프 탑재:
        1) HBM 반도체 패키징 (테크윙, 와이씨)
        2) AI 전력망 인프라 (HD현대일렉트릭, 효성중공업, 제룡전기)
        3) 지정학적 톤마일 해운 (BWET, STX그린로지스)
        """
        # ==========================================
        # 1. HBM 패키징 & 테스트 시간 병목 그래프
        # ==========================================
        self.add_node(GraphNode(
            id="event:ai_hyperscaler_capex",
            name="AI Hyperscaler CAPEX 급증",
            node_type=NodeTypeEnum.EVENT,
            description="빅테크 AI 데이터센터 및 GPU(Blackwell/Rubin) 수요 가속"
        ))
        self.add_node(GraphNode(
            id="ind:semiconductor_packaging",
            name="첨단 반도체 패키징 (HBM4/TSV)",
            node_type=NodeTypeEnum.INDUSTRY,
            description="12단/16단 적층 TSV 및 2.5D/3D 패키징 공정 복잡도 급증"
        ))
        self.add_node(GraphNode(
            id="const:wafer_defect_thermal_warpage",
            name="웨이퍼 휨(Warpage) 및 열 방출 불량",
            node_type=NodeTypeEnum.CONSTRAINT,
            description="적층 고단화에 따른 칩 휨 및 미세 크랙 검사의 물리적 한계"
        ))
        self.add_node(GraphNode(
            id="bottle:hbm_test_time_cube_probe",
            name="HBM 전수 검사 시간 2.5배 급증",
            node_type=NodeTypeEnum.BOTTLENECK,
            description="기존 핸들러의 테스트 타임 병목으로 큐브 프로버(Cube Prober) 필수화"
        ))
        self.add_node(GraphNode(
            id="var:test_time_asp_multiplier",
            name="테스트 시간(Time Q) 2.5x & ASP +40%",
            node_type=NodeTypeEnum.VARIABLE,
            description="단위당 테스트 소요 시간 150% 증가, 독점 장비 단가 대폭 인상",
            metrics={"time_multiplier": 2.5, "asp_capture": 0.40, "elasticity": 85}
        ))
        self.add_node(GraphNode(
            id="comp:techwing",
            name="테크윙",
            node_type=NodeTypeEnum.COMPANY,
            ticker="089030",
            description="글로벌 HBM 큐브 프로버(Cube Prober) 독점 양산 장비 공급사",
            metrics={"market_share": 85.0, "stage": "Discovery", "capture_score": 95}
        ))
        self.add_node(GraphNode(
            id="comp:yc",
            name="와이씨",
            node_type=NodeTypeEnum.COMPANY,
            ticker="232140",
            description="HBM용 고속 웨이퍼 테스터 국산화 수혜주",
            metrics={"market_share": 40.0, "stage": "Diffusion", "capture_score": 75}
        ))

        self.add_edge("event:ai_hyperscaler_capex", "ind:semiconductor_packaging", "drives_demand")
        self.add_edge("ind:semiconductor_packaging", "const:wafer_defect_thermal_warpage", "causes_constraint")
        self.add_edge("const:wafer_defect_thermal_warpage", "bottle:hbm_test_time_cube_probe", "creates_bottleneck")
        self.add_edge("bottle:hbm_test_time_cube_probe", "var:test_time_asp_multiplier", "amplifies_variable")
        self.add_edge("var:test_time_asp_multiplier", "comp:techwing", "economic_capture", weight=0.95)
        self.add_edge("var:test_time_asp_multiplier", "comp:yc", "economic_capture", weight=0.75)

        # ==========================================
        # 2. AI 전력망 인프라 & 초고압 변압기 리드타임 병목
        # ==========================================
        self.add_node(GraphNode(
            id="event:datacenter_power_grid_crisis",
            name="AI 데이터센터 전력 소비 폭증",
            node_type=NodeTypeEnum.EVENT,
            description="북미 데이터센터 전력 증설 및 노후 전력망 교체 주기 중첩"
        ))
        self.add_node(GraphNode(
            id="ind:power_infrastructure",
            name="초고압 전력 인프라 & 변전소",
            node_type=NodeTypeEnum.INDUSTRY,
            description="500kV 이상 초고압 변압기(UHV) 및 전력 그리드 배전 설비"
        ))
        self.add_node(GraphNode(
            id="const:hv_transformer_capacity_limit",
            name="글로벌 변압기 증설 리드타임 3~4년",
            node_type=NodeTypeEnum.CONSTRAINT,
            description="특수 방향성 전기강판(GOES) 공급 부족 및 숙련공 부족으로 단기 증설 불가"
        ))
        self.add_node(GraphNode(
            id="bottle:substation_transformer_shortage",
            name="변압기 수주잔고 백로그 5년치 적체",
            node_type=NodeTypeEnum.BOTTLENECK,
            description="전력망 연결 대기열(Interconnection Queue) 수주 폭주 및 쇼티지 심화"
        ))
        self.add_node(GraphNode(
            id="var:transformer_asp_hike_50pct",
            name="변압기 ASP +50% & OPM 20% 돌파",
            node_type=NodeTypeEnum.VARIABLE,
            description="판매자 우위 시장에서 판가 전가 및 영업이익률 역사적 신고가 경신",
            metrics={"asp_hike": 0.50, "opm_conversion": 0.85, "lead_time_years": 4.0}
        ))
        self.add_node(GraphNode(
            id="comp:hd_hyundai_electric",
            name="HD현대일렉트릭",
            node_type=NodeTypeEnum.COMPANY,
            ticker="267260",
            description="북미 초고압 변압기 1위 수혜, 장기 수주 및 판가 상승 독식",
            metrics={"market_share": 35.0, "stage": "Diffusion", "capture_score": 92}
        ))
        self.add_node(GraphNode(
            id="comp:hyosung_heavy",
            name="효성중공업",
            node_type=NodeTypeEnum.COMPANY,
            ticker="298040",
            description="초고압 변압기 및 STATCOM 전력 솔루션 글로벌 공급사",
            metrics={"market_share": 25.0, "stage": "Diffusion", "capture_score": 82}
        ))
        self.add_node(GraphNode(
            id="comp:jeryong_electric",
            name="제룡전기",
            node_type=NodeTypeEnum.COMPANY,
            ticker="033100",
            description="미국 주상변압기 수출 전문, 압도적 OPM 전환 레버리지",
            metrics={"market_share": 20.0, "stage": "Diffusion", "capture_score": 88}
        ))

        self.add_edge("event:datacenter_power_grid_crisis", "ind:power_infrastructure", "drives_demand")
        self.add_edge("ind:power_infrastructure", "const:hv_transformer_capacity_limit", "causes_constraint")
        self.add_edge("const:hv_transformer_capacity_limit", "bottle:substation_transformer_shortage", "creates_bottleneck")
        self.add_edge("bottle:substation_transformer_shortage", "var:transformer_asp_hike_50pct", "amplifies_variable")
        self.add_edge("var:transformer_asp_hike_50pct", "comp:hd_hyundai_electric", "economic_capture", weight=0.92)
        self.add_edge("var:transformer_asp_hike_50pct", "comp:hyosung_heavy", "economic_capture", weight=0.82)
        self.add_edge("var:transformer_asp_hike_50pct", "comp:jeryong_electric", "economic_capture", weight=0.88)

        # ==========================================
        # 3. 지정학적 해운 물류 & 톤마일(Ton-Mile) 병목
        # ==========================================
        self.add_node(GraphNode(
            id="event:red_sea_geopolitical_crisis",
            name="홍해/수에즈 운하 지정학적 위기",
            node_type=NodeTypeEnum.EVENT,
            description="예멘 후티 반군 공격으로 인한 수에즈 운하 통행 차단"
        ))
        self.add_node(GraphNode(
            id="ind:tanker_shipping",
            name="원유/석유제품 탱커 & 해운 물류",
            node_type=NodeTypeEnum.INDUSTRY,
            description="글로벌 해상 운송 선복 공급 및 정유 제품 운송"
        ))
        self.add_node(GraphNode(
            id="const:cape_of_good_hope_diversion",
            name="아프리카 희망봉 우회 항로 강제",
            node_type=NodeTypeEnum.CONSTRAINT,
            description="운송 거리 왕복 10~14일 추가 소요로 인한 실질 선복 잠식"
        ))
        self.add_node(GraphNode(
            id="bottle:effective_tanker_supply_deficit",
            name="유효 선복 공급 부족률 95%+ 가동률",
            node_type=NodeTypeEnum.BOTTLENECK,
            description="신조선 공급 부족(오더북 최저)과 운송시간 증가로 실효 공급 급감"
        ))
        self.add_node(GraphNode(
            id="var:ton_mile_surge_rate_spike",
            name="톤마일(Ton-Mile) +30% & 운임 탄력성 2.5x",
            node_type=NodeTypeEnum.VARIABLE,
            description="Physical Q는 동일하나 거리(Mile) 증가로 경제적 Q 및 스팟 운임 폭등",
            metrics={"ton_mile_increase": 0.30, "rate_elasticity": 2.5, "spot_exposure": 0.85}
        ))
        self.add_node(GraphNode(
            id="comp:bwet",
            name="BWET (BW Epic Kosan)",
            node_type=NodeTypeEnum.COMPANY,
            ticker="BWET",
            description="가스/화학제품 운반선 전문, 톤마일 증가에 따른 스팟 운임 레버리지 수혜",
            metrics={"market_share": 30.0, "stage": "Discovery", "capture_score": 85}
        ))
        self.add_node(GraphNode(
            id="comp:stx_green_logistics",
            name="STX그린로지스",
            node_type=NodeTypeEnum.COMPANY,
            ticker="465770",
            description="해운 물류 및 용선 선대 운용, 운임 지수 급등 모멘텀",
            metrics={"market_share": 15.0, "stage": "Diffusion", "capture_score": 72}
        ))

        self.add_edge("event:red_sea_geopolitical_crisis", "ind:tanker_shipping", "drives_demand")
        self.add_edge("ind:tanker_shipping", "const:cape_of_good_hope_diversion", "causes_constraint")
        self.add_edge("const:cape_of_good_hope_diversion", "bottle:effective_tanker_supply_deficit", "creates_bottleneck")
        self.add_edge("bottle:effective_tanker_supply_deficit", "var:ton_mile_surge_rate_spike", "amplifies_variable")
        self.add_edge("var:ton_mile_surge_rate_spike", "comp:bwet", "economic_capture", weight=0.85)
        self.add_edge("var:ton_mile_surge_rate_spike", "comp:stx_green_logistics", "economic_capture", weight=0.72)

    def trace_event_to_company_paths(self, target_identifier: str) -> List[List[Dict[str, Any]]]:
        """
        종목 티커 또는 종목명으로부터 역방향으로 인과 체인을 추적:
        [Event] -> [Industry] -> [Constraint] -> [Bottleneck] -> [Variable] -> [Company]
        """
        target_node_id = None
        for nid, node in self.nodes.items():
            if node.node_type == NodeTypeEnum.COMPANY:
                if node.ticker == target_identifier or node.name == target_identifier or nid == target_identifier:
                    target_node_id = nid
                    break

        if not target_node_id:
            return []

        # 역방향 BFS/DFS로 시작 Event 노드까지의 모든 경로 탐색
        all_paths: List[List[str]] = []

        def dfs_reverse(curr_id: str, current_path: List[str]):
            rev_edges = self._reverse_adj.get(curr_id, [])
            if not rev_edges:
                all_paths.append(list(reversed(current_path)))
                return
            for e in rev_edges:
                dfs_reverse(e.source, current_path + [e.source])

        dfs_reverse(target_node_id, [target_node_id])

        # 노드 딕셔너리 형태로 변환
        result_paths = []
        for p in all_paths:
            path_details = [self.nodes[nid].__dict__ for nid in p if nid in self.nodes]
            result_paths.append(path_details)
        return result_paths

    def get_all_graph_data(self) -> Dict[str, Any]:
        """프론트엔드 네트워크 차트용 노드 및 엣지 직렬화 반환"""
        nodes_list = [
            {
                "id": n.id,
                "label": n.name,
                "type": n.node_type.value,
                "description": n.description,
                "ticker": n.ticker,
                "metrics": n.metrics
            }
            for n in self.nodes.values()
        ]
        edges_list = [
            {
                "source": e.source,
                "target": e.target,
                "relation": e.relation,
                "weight": e.weight
            }
            for e in self.edges
        ]
        return {
            "total_nodes": len(nodes_list),
            "total_edges": len(edges_list),
            "nodes": nodes_list,
            "edges": edges_list
        }


class BottleneckEngine:
    """하위 호환성을 유지하는 래퍼 클래스"""
    def __init__(self):
        self.kg = ConstraintKnowledgeGraph()

    def expand_knowledge_graph(self, root_theme: str) -> Dict[str, Any]:
        # 이전 인터페이스 지원
        return {
            "root_theme": root_theme,
            "connected_nodes": [n.name for n in self.kg.nodes.values() if n.node_type == NodeTypeEnum.COMPANY],
            "depth": len(self.kg.nodes)
        }

    def calculate_bottleneck_score(self, item: str, metrics: Dict[str, float]) -> Dict[str, Any]:
        # 이전 인터페이스 지원
        demand_growth = metrics.get("demand_growth", 30.0)
        supply_growth = metrics.get("supply_growth", 5.0)
        lead_time_months = metrics.get("lead_time_months", 18.0)
        entry_barrier = metrics.get("entry_barrier", 8.5)
        replacement_diff = metrics.get("replacement_difficulty", 9.0)

        gap = max(0.0, demand_growth - supply_growth)
        score = (gap * 1.5) + (lead_time_months * 2.0) + (entry_barrier * 3.0) + (replacement_diff * 3.0)
        bottleneck_score = max(0.0, min(100.0, score))

        return {
            "item": item,
            "bottleneck_score": round(bottleneck_score, 2),
            "demand_supply_gap": f"+{gap:.1f}%",
            "lead_time": f"{lead_time_months:.1f} Months",
            "ranking_reason": "수요 대비 공급 증설 지연 및 높은 기술적 진입장벽으로 장기 병목 지속"
        }

