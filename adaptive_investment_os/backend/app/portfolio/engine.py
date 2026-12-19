from typing import Dict, Any

from app.core_bridge import HAS_RUST_CORE, aios_core

class PortfolioEngine:
    def __init__(self, default_risk_pct: float = 1.0, default_atr_multiplier: float = 2.0, max_allocation_pct: float = 20.0):
        """
        자금 관리 및 변동성 가중 포지션 사이징 엔진.
        
        :param default_risk_pct: 단일 거래당 감수할 총자산 대비 리스크 비율 (기본값: 1.0%)
        :param default_atr_multiplier: 손절가 설정을 위한 ATR 승수 (기본값: 2.0x ATR)
        :param max_allocation_pct: 단일 종목에 투입 가능한 최대 자산 비중 (기본값: 20.0%)
        """
        self.default_risk_pct = default_risk_pct
        self.default_atr_multiplier = default_atr_multiplier
        self.max_allocation_pct = max_allocation_pct

    def calculate_position(self, total_capital: float, entry_price: float, atr: float, 
                           risk_pct: float = None, atr_multiplier: float = None) -> Dict[str, Any]:
        """
        ATR 지표를 바탕으로 적정 매수 수량, 손절가, 익절 목표가 및 포트폴리오 비중을 연산합니다.
        
        :param total_capital: 총 투자 가능 자산 (원화)
        :param entry_price: 진입 가격 (현재 종가 혹은 돌파 예상 매수가)
        :param atr: 14일 ATR (Average True Range) 값
        :param risk_pct: 단일 거래당 리스크 비율 (없으면 기본값 사용)
        :param atr_multiplier: ATR 승수 (없으면 기본값 사용)
        :return: 포지션 가이드 정보
        """
        risk_pct = risk_pct if risk_pct is not None else self.default_risk_pct
        atr_multiplier = atr_multiplier if atr_multiplier is not None else self.default_atr_multiplier

        if HAS_RUST_CORE:
            return dict(
                aios_core.calculate_position_sizing(
                    float(total_capital),
                    float(entry_price),
                    float(atr),
                    float(risk_pct),
                    float(atr_multiplier),
                    float(self.max_allocation_pct),
                )
            )

        if total_capital <= 0 or entry_price <= 0 or risk_pct <= 0 or self.max_allocation_pct <= 0:
            raise ValueError("total_capital, entry_price, risk_pct, max_allocation_pct must be > 0")

        # 1. 단일 매매 허용 손실 금액 (Risk Amount)
        allowed_risk_amount = total_capital * (risk_pct / 100.0)

        # 2. 손절 범위 (Stop Loss Distance)
        stop_distance = atr * atr_multiplier
        
        # 만약 ATR이 0 이하이거나 비정상적일 경우 기본 10% 손절 범위로 우회 가드
        if stop_distance <= 0:
            stop_distance = entry_price * 0.10
        stop_distance = min(stop_distance, entry_price * 0.99)

        # 3. 매수 수량 (Shares to Buy) = 허용 손실 금액 / 손절 범위
        shares = allowed_risk_amount / stop_distance

        # 4. 포지션 규모 (Position Value)
        position_value = shares * entry_price
        
        # 5. 최대 비중 캡(Max Allocation Cap) 적용
        max_allowed_value = total_capital * (self.max_allocation_pct / 100.0)
        is_capped = False
        
        if position_value > max_allowed_value:
            position_value = max_allowed_value
            shares = position_value / entry_price
            is_capped = True

        # 소수점 아래 주식 수 정밀 변환
        shares = int(shares)
        position_value = shares * entry_price
        actual_allocation_pct = (position_value / total_capital) * 100.0

        # 6. 손절 가격 및 익절 목표가 (Risk/Reward 1:3 기준)
        stop_loss_price = entry_price - stop_distance
        target_price = entry_price + (stop_distance * 3.0)

        return {
            "entry_price": float(entry_price),
            "atr": float(atr),
            "shares": shares,
            "position_value": float(position_value),
            "allocation_pct": float(actual_allocation_pct),
            "allowed_risk": float(allowed_risk_amount),
            "stop_loss": float(stop_loss_price),
            "target": float(target_price),
            "risk_reward_ratio": 3.0,
            "is_capped": is_capped
        }
