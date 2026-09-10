from typing import Dict, Any

class NarrativeDataFusionEngine:
    """
    Narrative Signal Score + Weak Signal Strength + Quantitative Market Health 지표를
    하나로 통합하여 최종 투자 승인 컨피던스 및 포트폴리오 가이드를 생성하는 융합 엔진
    """
    
    def __init__(self):
        pass

    def evaluate_fusion(
        self,
        signal_score: float,
        weak_signal_strength: float,
        market_health_score: float,
        market_regime: str,
        target_ticker: str = ""
    ) -> Dict[str, Any]:
        """
        정성 서사 지표와 정량 시장 건전성 지표를 결합한 통합 융합 평가 연산
        """
        # 1. Fusion Score 계산
        # Narrative Signal (40%) + Weak Signal Strength (20%) + Market Health (40%)
        fusion_score = (signal_score * 0.40) + (weak_signal_strength * 0.20) + (market_health_score * 0.40)
        fusion_score = min(100.0, max(0.0, fusion_score))

        # 2. Confidence Level & Entry Strategy
        if fusion_score >= 75.0:
            confidence = "High Confidence (강력 진입)"
            confidence_badge = "success"
            rec_position_size = 20.0 # %
            rec_action = "서사와 정량 데이터 모두 완벽 부합. 대장주 핀포인트 적극 포지션 구축 권장."
        elif fusion_score >= 55.0:
            confidence = "Moderate Confidence (확인 진입)"
            confidence_badge = "info"
            rec_position_size = 12.0 # %
            rec_action = "서사 신호 양호. 시장 이평선 지지점 확인 후 2회 분할 진입 권장."
        elif fusion_score >= 35.0:
            confidence = "Low Confidence (소극 관망)"
            confidence_badge = "warning"
            rec_position_size = 5.0 # %
            rec_action = "서사 또는 시장 데이터 일부 미흡. 소액 관망 포지션만 유지."
        else:
            confidence = "No Trade (진입 보류)"
            confidence_badge = "danger"
            rec_position_size = 0.0 # %
            rec_action = "신호가 소음(Noise)에 가깝거나 시장 Risk Off 상태. 매매 보류."

        # 3. Special Fusion Adjustment Logic
        # (서사 신호가 85점 이상으로 압도적일 경우, 시장 Regime이 Weakening이더라도 핵심 밸류체인 핀포인트 매수 허용)
        special_override = False
        override_msg = ""
        if signal_score >= 85.0 and market_regime in ["Weakening", "Neutral"]:
            special_override = True
            override_msg = "💡 [Fusion Alert] 시장 전체 체력은 약화 상태이나, 서사 신호(Signal Score 85+)가 압도적입니다. 서사 밸류체인 최상위 Winner 종목으로 한정하여 핀포인트 진입을 허용합니다."

        return {
            "fusion_score": round(fusion_score, 1),
            "confidence": confidence,
            "confidence_badge": confidence_badge,
            "recommended_position_size_pct": rec_position_size,
            "recommended_action": rec_action,
            "special_override": special_override,
            "override_message": override_msg,
            "breakdown": {
                "narrative_signal_contribution": round(signal_score * 0.40, 1),
                "weak_signal_contribution": round(weak_signal_strength * 0.20, 1),
                "market_health_contribution": round(market_health_score * 0.40, 1)
            }
        }
