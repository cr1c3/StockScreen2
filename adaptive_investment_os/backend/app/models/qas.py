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

class PriceLagStageEnum(str, Enum):
    DISCOVERY = "Discovery"   # 🟢 발견 단계: 물리적 변수 급증, 실적/주가 미반영 (Max Alpha)
    DIFFUSION = "Diffusion"   # 🔵 확산 단계: 실적/컨센서스/주가 동반 상승 (추세 추종)
    PRICED_IN = "Priced-in"   # 🟡 선반영 단계: 주가 급등 후 병목 정체, 차익 실현 주의

class IndustryDomainEnum(str, Enum):
    HARDWARE_SEMICONDUCTOR = "Hardware/Semiconductor"
    LOGISTICS_RESOURCES = "Logistics/Resources"
    POWER_INFRASTRUCTURE = "Power/Infrastructure"
    GENERAL = "General"

class BottleneckDurationEnum(str, Enum):
    FLASH = "Flash (3~6M)"             # 단기 이벤트/일시 병목 (3~6개월)
    CYCLICAL = "Cyclical (1~2Y)"       # 경기/수주 사이클 중기 병목 (1~2년)
    STRUCTURAL = "Structural (2~4Y)"   # 공정 혁신/인프라 장기 병목 (2~4년, Super Alpha)
    CHRONIC = "Chronic (5Y+)"          # 영구적/만성적 물리 제약 (5년 이상)

class InvestmentQuadrantEnum(str, Enum):
    Q1_OPTIMAL_ENTRY = "Q1: Optimal Entry"        # 💎 해자 강력 + ⏱️ 타이밍 최적 (적극 매수)
    Q2_HIGH_QUALITY_LATE = "Q2: High Quality Late" # 💎 해자 강력 + ⏳ 선반영/과열 (보유/눌림목 대기)
    Q3_MOMENTUM_TRAP = "Q3: Momentum Trap"        # ⚠️ 잡주/테마 + ⏱️ 단기 급등 (모멘텀 트랩/단타 전용)
    Q4_AVOID = "Q4: Avoid"                        # ❌ 가치 없음 + ⏳ 타이밍 아님 (절대 회피)

@dataclass
class VetoResult:
    """
    3대 넉아웃 게이트키퍼(킬 스위치) 평가 결과
    """
    is_vetoed: bool = False
    veto_reasons: List[str] = field(default_factory=list)
    penalty_multiplier: float = 1.0

@dataclass
class BottleneckTimeline:
    """
    병목 수명 주기 및 해소 타임라인 모델
    """
    duration_type: BottleneckDurationEnum = BottleneckDurationEnum.STRUCTURAL
    lead_time_months: float = 24.0      # 설비/증설 리드타임
    substitution_risk: float = 0.15     # 대체재/우회 기술 출현 리스크 (0~1)
    debottleneck_year: float = 2027.0   # 예상 해소 연도

    @property
    def duration_score(self) -> float:
        """
        병목 지속성 스코어 (0~100):
        리드타임이 길고 대체재 위험이 낮을수록 구조적 리레이팅 가능성이 높아 고득점
        """
        base = min(100.0, (self.lead_time_months / 36.0) * 100.0)
        return round(base * (1.0 - self.substitution_risk), 1)

@dataclass
class DualAxisProfile:
    """
    살 가치(Worth Buying) vs 살 타이밍(Buy Now)의 2차원 직교 분리 모델
    """
    worth_buying_score: float = 50.0 # 💎 자산 퀄리티 & 구조적 해자 (0~100)
    buy_now_score: float = 50.0      # ⏱️ 진입 타이밍 & 시장 괴리 래그 (0~100)
    quadrant: InvestmentQuadrantEnum = InvestmentQuadrantEnum.Q1_OPTIMAL_ENTRY
    quadrant_action: str = ""

@dataclass
class BAEAlphaVector:
    """
    QAS v4.0 Universal Alpha Vector (5대 축)
    Alpha = Bottleneck Intensity × Elasticity × Economic Capture × Earnings Conversion × Market Disconnect
    """
    bottleneck_intensity: float = 50.0   # 병목 심화도 (0~100)
    elasticity: float = 50.0             # 물리적/가격 탄력성 (0~100)
    economic_capture: float = 50.0       # Q × ASP × 점유율 경제적 초과이익 귀속도 (0~100)
    earnings_conversion: float = 50.0    # OPM 레버리지 및 EPS 전환 속도 (0~100)
    market_disconnect: float = 50.0      # 주가/시장 반영 시차 (Price Lag) (0~100, 높을수록 미반영/저평가)

    # 신규: 병목 지속성 및 2차원 직교 모델
    timeline: BottleneckTimeline = field(default_factory=BottleneckTimeline)
    veto_result: VetoResult = field(default_factory=VetoResult)
    dual_axis: DualAxisProfile = field(default_factory=DualAxisProfile)
    
    @property
    def total_alpha_score(self) -> float:
        """
        안정적인 0~100 정규화 BAE 종합 알파 스코어 (가중합)
        단, 넉아웃(Veto) 판정 시 치명적 결함으로 인해 최대 45점으로 강제 제한(Cap).
        """
        raw_score = (
            self.bottleneck_intensity * 0.25 +
            self.elasticity * 0.15 +
            self.economic_capture * 0.25 +
            self.earnings_conversion * 0.15 +
            self.market_disconnect * 0.20
        )
        if self.veto_result.is_vetoed:
            # 킬 스위치 발동: 아무리 다른 점수가 높아도 낙제점 부여
            return round(min(45.0, raw_score * self.veto_result.penalty_multiplier), 2)
        return round(min(100.0, max(0.0, raw_score)), 2)

    @property
    def multiplicative_alpha_index(self) -> float:
        """
        원문 수식 기반 배수 인덱스 (기본 1.0 기준)
        """
        if self.veto_result.is_vetoed:
            return 0.0
        f1 = self.bottleneck_intensity / 50.0
        f2 = self.elasticity / 50.0
        f3 = self.economic_capture / 50.0
        f4 = self.earnings_conversion / 50.0
        f5 = self.market_disconnect / 50.0
        return round(f1 * f2 * f3 * f4 * f5, 3)

@dataclass
class HardwareAlphaParams:
    """반도체/하드웨어 병목 공식 매개변수"""
    delta_q: float = 0.30              # +30%
    delta_intensity: float = 0.25      # +25%
    time_multiplier: float = 1.80      # 테스트 시간 배수 (1.8x)
    asp_capture: float = 0.15          # ASP 인상률 (+15%)
    market_share_gain: float = 0.10    # 점유율 상승 (+10%)
    earnings_conversion: float = 0.80  # OPM 전환 효율 (0.8)
    price_lag: float = 1.20            # 주가 래그 (1.2x)

@dataclass
class LogisticsAlphaParams:
    """자원/물류/탱커 톤마일 병목 공식 매개변수"""
    delta_demand: float = 0.10         # 물동량 수요 변화 (+10%)
    ton_mile: float = 1.30             # 운송거리 증가율 (1.3x)
    fleet_utilization: float = 0.95    # 선복 가동률 (95%)
    capacity_constraint: float = 0.90  # 신조선 발주 제한/선복 제약
    rate_elasticity: float = 2.20      # 운임 스팟 지수 탄력성 (2.2x)
    operating_leverage: float = 1.50   # 고정비 레버리지
    price_lag: float = 1.30            # 주가 래그 (1.3x)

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

    # QAS v4.0 / BAE 확장 필드
    bae_vector: Optional[BAEAlphaVector] = None
    price_lag_stage: Optional[PriceLagStageEnum] = None
    economic_capture_score: float = 50.0
    price_lag_score: float = 50.0
    domain: IndustryDomainEnum = IndustryDomainEnum.GENERAL
    veto_result: Optional[VetoResult] = None
    dual_axis: Optional[DualAxisProfile] = None
    duration_timeline: Optional[BottleneckTimeline] = None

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
        risk_score: float = 30.0,
        domain: IndustryDomainEnum = IndustryDomainEnum.GENERAL
    ) -> QASProfile:
        """
        QAS v3.0 & v4.0 BAE 프로파일 생성 및 규칙 적용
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

        # 5. BAE v4.0 5-Axis Vector 및 Price Lag Stage 연산
        # Economic Capture: 독점력/공정 점유율/ASP 기반 초과이익 획득력
        economic_capture = min(100.0, (structural_alpha * 0.6) + (share_gain_score * 0.6))
        
        # Price Lag: 경제적 변화(병목/가속) 대비 주가/밸류에이션의 미반영도 (높을수록 조기 발견 기회)
        # 물리적 변수와 가속도가 높고, 주가(technical_state)가 아직 폭발 전이거나 밸류가 부담 없을수록 래그가 큼
        economic_inflection = (cycle_acceleration * 0.45) + (earnings_acceleration * 0.35) + (q_quality_score * 0.20)
        market_recognition = (technical_state * 0.6) + (normalized_valuation * 0.4)
        price_lag_score = min(100.0, max(0.0, 50.0 + (economic_inflection - market_recognition) * 0.5))

        # 병목 수명 주기(Timeline) 생성
        lead_time = 36.0 if domain == IndustryDomainEnum.POWER_INFRASTRUCTURE else (24.0 if q_type in [QTypeEnum.COMPLEXITY, QTypeEnum.TIME] else 12.0)
        dur_type = BottleneckDurationEnum.STRUCTURAL if lead_time >= 24.0 else BottleneckDurationEnum.CYCLICAL
        sub_risk = 0.10 if (share_gain_evidence.monopoly_exclusive_process or data_confidence == DataConfidenceEnum.A) else 0.30
        timeline = BottleneckTimeline(
            duration_type=dur_type,
            lead_time_months=lead_time,
            substitution_risk=sub_risk,
            debottleneck_year=2027.0
        )

        # 3대 넉아웃 게이트키퍼 (Veto Check)
        veto_result = BAEEngine.evaluate_veto_conditions(
            economic_capture=economic_capture,
            earnings_conversion=earnings_acceleration,
            market_disconnect=price_lag_score,
            technical_state=technical_state,
            normalized_valuation=normalized_valuation
        )

        # 2차원 직교 분리 (살 가치 vs 살 타이밍)
        dual_axis = BAEEngine.compute_dual_axis(
            economic_capture=economic_capture,
            bottleneck_intensity=q_quality_score,
            duration_score=timeline.duration_score,
            market_disconnect=price_lag_score,
            technical_state=technical_state,
            earnings_conversion=earnings_acceleration
        )

        bae_vector = BAEAlphaVector(
            bottleneck_intensity=q_quality_score,
            elasticity=min(100.0, industry_q_cycle * (1.2 if q_type in [QTypeEnum.COMPLEXITY, QTypeEnum.TIME] else 1.0)),
            economic_capture=economic_capture,
            earnings_conversion=earnings_acceleration,
            market_disconnect=price_lag_score,
            timeline=timeline,
            veto_result=veto_result,
            dual_axis=dual_axis
        )

        price_lag_stage = BAEEngine.determine_price_lag_stage(
            bottleneck_intensity=bae_vector.bottleneck_intensity,
            earnings_accel=earnings_acceleration,
            technical_state=technical_state,
            normalized_valuation=normalized_valuation
        )

        # 6. Bucket 분류 (Cycle Position vs Cycle Acceleration Matrix)
        bucket = cls.classify_bucket(
            cycle_position=cycle_position,
            cycle_acceleration=cycle_acceleration,
            earnings_acceleration=earnings_acceleration,
            q_quality_score=q_quality_score
        )

        # 7. Action 및 Reasoning 결정 (Veto 및 2D Quadrant 오버라이드)
        if veto_result.is_vetoed:
            action = ActionDecisionEnum.AVOID
            reasoning = f"🚨 [넉아웃 킬 스위치 발동] {'; '.join(veto_result.veto_reasons)}"
        elif dual_axis.quadrant == InvestmentQuadrantEnum.Q2_HIGH_QUALITY_LATE:
            action = ActionDecisionEnum.HOLD if technical_state >= 75 else ActionDecisionEnum.WATCH
            reasoning = f"💎 [살 가치 높으나 타이밍 과열] 해자 {dual_axis.worth_buying_score:.1f}점으로 탁월하나 주가 선반영(Buy Now {dual_axis.buy_now_score:.1f}점). 신규 매수 지양 및 눌림목 대기."
        elif dual_axis.quadrant == InvestmentQuadrantEnum.Q3_MOMENTUM_TRAP:
            action = ActionDecisionEnum.WATCH
            reasoning = f"⚠️ [모멘텀 트랩 주의] 단기 기술적 타점(Buy Now {dual_axis.buy_now_score:.1f}점)은 형성되었으나 초과이익 해자(Worth {dual_axis.worth_buying_score:.1f}점) 취약. 펀더멘털 투자 부적합, 단기 매매 한정."
        else:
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
            action_reasoning=reasoning,
            bae_vector=bae_vector,
            price_lag_stage=price_lag_stage,
            economic_capture_score=round(economic_capture, 1),
            price_lag_score=round(price_lag_score, 1),
            domain=domain,
            veto_result=veto_result,
            dual_axis=dual_axis,
            duration_timeline=timeline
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

class BAEEngine:
    """
    QAS v4.0 AIOS Bottleneck Alpha Engine (BAE)
    병목 강도(Bottleneck Intensity), 탄력성(Elasticity), 초과이익 귀속(Economic Capture),
    실적 전환(Conversion), 시장 괴리 시차(Price Lag Engine) 연산 오케스트레이터
    """
    @staticmethod
    def determine_price_lag_stage(
        bottleneck_intensity: float,
        earnings_accel: float,
        technical_state: float,
        normalized_valuation: float
    ) -> PriceLagStageEnum:
        """
        Price Lag Engine 3단계 분류:
        1. Discovery (발견): 병목/가속 ↑↑, 주가/밸류 미반영 (최대 기대 알파)
        2. Diffusion (확산): 병목/실적/주가 동반 가속 (추세 추종)
        3. Priced-in (선반영): 주가/밸류 과열, 병목 가속 정체 (차익 실현/주의)
        """
        inflection = (bottleneck_intensity * 0.4) + (earnings_accel * 0.6)
        market_repr = (technical_state * 0.65) + (normalized_valuation * 0.35)

        if inflection >= 68.0 and market_repr <= 78.0:
            return PriceLagStageEnum.DISCOVERY
        elif inflection >= 55.0 and market_repr > 70.0 and market_repr <= 88.0:
            return PriceLagStageEnum.DIFFUSION
        elif market_repr > 85.0 or (market_repr > 70.0 and inflection < 50.0):
            return PriceLagStageEnum.PRICED_IN
        else:
            # 중간 점수대 판정
            return PriceLagStageEnum.DIFFUSION if inflection >= market_repr else PriceLagStageEnum.PRICED_IN

    @staticmethod
    def calculate_hardware_alpha(params: HardwareAlphaParams) -> Dict[str, Any]:
        """
        반도체/하드웨어 병목 복합 알파 지수:
        ΔQ × (1 + ΔIntensity) × Time Multiplier × (1 + ASP Capture) × (1 + Share Gain) × Conversion × Price Lag
        """
        raw_mult = (
            (1.0 + params.delta_q) *
            (1.0 + params.delta_intensity) *
            params.time_multiplier *
            (1.0 + params.asp_capture) *
            (1.0 + params.market_share_gain) *
            params.earnings_conversion *
            params.price_lag
        )
        # 0~100 스케일 정규화 (1.0 = 50점 기준)
        normalized_score = min(100.0, max(0.0, round(raw_mult * 20.0, 2)))
        return {
            "domain": IndustryDomainEnum.HARDWARE_SEMICONDUCTOR.value,
            "raw_multiplier": round(raw_mult, 3),
            "normalized_score": normalized_score,
            "params": params.__dict__
        }

    @staticmethod
    def calculate_logistics_alpha(params: LogisticsAlphaParams) -> Dict[str, Any]:
        """
        자원/물류/탱커 톤마일 복합 알파 지수:
        (1 + ΔDemand) × Ton-Mile × Utilization × Constraint × Rate Elasticity × Op Leverage × Price Lag
        """
        raw_mult = (
            (1.0 + params.delta_demand) *
            params.ton_mile *
            params.fleet_utilization *
            params.capacity_constraint *
            params.rate_elasticity *
            params.operating_leverage *
            params.price_lag
        )
        normalized_score = min(100.0, max(0.0, round(raw_mult * 10.0, 2)))
        return {
            "domain": IndustryDomainEnum.LOGISTICS_RESOURCES.value,
            "raw_multiplier": round(raw_mult, 3),
            "normalized_score": normalized_score,
            "params": params.__dict__
        }

    @staticmethod
    def evaluate_veto_conditions(
        economic_capture: float,
        earnings_conversion: float,
        market_disconnect: float,
        technical_state: float,
        normalized_valuation: float
    ) -> VetoResult:
        """
        3대 넉아웃 게이트키퍼(킬 스위치):
        1. Gate 1 (초과이익 귀속력 부재): economic_capture < 30.0 -> 병목 수혜를 타사가 가로챔
        2. Gate 2 (실적 전환 실패): earnings_conversion < 25.0 -> 단순 테마/내러티브, EPS 가속 부재
        3. Gate 3 (완전 선반영 및 밸류 과열): market_disconnect < 20.0 and technical_state > 80.0 and normalized_valuation > 80.0 -> 기대수익 소멸 및 하방 리스크 극대화
        """
        reasons = []
        if economic_capture < 30.0:
            reasons.append("초과이익 귀속력 부재 (Economic Capture < 30): 독점력/가격결정권 부족으로 병목 가치가 타사에 유출됨")
        if earnings_conversion < 25.0:
            reasons.append("실적 전환 실패 (Earnings Conversion < 25): 주문/내러티브 대비 실제 EPS 전환 가속도 미달")
        if market_disconnect < 20.0 and technical_state > 80.0 and normalized_valuation > 80.0:
            reasons.append("완전 선반영 및 밸류 과열 (Market Disconnect < 20 & Technical/Valuation 과열): 잔여 기대 알파 소멸")

        is_vetoed = len(reasons) > 0
        penalty_mult = 0.5 if is_vetoed else 1.0
        return VetoResult(
            is_vetoed=is_vetoed,
            veto_reasons=reasons,
            penalty_multiplier=penalty_mult
        )

    @staticmethod
    def compute_dual_axis(
        economic_capture: float,
        bottleneck_intensity: float,
        duration_score: float,
        market_disconnect: float,
        technical_state: float,
        earnings_conversion: float
    ) -> DualAxisProfile:
        """
        '살 가치가 있는가?'(Worth Buying) vs '지금 사야 하는가?'(Buy Now)의 2차원 직교 분리:
        - Worth Buying = (Economic Capture × 0.45) + (Bottleneck Intensity × 0.35) + (Duration Score × 0.20)
        - Buy Now = (Market Disconnect × 0.45) + (Technical State × 0.35) + (Earnings Conversion × 0.20)
        """
        worth_buying = (economic_capture * 0.45) + (bottleneck_intensity * 0.35) + (duration_score * 0.20)
        buy_now = (market_disconnect * 0.45) + (technical_state * 0.35) + (earnings_conversion * 0.20)

        worth_buying_score = round(min(100.0, max(0.0, worth_buying)), 1)
        buy_now_score = round(min(100.0, max(0.0, buy_now)), 1)

        if worth_buying_score >= 60.0 and buy_now_score >= 60.0:
            quadrant = InvestmentQuadrantEnum.Q1_OPTIMAL_ENTRY
            quadrant_action = "적극 매수 (Strong Buy): 구조적 해자와 가격 괴리/기술적 진입점이 동시 일치하는 최적 구간"
        elif worth_buying_score >= 60.0 and buy_now_score < 60.0:
            quadrant = InvestmentQuadrantEnum.Q2_HIGH_QUALITY_LATE
            quadrant_action = "보유 및 눌림목 대기 (Hold / Pullback Wait): 뛰어난 비즈니스이나 단기 선반영/과열 상태. 신규 매수 지양"
        elif worth_buying_score < 60.0 and buy_now_score >= 60.0:
            quadrant = InvestmentQuadrantEnum.Q3_MOMENTUM_TRAP
            quadrant_action = "모멘텀 트랩 주의 (Momentum Trap / Swing Only): 단기 급등이나 독점력/해자 없음. 펀더멘털 투자 부적합"
        else:
            quadrant = InvestmentQuadrantEnum.Q4_AVOID
            quadrant_action = "완전 회피 (Avoid): 해자 부재 및 진입 타이밍 불리"

        return DualAxisProfile(
            worth_buying_score=worth_buying_score,
            buy_now_score=buy_now_score,
            quadrant=quadrant,
            quadrant_action=quadrant_action
        )


