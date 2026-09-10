"""
QAS (Qualitative & Quantitative Adaptive System) v3.0 Core Engine
Implements the 8-Layer Analysis Framework, Q-Type Multiplier, Data Confidence Cap, 
Share Gain Evidence Score, Cycle Position vs Acceleration, and 4-Bucket Classification.
"""
from enum import Enum
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field

class QTypeEnum(str, Enum):
    CAPACITY = "Capacity Q"        # 1.0x
    REPLACEMENT = "Replacement Q"  # 1.0x
    PROCESS = "Process Q"          # 1.5x
    COMPLEXITY = "Complexity Q"    # 1.5x
    TIME = "Time Q"                # 1.5x
    YIELD = "Yield Q"              # 1.5x

class DataConfidenceEnum(str, Enum):
    A = "A"  # 공시·수주·실적·고객 확인 (직접 증거)
    B = "B"  # 복수의 신뢰할 만한 자료 + 합리적 추정
    C = "C"  # 산업 전문가 의견/회사 코멘트/간접 증거 (Structural Alpha <= 90 Cap)

class QASBucketEnum(str, Enum):
    A_EMERGING_Q = "Emerging Q"       # 🟢 새로운 공정/검사/테스트 생기기 시작 (큰 알파 후보)
    B_Q_ACCELERATION = "Q Acceleration" # 🔵 이미 매출에 나타나며 EPS가 가속 (최고의 추세추종 후보)
    C_MATURE_Q = "Mature Q"           # 🟡 Q는 강하지만 시장이 이미 알고 있음 (보유/트레이딩)
    D_PEAK_Q = "Peak Q"               # 🔴 수주는 많지만 신규 주문 증가율 둔화 (매도/관망)

class ActionDecisionEnum(str, Enum):
    BUYABLE = "BUYABLE"
    WATCH = "WATCH"
    HOLD = "HOLD"
    REDUCE = "REDUCE"
    AVOID = "AVOID"

# Share Gain Evidence Points Definition
SHARE_GAIN_EVIDENCE_WEIGHTS = {
    "new_global_customer": 20,           # 신규 글로벌 고객
    "increased_customer_share": 15,     # 기존 고객 내 공급량 증가
    "share_transfer_from_competitor": 15,# 경쟁사에서 점유율 이전
    "monopoly_exclusive_process": 10,   # 신규 공정 독점/단독 공급
    "repeat_orders": 10,                 # 반복 수주
    "faster_order_growth_than_capex": 10,# 고객 CAPEX 증가보다 회사 수주 증가가 빠름
    "customer_diversification": 10,     # 매출처 다변화
    "retained_share_despite_entry": 10  # 경쟁사 진입에도 점유율 유지
}

@dataclass
class ShareGainEvidence:
    new_global_customer: bool = False
    increased_customer_share: bool = False
    share_transfer_from_competitor: bool = False
    monopoly_exclusive_process: bool = False
    repeat_orders: bool = False
    faster_order_growth_than_capex: bool = False
    customer_diversification: bool = False
    retained_share_despite_entry: bool = False

    def calculate_score(self) -> float:
        score = 0.0
        if self.new_global_customer: score += SHARE_GAIN_EVIDENCE_WEIGHTS["new_global_customer"]
        if self.increased_customer_share: score += SHARE_GAIN_EVIDENCE_WEIGHTS["increased_customer_share"]
        if self.share_transfer_from_competitor: score += SHARE_GAIN_EVIDENCE_WEIGHTS["share_transfer_from_competitor"]
        if self.monopoly_exclusive_process: score += SHARE_GAIN_EVIDENCE_WEIGHTS["monopoly_exclusive_process"]
        if self.repeat_orders: score += SHARE_GAIN_EVIDENCE_WEIGHTS["repeat_orders"]
        if self.faster_order_growth_than_capex: score += SHARE_GAIN_EVIDENCE_WEIGHTS["faster_order_growth_than_capex"]
        if self.customer_diversification: score += SHARE_GAIN_EVIDENCE_WEIGHTS["customer_diversification"]
        if self.retained_share_despite_entry: score += SHARE_GAIN_EVIDENCE_WEIGHTS["retained_share_despite_entry"]
        return min(100.0, score)

@dataclass
class QASProfile:
    ticker: str
    company_name: str = ""
    # Layer 1~8 Scores (0~100)
    industry_q_cycle: float = 50.0       # ① 산업 전체 Q 증가 여부
    q_type: QTypeEnum = QTypeEnum.CAPACITY # ② Q-Type
    q_quality_raw_score: float = 50.0    # 기초 Q 스코어
    q_quality_score: float = 50.0        # 가중치 적용 후 Q Quality Score
    structural_alpha: float = 50.0       # ③ 점유율 상승 및 영토 확장 Alpha
    earnings_acceleration: float = 50.0  # ④ 주문의 실제 EPS 전환/가속
    cycle_position: float = 50.0         # ⑤ 사이클 초기성 (Score)
    cycle_acceleration: float = 50.0     # ⑤ 사이클 가속도
    normalized_valuation: float = 50.0   # ⑥ 밸류에이션 부담도 (낮을수록 저평가)
    technical_state: float = 50.0        # ⑦ Minervini Technical State (Stage 2, RS, VCP)
    risk_score: float = 50.0             # ⑧ 리스크 수준

    # Data Confidence & Evidence
    data_confidence: DataConfidenceEnum = DataConfidenceEnum.B
    share_gain_evidence: ShareGainEvidence = field(default_factory=ShareGainEvidence)
    share_gain_score: float = 0.0

    # Classification & Action
    bucket: QASBucketEnum = QASBucketEnum.B_Q_ACCELERATION
    action: ActionDecisionEnum = ActionDecisionEnum.WATCH
    action_reasoning: str = ""

class QASEngine:
    @staticmethod
    def get_q_type_multiplier(q_type: QTypeEnum) -> float:
        """Q-Type별 가중치 조절 배수 반환"""
        if q_type in [QTypeEnum.CAPACITY, QTypeEnum.REPLACEMENT]:
            return 1.0
        elif q_type in [QTypeEnum.PROCESS, QTypeEnum.COMPLEXITY, QTypeEnum.TIME, QTypeEnum.YIELD]:
            return 1.5
        return 1.0

    @classmethod
    def evaluate(
        cls,
        ticker: str,
        company_name: str,
        industry_q_cycle: float,
        q_type: QTypeEnum,
        q_quality_raw_score: float,
        structural_alpha_raw: float,
        earnings_acceleration: float,
        cycle_position: float,
        cycle_acceleration: float,
        normalized_valuation: float,
        technical_state: float,
        data_confidence: DataConfidenceEnum,
        share_gain_evidence: ShareGainEvidence,
        risk_score: float = 30.0
    ) -> QASProfile:
        """
        QAS v3.0 프로파일 생성 및 규칙 적용
        """
        # 1. Q Quality Score 계산 (가중치 적용)
        multiplier = cls.get_q_type_multiplier(q_type)
        q_quality_score = min(100.0, q_quality_raw_score * multiplier)

        # 2. Share Gain Evidence Score 계산
        share_gain_score = share_gain_evidence.calculate_score()

        # 3. Structural Alpha 계산 (Share Gain 증거 반영)
        structural_alpha = min(100.0, (structural_alpha_raw * 0.6) + (share_gain_score * 0.4))

        # 4. Data Confidence C 등급 제약: Structural Alpha <= 90 Cap
        if data_confidence == DataConfidenceEnum.C:
            structural_alpha = min(90.0, structural_alpha)

        # 5. Bucket 분류 (Cycle Position vs Cycle Acceleration Matrix)
        bucket = cls.classify_bucket(
            cycle_position=cycle_position,
            cycle_acceleration=cycle_acceleration,
            earnings_acceleration=earnings_acceleration,
            q_quality_score=q_quality_score
        )

        # 6. Action 및 Reasoning 결정
        action, reasoning = cls.determine_action(
            bucket=bucket,
            technical_state=technical_state,
            earnings_acceleration=earnings_acceleration,
            normalized_valuation=normalized_valuation,
            cycle_acceleration=cycle_acceleration
        )

        return QASProfile(
            ticker=ticker,
            company_name=company_name,
            industry_q_cycle=industry_q_cycle,
            q_type=q_type,
            q_quality_raw_score=q_quality_raw_score,
            q_quality_score=q_quality_score,
            structural_alpha=structural_alpha,
            earnings_acceleration=earnings_acceleration,
            cycle_position=cycle_position,
            cycle_acceleration=cycle_acceleration,
            normalized_valuation=normalized_valuation,
            technical_state=technical_state,
            risk_score=risk_score,
            data_confidence=data_confidence,
            share_gain_evidence=share_gain_evidence,
            share_gain_score=share_gain_score,
            bucket=bucket,
            action=action,
            action_reasoning=reasoning
        )

    @staticmethod
    def classify_bucket(
        cycle_position: float,
        cycle_acceleration: float,
        earnings_acceleration: float,
        q_quality_score: float
    ) -> QASBucketEnum:
        """
        Cycle Position과 Cycle Acceleration의 조합에 따른 4개 Bucket 분류
        - 🟢 Emerging Q: Position High(초기) & Accel High
        - 🔵 Q Acceleration: Position Mid & Accel High (EPS 가속)
        - 🟡 Mature Q: Position Mid/Low & Accel Mid/Low (주가 반영)
        - 🔴 Peak Q: Accel Low & Position Low (주문 가속도 둔화)
        """
        if cycle_acceleration >= 75:
            if cycle_position >= 75:
                return QASBucketEnum.A_EMERGING_Q
            else:
                return QASBucketEnum.B_Q_ACCELERATION
        elif cycle_acceleration >= 50:
            if cycle_position >= 70:
                return QASBucketEnum.A_EMERGING_Q
            else:
                return QASBucketEnum.C_MATURE_Q
        else: # cycle_acceleration < 50
            if cycle_position < 50 or earnings_acceleration < 40:
                return QASBucketEnum.D_PEAK_Q
            else:
                return QASBucketEnum.C_MATURE_Q

    @staticmethod
    def determine_action(
        bucket: QASBucketEnum,
        technical_state: float,
        earnings_acceleration: float,
        normalized_valuation: float,
        cycle_acceleration: float
    ) -> Tuple[ActionDecisionEnum, str]:
        """
        AIOS v3.0 Action 및 실행 시사점 리액션 매핑
        """
        if bucket in [QASBucketEnum.A_EMERGING_Q, QASBucketEnum.B_Q_ACCELERATION]:
            if technical_state >= 75:
                action = ActionDecisionEnum.BUYABLE
                reason = "구조적 Q가 매우 강하고 EPS acceleration 확증. Minervini Technical Setup(VCP/돌파) 충족 시 즉시 진입 유효."
            else:
                action = ActionDecisionEnum.WATCH
                reason = "구조적 Q와 모멘텀은 뛰어나나 기술적 타점(VCP 돌파/거래량) 수축 진행 중. 눌림목 형성 시 1차 분할 매수 대기."
        elif bucket == QASBucketEnum.C_MATURE_Q:
            if technical_state >= 80:
                action = ActionDecisionEnum.HOLD
                reason = "시장에 이미 성숙하게 알려진 스토리이나 기술적 추세 양호. 손절선(Trailing Stop) 준수하며 기존 포지션 보유."
            else:
                action = ActionDecisionEnum.WATCH
                reason = "사이클 중후반 진입 및 가속도 둔화. 차익 실현 물량 소화 관찰 후 제한적 모멘텀 트레이딩."
        else: # PEAK_Q
            if technical_state < 60:
                action = ActionDecisionEnum.REDUCE
                reason = "신규 주문 증가율 둔화 및 주가 추세 훼손 징후. 비중 축소 및 리스크 관리 권장."
            else:
                action = ActionDecisionEnum.AVOID
                reason = "피크 사이클 둔화 리스크 우려. 신규 진입 지양 및 분할 매도 관점 대응."

        return action, reason
