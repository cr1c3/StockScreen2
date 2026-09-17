import pytest
from app.models.qas import (
    BAEEngine, BAEAlphaVector, HardwareAlphaParams, LogisticsAlphaParams,
    PriceLagStageEnum, IndustryDomainEnum, QASEngine, QTypeEnum, DataConfidenceEnum,
    ShareGainEvidence, QASBucketEnum
)
from app.capital_flow.knowledge_graph import (
    ConstraintKnowledgeGraph, NodeTypeEnum, BottleneckEngine
)

class TestBAEv4Engine:
    def test_bae_5_axis_vector_calculation(self):
        vector = BAEAlphaVector(
            bottleneck_intensity=85.0,
            elasticity=80.0,
            economic_capture=90.0,
            earnings_conversion=75.0,
            market_disconnect=80.0
        )
        # Weights: 0.25*85 + 0.20*80 + 0.25*90 + 0.15*75 + 0.15*80 = 21.25 + 16 + 22.5 + 11.25 + 12 = 83.0
        assert vector.total_alpha_score == 83.0
        assert vector.multiplicative_alpha_index > 2.0

    def test_hardware_alpha_formulation(self):
        params = HardwareAlphaParams(
            delta_q=0.30,
            delta_intensity=0.25,
            time_multiplier=2.5,
            asp_capture=0.40,
            market_share_gain=0.15,
            earnings_conversion=0.85,
            price_lag=1.30
        )
        res = BAEEngine.calculate_hardware_alpha(params)
        assert res["domain"] == IndustryDomainEnum.HARDWARE_SEMICONDUCTOR.value
        assert res["raw_multiplier"] > 5.0
        assert res["normalized_score"] > 80.0

    def test_logistics_ton_mile_alpha_formulation(self):
        params = LogisticsAlphaParams(
            delta_demand=0.10,
            ton_mile=1.30,
            fleet_utilization=0.95,
            capacity_constraint=0.90,
            rate_elasticity=2.5,
            operating_leverage=1.8,
            price_lag=1.3
        )
        res = BAEEngine.calculate_logistics_alpha(params)
        assert res["domain"] == IndustryDomainEnum.LOGISTICS_RESOURCES.value
        assert res["raw_multiplier"] > 5.0
        assert res["normalized_score"] > 70.0

    def test_price_lag_stage_determination(self):
        # 1. Discovery stage: High bottleneck/accel, low/mid price & valuation
        s_disc = BAEEngine.determine_price_lag_stage(
            bottleneck_intensity=88.0,
            earnings_accel=85.0,
            technical_state=65.0,
            normalized_valuation=60.0
        )
        assert s_disc == PriceLagStageEnum.DISCOVERY

        # 2. Diffusion stage: High bottleneck/accel, high technical breakout
        s_diff = BAEEngine.determine_price_lag_stage(
            bottleneck_intensity=80.0,
            earnings_accel=80.0,
            technical_state=82.0,
            normalized_valuation=72.0
        )
        assert s_diff == PriceLagStageEnum.DIFFUSION

        # 3. Priced-in stage: High valuation and technical state, or slowing inflection
        s_priced = BAEEngine.determine_price_lag_stage(
            bottleneck_intensity=45.0,
            earnings_accel=40.0,
            technical_state=88.0,
            normalized_valuation=85.0
        )
        assert s_priced == PriceLagStageEnum.PRICED_IN

    def test_qas_profile_bae_integration(self):
        evidence = ShareGainEvidence(new_global_customer=True, monopoly_exclusive_process=True)
        profile = QASEngine.evaluate(
            ticker="089030",
            company_name="테크윙",
            industry_q_cycle=90.0,
            q_type=QTypeEnum.TIME,
            q_quality_raw_score=65.0,
            structural_alpha_raw=90.0,
            earnings_acceleration=92.0,
            cycle_position=72.0,
            cycle_acceleration=95.0,
            normalized_valuation=60.0,
            technical_state=70.0,
            data_confidence=DataConfidenceEnum.A,
            share_gain_evidence=evidence,
            domain=IndustryDomainEnum.HARDWARE_SEMICONDUCTOR
        )
        assert profile.bae_vector is not None
        assert profile.bae_vector.bottleneck_intensity > 80.0
        assert profile.price_lag_stage == PriceLagStageEnum.DISCOVERY
        assert profile.economic_capture_score >= 50.0

    def test_constraint_knowledge_graph_traversal(self):
        kg = ConstraintKnowledgeGraph()
        paths = kg.trace_event_to_company_paths("089030") # 테크윙
        assert len(paths) >= 1
        techwing_path = paths[0]
        
        # Verify chain structure: Event -> Industry -> Constraint -> Bottleneck -> Variable -> Company
        node_types = [n["node_type"] for n in techwing_path]
        assert node_types == [
            NodeTypeEnum.EVENT,
            NodeTypeEnum.INDUSTRY,
            NodeTypeEnum.CONSTRAINT,
            NodeTypeEnum.BOTTLENECK,
            NodeTypeEnum.VARIABLE,
            NodeTypeEnum.COMPANY
        ]
        assert techwing_path[-1]["name"] == "테크윙"
        assert techwing_path[0]["name"] == "AI Hyperscaler CAPEX 급증"

    def test_graph_data_serialization(self):
        kg = ConstraintKnowledgeGraph()
        data = kg.get_all_graph_data()
        assert data["total_nodes"] >= 15
        assert data["total_edges"] >= 15
        assert any(n["ticker"] == "267260" for n in data["nodes"]) # HD현대일렉트릭
        assert any(n["ticker"] == "BWET" for n in data["nodes"])    # BWET

    def test_bae_api_endpoints(self):
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)

        # 1. /api/vnext/bae/graph
        res_graph = client.get("/api/vnext/bae/graph")
        assert res_graph.status_code == 200
        data_graph = res_graph.json()
        assert "nodes" in data_graph
        assert "edges" in data_graph
        assert data_graph["total_nodes"] >= 15

        # 2. /api/vnext/bae/path/{ticker}
        res_path = client.get("/api/vnext/bae/path/089030")
        assert res_path.status_code == 200
        data_path = res_path.json()
        assert data_path["total_paths"] >= 1
        assert data_path["paths"][0][-1]["name"] == "테크윙"

        # 3. /api/vnext/bae/simulate (HBM)
        res_sim = client.post("/api/vnext/bae/simulate", json={"scenario": "hbm_cube_prober"})
        assert res_sim.status_code == 200
        data_sim = res_sim.json()
        assert data_sim["ticker"] == "089030"
        assert data_sim["normalized_score"] > 70.0

        # 4. /api/vnext/bae/simulate (Tanker)
        res_tanker = client.post("/api/vnext/bae/simulate", json={"scenario": "tanker_ton_mile"})
        assert res_tanker.status_code == 200
        data_tanker = res_tanker.json()
        assert data_tanker["ticker"] == "BWET"
        assert data_tanker["normalized_score"] > 60.0

        # 5. /api/screener/qas-matrix
        res_matrix = client.get("/api/screener/qas-matrix")
        assert res_matrix.status_code == 200
        data_matrix = res_matrix.json()
        if data_matrix["total_count"] > 0:
            first = data_matrix["profiles"][0]
            assert "bae_alpha_score" in first
            assert "price_lag_stage" in first
            assert "bae_vector" in first
            assert "economic_capture_score" in first
            assert "worth_buying_score" in first
            assert "buy_now_score" in first
            assert "quadrant" in first
            assert "is_vetoed" in first
            assert "duration_score" in first

    def test_veto_gate_zero_economic_capture(self):
        """
        Gate 1: 초과이익 귀속력 부재 검증 (Averaging Masking Fallacy 해결 확인)
        다른 모든 축이 80~90점이어도 Economic Capture < 30이면 즉시 Veto 및 AVOID
        """
        # Economic Capture = 10, 나머지는 80점 이상
        veto = BAEEngine.evaluate_veto_conditions(
            economic_capture=10.0,
            earnings_conversion=80.0,
            market_disconnect=75.0,
            technical_state=80.0,
            normalized_valuation=60.0
        )
        assert veto.is_vetoed is True
        assert any("초과이익 귀속력 부재" in r for r in veto.veto_reasons)

        vector = BAEAlphaVector(
            bottleneck_intensity=95.0,
            elasticity=90.0,
            economic_capture=10.0,
            earnings_conversion=80.0,
            market_disconnect=75.0,
            veto_result=veto
        )
        # Veto 발동 시 총점은 45점 이하로 강제 삭감
        assert vector.total_alpha_score <= 45.0
        assert vector.multiplicative_alpha_index == 0.0

    def test_veto_gate_zero_earnings_conversion(self):
        """
        Gate 2: 실적 전환 실패 검증 (단순 테마주 필터링)
        """
        veto = BAEEngine.evaluate_veto_conditions(
            economic_capture=80.0,
            earnings_conversion=15.0, # 주문 내러티브만 있고 EPS 전환 실패
            market_disconnect=70.0,
            technical_state=80.0,
            normalized_valuation=60.0
        )
        assert veto.is_vetoed is True
        assert any("실적 전환 실패" in r for r in veto.veto_reasons)

    def test_veto_gate_overheated_stock(self):
        """
        Gate 3: 완전 선반영 과열 주식 킬 스위치
        10배 폭등 및 밸류 극단 과열 (market_disconnect < 20 & tech > 80 & val > 80)
        """
        veto = BAEEngine.evaluate_veto_conditions(
            economic_capture=85.0,
            earnings_conversion=85.0,
            market_disconnect=12.0, # 잔여 괴리 소멸
            technical_state=88.0,   # 기술적 과열
            normalized_valuation=85.0 # 밸류에이션 극단 과열
        )
        assert veto.is_vetoed is True
        assert any("완전 선반영 및 밸류 과열" in r for r in veto.veto_reasons)

    def test_dual_axis_orthogonal_separation(self):
        """
        살 가치(Worth Buying) vs 지금 살 타이밍(Buy Now)의 4개 사분면 분리 검증
        """
        # 1. Q1: Optimal Entry (가치 High + 타이밍 High)
        q1 = BAEEngine.compute_dual_axis(
            economic_capture=90.0, bottleneck_intensity=88.0, duration_score=80.0,
            market_disconnect=80.0, technical_state=75.0, earnings_conversion=85.0
        )
        assert q1.quadrant.value == "Q1: Optimal Entry"
        assert q1.worth_buying_score >= 60.0
        assert q1.buy_now_score >= 60.0

        # 2. Q2: High Quality Late (해자 High + 이미 폭등하여 타이밍 Low)
        q2 = BAEEngine.compute_dual_axis(
            economic_capture=95.0, bottleneck_intensity=90.0, duration_score=90.0,
            market_disconnect=30.0, technical_state=50.0, earnings_conversion=70.0
        )
        assert q2.quadrant.value == "Q2: High Quality Late"
        assert q2.worth_buying_score >= 60.0
        assert q2.buy_now_score < 60.0
        assert "눌림목 대기" in q2.quadrant_action

        # 3. Q3: Momentum Trap (해자 Low + 단기 급등 테마주 타이밍 High)
        q3 = BAEEngine.compute_dual_axis(
            economic_capture=25.0, bottleneck_intensity=30.0, duration_score=20.0,
            market_disconnect=80.0, technical_state=85.0, earnings_conversion=65.0
        )
        assert q3.quadrant.value == "Q3: Momentum Trap"
        assert q3.worth_buying_score < 60.0
        assert q3.buy_now_score >= 60.0
        assert "모멘텀 트랩" in q3.quadrant_action

        # 4. Q4: Avoid (해자 Low + 타이밍 Low)
        q4 = BAEEngine.compute_dual_axis(
            economic_capture=30.0, bottleneck_intensity=30.0, duration_score=20.0,
            market_disconnect=30.0, technical_state=40.0, earnings_conversion=30.0
        )
        assert q4.quadrant.value == "Q4: Avoid"

    def test_bottleneck_timeline_and_duration_score(self):
        """
        병목 수명 주기(Timeline) 및 지속성 스코어 검증
        """
        from app.models.qas import BottleneckTimeline, BottleneckDurationEnum
        
        # 36개월 리드타임 + 대체재 위험 10% -> 90점
        t_long = BottleneckTimeline(
            duration_type=BottleneckDurationEnum.STRUCTURAL,
            lead_time_months=36.0,
            substitution_risk=0.10
        )
        assert t_long.duration_score == 90.0

        # 6개월 리드타임 + 대체재 위험 40% (Flash Bottleneck) -> 약 10점
        t_short = BottleneckTimeline(
            duration_type=BottleneckDurationEnum.FLASH,
            lead_time_months=6.0,
            substitution_risk=0.40
        )
        assert t_short.duration_score == 10.0


