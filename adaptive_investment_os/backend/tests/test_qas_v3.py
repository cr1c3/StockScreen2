import pytest
from app.models.qas import (
    QASEngine, QASProfile, QTypeEnum, DataConfidenceEnum, 
    QASBucketEnum, ActionDecisionEnum, ShareGainEvidence
)

class TestQASv3Engine:
    def test_q_type_multiplier(self):
        # Capacity (1.0x) vs Complexity (1.5x)
        assert QASEngine.get_q_type_multiplier(QTypeEnum.CAPACITY) == 1.0
        assert QASEngine.get_q_type_multiplier(QTypeEnum.REPLACEMENT) == 1.0
        assert QASEngine.get_q_type_multiplier(QTypeEnum.PROCESS) == 1.5
        assert QASEngine.get_q_type_multiplier(QTypeEnum.COMPLEXITY) == 1.5
        assert QASEngine.get_q_type_multiplier(QTypeEnum.TIME) == 1.5
        assert QASEngine.get_q_type_multiplier(QTypeEnum.YIELD) == 1.5

    def test_share_gain_evidence_score(self):
        evidence = ShareGainEvidence(
            new_global_customer=True,           # +20
            increased_customer_share=True,     # +15
            monopoly_exclusive_process=True    # +10
        )
        assert evidence.calculate_score() == 45.0

    def test_data_confidence_c_cap(self):
        # Data Confidence Class C should cap Structural Alpha at 90.0
        evidence = ShareGainEvidence(new_global_customer=True, increased_customer_share=True)
        profile = QASEngine.evaluate(
            ticker="005930",
            company_name="테크윙",
            industry_q_cycle=92.0,
            q_type=QTypeEnum.COMPLEXITY,
            q_quality_raw_score=64.0, # 64 * 1.5 = 96.0
            structural_alpha_raw=98.0,
            earnings_acceleration=95.0,
            cycle_position=68.0,
            cycle_acceleration=94.0,
            normalized_valuation=62.0,
            technical_state=90.0,
            data_confidence=DataConfidenceEnum.C, # C 등급!
            share_gain_evidence=evidence
        )
        
        # Structural Alpha should be capped at 90.0 due to Confidence Class C
        assert profile.structural_alpha <= 90.0
        assert profile.q_quality_score == 96.0
        assert profile.bucket == QASBucketEnum.B_Q_ACCELERATION
        assert profile.action == ActionDecisionEnum.BUYABLE

    def test_bucket_classification_matrix(self):
        # 1. Emerging Q (Position High, Accel High)
        b_a = QASEngine.classify_bucket(cycle_position=80, cycle_acceleration=85, earnings_acceleration=80, q_quality_score=90)
        assert b_a == QASBucketEnum.A_EMERGING_Q

        # 2. Q Acceleration (Position Mid, Accel High)
        b_b = QASEngine.classify_bucket(cycle_position=65, cycle_acceleration=90, earnings_acceleration=95, q_quality_score=90)
        assert b_b == QASBucketEnum.B_Q_ACCELERATION

        # 3. Mature Q (Position Mid/Low, Accel Mid)
        b_c = QASEngine.classify_bucket(cycle_position=60, cycle_acceleration=55, earnings_acceleration=60, q_quality_score=70)
        assert b_c == QASBucketEnum.C_MATURE_Q

        # 4. Peak Q (Position Low, Accel Low)
        b_d = QASEngine.classify_bucket(cycle_position=40, cycle_acceleration=30, earnings_acceleration=35, q_quality_score=50)
        assert b_d == QASBucketEnum.D_PEAK_Q
