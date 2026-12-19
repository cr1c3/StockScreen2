"""
Kelly Position Engine & Volatility Harvest Engine for AIOS vNext
Calculates Fractional Kelly Sizing (Quarter Kelly, Half Kelly, Full Kelly)
and Shannon's Demon Volatility Harvest rebalancing triggers.
"""
import math
from typing import Dict, Any, List

from app.core_bridge import HAS_RUST_CORE, aios_core

class KellyPositionEngine:
    def __init__(self, max_portfolio_risk_budget: float = 0.20):
        self.max_risk_budget = max_portfolio_risk_budget

    def calculate_kelly_fraction(self, win_rate: float, win_loss_ratio: float) -> float:
        """
        Full Kelly formula: f* = p - (1 - p) / b
        where p = win rate, b = win/loss ratio (payoff ratio)
        """
        p = max(0.01, min(0.99, win_rate))
        b = max(0.1, win_loss_ratio)
        f_star = p - ((1.0 - p) / b)
        return max(0.0, f_star)

    def compute_position_sizing(self, win_rate: float, win_loss_ratio: float, volatility: float) -> Dict[str, Any]:
        """
        Computes Full, Half, and Quarter Kelly sizes with volatility scaling & risk budget cap.
        """
        if HAS_RUST_CORE:
            return dict(
                aios_core.calculate_kelly_sizing(
                    float(win_rate),
                    float(win_loss_ratio),
                    float(volatility),
                    float(self.max_risk_budget),
                )
            )

        full_kelly = self.calculate_kelly_fraction(win_rate, win_loss_ratio)
        
        # Volatility penalty adjustment: higher volatility reduces Kelly fraction to avoid drawdowns
        vol_scalar = 1.0 / (1.0 + (max(0.0, volatility) * 2.0))
        adjusted_full_kelly = min(self.max_risk_budget, full_kelly * vol_scalar)

        half_kelly = adjusted_full_kelly * 0.5
        quarter_kelly = adjusted_full_kelly * 0.25

        return {
            "win_rate_pct": round(win_rate * 100, 1),
            "win_loss_ratio": round(win_loss_ratio, 2),
            "volatility_pct": round(max(0.0, volatility) * 100, 1),
            "full_kelly_pct": round(adjusted_full_kelly * 100, 2),
            "half_kelly_pct": round(half_kelly * 100, 2),
            "quarter_kelly_pct": round(quarter_kelly * 100, 2),
            "recommended_allocation_mode": "Half Kelly" if win_rate >= 0.55 else "Quarter Kelly",
            "recommended_allocation_pct": round(half_kelly * 100, 2) if win_rate >= 0.55 else round(quarter_kelly * 100, 2)
        }

    def evaluate_volatility_harvest(self, correlation: float, asset_volatility: float, rebalance_cost_pct: float = 0.0015) -> Dict[str, Any]:
        """
        Shannon's Demon Volatility Harvest evaluation.
        Conditions: Mean-reverting tendency, low correlation, sufficient volatility, low transaction cost.
        """
        if HAS_RUST_CORE:
            return dict(
                aios_core.evaluate_volatility_harvest(
                    float(correlation),
                    float(asset_volatility),
                    float(rebalance_cost_pct),
                )
            )
        is_low_correlation = correlation < 0.35
        has_sufficient_volatility = asset_volatility > 0.20 # >20% annualized vol
        cost_effective = rebalance_cost_pct < 0.003

        harvest_score = 0.0
        if is_low_correlation: harvest_score += 40.0
        if has_sufficient_volatility: harvest_score += 40.0
        if cost_effective: harvest_score += 20.0

        should_rebalance = harvest_score >= 70.0

        return {
            "volatility_harvest_score": round(harvest_score, 1),
            "correlation": round(correlation, 2),
            "asset_volatility_pct": round(asset_volatility * 100, 1),
            "should_trigger_rebalance": should_rebalance,
            "rebalance_recommendation": "주기적 변동성 수확(Shannon's Demon Rebalancing) 활성화 권장" if should_rebalance else "단기 홀딩 유지"
        }
