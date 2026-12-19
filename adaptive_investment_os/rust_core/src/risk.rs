#[derive(Debug, Clone, PartialEq)]
pub struct PositionSizing {
    pub entry_price: f64,
    pub atr: f64,
    pub shares: i64,
    pub position_value: f64,
    pub allocation_pct: f64,
    pub allowed_risk: f64,
    pub stop_loss: f64,
    pub target: f64,
    pub risk_reward_ratio: f64,
    pub is_capped: bool,
}

#[derive(Debug, Clone, PartialEq)]
pub struct KellySizing {
    pub win_rate_pct: f64,
    pub win_loss_ratio: f64,
    pub volatility_pct: f64,
    pub full_kelly_pct: f64,
    pub half_kelly_pct: f64,
    pub quarter_kelly_pct: f64,
    pub recommended_allocation_mode: String,
    pub recommended_allocation_pct: f64,
}

#[derive(Debug, Clone, PartialEq)]
pub struct VolatilityHarvest {
    pub volatility_harvest_score: f64,
    pub correlation: f64,
    pub asset_volatility_pct: f64,
    pub should_trigger_rebalance: bool,
    pub rebalance_recommendation: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ThesisStage {
    Hypothesis,
    LeadingIndicators,
    Confirmation,
    PositionScaling,
    Invalidation,
}

impl ThesisStage {
    pub fn parse(s: &str) -> Result<Self, String> {
        match s {
            "Hypothesis" => Ok(Self::Hypothesis),
            "Leading Indicators" => Ok(Self::LeadingIndicators),
            "Confirmation" => Ok(Self::Confirmation),
            "Position Scaling" => Ok(Self::PositionScaling),
            "Invalidation" => Ok(Self::Invalidation),
            _ => Err(format!("Unknown ThesisStage: {}", s)),
        }
    }

    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Hypothesis => "Hypothesis",
            Self::LeadingIndicators => "Leading Indicators",
            Self::Confirmation => "Confirmation",
            Self::PositionScaling => "Position Scaling",
            Self::Invalidation => "Invalidation",
        }
    }

    pub fn kelly_scale(&self) -> f64 {
        match self {
            Self::Hypothesis => 0.0,
            Self::LeadingIndicators => 0.25,
            Self::Confirmation => 0.50,
            Self::PositionScaling => 1.00,
            Self::Invalidation => 0.00,
        }
    }
}

#[inline]
fn round_n(v: f64, decimals: i32) -> f64 {
    let factor = 10.0_f64.powi(decimals);
    let r = (v * factor).round() / factor;
    if r == 0.0 { 0.0 } else { r }
}

/// Deterministic position sizing kernel enforcing:
/// - finite positive inputs
/// - strictly positive stop loss (`0 < stop_loss < entry_price < target`)
/// - hard max allocation cap (`position_value <= total_capital * max_allocation_pct / 100`)
pub fn calculate_position_sizing(
    total_capital: f64,
    entry_price: f64,
    atr: f64,
    risk_pct: f64,
    atr_multiplier: f64,
    max_allocation_pct: f64,
) -> Result<PositionSizing, String> {
    if !total_capital.is_finite() || total_capital <= 0.0 {
        return Err("total_capital must be finite and > 0".to_string());
    }
    if !entry_price.is_finite() || entry_price <= 0.0 {
        return Err("entry_price must be finite and > 0".to_string());
    }
    if !risk_pct.is_finite() || risk_pct <= 0.0 {
        return Err("risk_pct must be finite and > 0".to_string());
    }
    if !max_allocation_pct.is_finite() || max_allocation_pct <= 0.0 {
        return Err("max_allocation_pct must be finite and > 0".to_string());
    }

    let allowed_risk_amount = total_capital * (risk_pct / 100.0);
    let raw_dist = if atr.is_finite() && atr_multiplier.is_finite() {
        atr * atr_multiplier
    } else {
        0.0
    };
    let mut stop_distance = if raw_dist <= 0.0 {
        entry_price * 0.10
    } else {
        raw_dist
    };
    // Prevent negative or zero stop_loss even under extreme ATR spikes
    stop_distance = stop_distance.min(entry_price * 0.99);

    let mut shares_f = allowed_risk_amount / stop_distance;
    let mut pos_value = shares_f * entry_price;

    let max_allowed_value = total_capital * (max_allocation_pct / 100.0);
    let mut is_capped = false;
    if pos_value > max_allowed_value {
        pos_value = max_allowed_value;
        shares_f = pos_value / entry_price;
        is_capped = true;
    }

    let shares = shares_f.floor().max(0.0) as i64;
    let final_pos_value = (shares as f64) * entry_price;
    let actual_allocation_pct = (final_pos_value / total_capital) * 100.0;

    let stop_loss_price = entry_price - stop_distance;
    let target_price = entry_price + (stop_distance * 3.0);

    debug_assert!(stop_loss_price > 0.0 && stop_loss_price < entry_price);
    debug_assert!(target_price > entry_price);
    debug_assert!(final_pos_value <= max_allowed_value + 1e-6);

    Ok(PositionSizing {
        entry_price,
        atr,
        shares,
        position_value: final_pos_value,
        allocation_pct: actual_allocation_pct,
        allowed_risk: allowed_risk_amount,
        stop_loss: stop_loss_price,
        target: target_price,
        risk_reward_ratio: 3.0,
        is_capped,
    })
}

pub fn calculate_kelly_sizing(
    win_rate: f64,
    win_loss_ratio: f64,
    volatility: f64,
    max_risk_budget: f64,
) -> KellySizing {
    let p = win_rate.clamp(0.01, 0.99);
    let b = win_loss_ratio.max(0.1);
    let f_star = (p - ((1.0 - p) / b)).max(0.0);

    let safe_vol = if volatility.is_finite() { volatility.max(0.0) } else { 0.0 };
    let vol_scalar = 1.0 / (1.0 + (safe_vol * 2.0));
    let safe_budget = max_risk_budget.max(0.0);
    let adjusted_full_kelly = safe_budget.min(f_star * vol_scalar);
    let half_kelly = adjusted_full_kelly * 0.5;
    let quarter_kelly = adjusted_full_kelly * 0.25;

    let use_half = win_rate >= 0.55;
    let recommended_mode = if use_half { "Half Kelly" } else { "Quarter Kelly" }.to_string();
    let recommended_pct = if use_half {
        round_n(half_kelly * 100.0, 2)
    } else {
        round_n(quarter_kelly * 100.0, 2)
    };

    KellySizing {
        win_rate_pct: round_n(win_rate * 100.0, 1),
        win_loss_ratio: round_n(win_loss_ratio, 2),
        volatility_pct: round_n(safe_vol * 100.0, 1),
        full_kelly_pct: round_n(adjusted_full_kelly * 100.0, 2),
        half_kelly_pct: round_n(half_kelly * 100.0, 2),
        quarter_kelly_pct: round_n(quarter_kelly * 100.0, 2),
        recommended_allocation_mode: recommended_mode,
        recommended_allocation_pct: recommended_pct,
    }
}

pub fn evaluate_volatility_harvest(
    correlation: f64,
    asset_volatility: f64,
    rebalance_cost_pct: f64,
) -> VolatilityHarvest {
    let is_low_corr = correlation < 0.35;
    let has_vol = asset_volatility > 0.20;
    let cost_ok = rebalance_cost_pct < 0.003;

    let mut score = 0.0;
    if is_low_corr {
        score += 40.0;
    }
    if has_vol {
        score += 40.0;
    }
    if cost_ok {
        score += 20.0;
    }
    let should_rebalance = score >= 70.0;
    let rec = if should_rebalance {
        "주기적 변동성 수확(Shannon's Demon Rebalancing) 활성화 권장"
    } else {
        "단기 홀딩 유지"
    }
    .to_string();

    VolatilityHarvest {
        volatility_harvest_score: round_n(score, 1),
        correlation: round_n(correlation, 2),
        asset_volatility_pct: round_n(asset_volatility * 100.0, 1),
        should_trigger_rebalance: should_rebalance,
        rebalance_recommendation: rec,
    }
}

/// Validates legal stage transitions in the 5-stage Thesis Lifecycle state machine:
/// - Any stage may transition to `Invalidation` (kill-switch)
/// - Normal progression/de-escalation allows staying at the same stage or advancing/stepping back by 1 tier
/// - Once in `Invalidation`, a thesis is terminal and cannot jump back to scaling/confirmation
pub fn validate_thesis_transition(current: &str, next: &str) -> Result<f64, String> {
    let cur = ThesisStage::parse(current)?;
    let nxt = ThesisStage::parse(next)?;

    let allowed = match (cur, nxt) {
        (ThesisStage::Hypothesis, ThesisStage::Hypothesis)
        | (ThesisStage::Hypothesis, ThesisStage::LeadingIndicators)
        | (ThesisStage::Hypothesis, ThesisStage::Invalidation) => true,

        (ThesisStage::LeadingIndicators, ThesisStage::Hypothesis)
        | (ThesisStage::LeadingIndicators, ThesisStage::LeadingIndicators)
        | (ThesisStage::LeadingIndicators, ThesisStage::Confirmation)
        | (ThesisStage::LeadingIndicators, ThesisStage::Invalidation) => true,

        (ThesisStage::Confirmation, ThesisStage::LeadingIndicators)
        | (ThesisStage::Confirmation, ThesisStage::Confirmation)
        | (ThesisStage::Confirmation, ThesisStage::PositionScaling)
        | (ThesisStage::Confirmation, ThesisStage::Invalidation) => true,

        (ThesisStage::PositionScaling, ThesisStage::Confirmation)
        | (ThesisStage::PositionScaling, ThesisStage::PositionScaling)
        | (ThesisStage::PositionScaling, ThesisStage::Invalidation) => true,

        (ThesisStage::Invalidation, ThesisStage::Invalidation) => true,
        _ => false,
    };

    if allowed {
        Ok(nxt.kelly_scale())
    } else {
        Err(format!(
            "Illegal thesis stage transition: '{}' -> '{}'",
            cur.as_str(),
            nxt.as_str()
        ))
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct DrawdownBrakeResult {
    pub mode: String,
    pub effective_risk_pct: f64,
    pub allow_risk_off_scout: bool,
    pub current_drawdown_pct: f64,
    pub consecutive_losses: u32,
}

#[derive(Debug, Clone, PartialEq)]
pub struct SectorRiskCheck {
    pub allowed: bool,
    pub allowed_risk_pct: f64,
    pub remaining_risk_pct: f64,
    pub reason: String,
}

/// Automatic Drawdown Brake protecting aggressive swing sizing against losing streaks:
/// - Drawdown >= 10% or >= 5 consecutive losses -> defensive (`<= 0.5%`, Risk Off scout blocked)
/// - Drawdown >= 5% or >= 3 consecutive losses -> caution (`<= 1.0%`)
/// - Otherwise -> normal (`base_risk_pct`)
pub fn compute_drawdown_brake(
    current_drawdown_pct: f64,
    consecutive_losses: u32,
    base_risk_pct: f64,
) -> DrawdownBrakeResult {
    let dd = if current_drawdown_pct.is_finite() {
        current_drawdown_pct.max(0.0)
    } else {
        0.0
    };
    let base = if base_risk_pct.is_finite() {
        base_risk_pct.max(0.0)
    } else {
        0.0
    };

    if dd >= 10.0 || consecutive_losses >= 5 {
        DrawdownBrakeResult {
            mode: "defensive".to_string(),
            effective_risk_pct: base.min(0.5),
            allow_risk_off_scout: false,
            current_drawdown_pct: round_n(dd, 2),
            consecutive_losses,
        }
    } else if dd >= 5.0 || consecutive_losses >= 3 {
        DrawdownBrakeResult {
            mode: "caution".to_string(),
            effective_risk_pct: base.min(1.0),
            allow_risk_off_scout: true,
            current_drawdown_pct: round_n(dd, 2),
            consecutive_losses,
        }
    } else {
        DrawdownBrakeResult {
            mode: "normal".to_string(),
            effective_risk_pct: base,
            allow_risk_off_scout: true,
            current_drawdown_pct: round_n(dd, 2),
            consecutive_losses,
        }
    }
}

/// Enforces sector concentration cap (default max 3 positions, max 3.5% combined open risk).
/// Breakeven/trailing positions already contribute 0% open risk, freeing room for winning sector leaders.
pub fn evaluate_sector_risk_cap(
    sector_open_risk_pct: f64,
    sector_position_count: usize,
    proposed_risk_pct: f64,
    max_sector_positions: usize,
    max_sector_open_risk_pct: f64,
) -> SectorRiskCheck {
    let cur_risk = if sector_open_risk_pct.is_finite() {
        sector_open_risk_pct.max(0.0)
    } else {
        0.0
    };
    let prop = if proposed_risk_pct.is_finite() {
        proposed_risk_pct.max(0.0)
    } else {
        0.0
    };
    let cap_risk = if max_sector_open_risk_pct.is_finite() {
        max_sector_open_risk_pct.max(0.0)
    } else {
        0.0
    };

    if sector_position_count >= max_sector_positions {
        return SectorRiskCheck {
            allowed: false,
            allowed_risk_pct: 0.0,
            remaining_risk_pct: round_n((cap_risk - cur_risk).max(0.0), 2),
            reason: format!("sector_position_cap_reached ({}/{})", sector_position_count, max_sector_positions),
        };
    }

    let remaining = (cap_risk - cur_risk).max(0.0);
    if remaining < 0.25 || prop <= 0.0 {
        return SectorRiskCheck {
            allowed: false,
            allowed_risk_pct: 0.0,
            remaining_risk_pct: round_n(remaining, 2),
            reason: format!("sector_open_risk_cap_reached ({:.2}%/{:.2}%)", cur_risk, cap_risk),
        };
    }

    let allowed_risk = prop.min(remaining);
    SectorRiskCheck {
        allowed: true,
        allowed_risk_pct: round_n(allowed_risk, 4),
        remaining_risk_pct: round_n(remaining, 2),
        reason: if allowed_risk < prop {
            "capped_to_remaining_sector_risk".to_string()
        } else {
            "ok".to_string()
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_position_sizing_standard_and_extreme_invariants() {
        let res = calculate_position_sizing(10_000_000.0, 10_000.0, 500.0, 1.0, 2.0, 20.0).unwrap();
        assert_eq!(res.shares, 100);
        assert_eq!(res.stop_loss, 9_000.0);
        assert_eq!(res.target, 13_000.0);
        assert!(!res.is_capped);

        // Extreme ATR > entry_price must keep stop_loss strictly positive
        let ext = calculate_position_sizing(50_000_000.0, 10_000.0, 50_000.0, 2.0, 2.0, 20.0).unwrap();
        assert!(ext.stop_loss > 0.0 && ext.stop_loss < 10_000.0);
        assert!(ext.allocation_pct <= 20.0001);

        // Invalid capital rejected
        assert!(calculate_position_sizing(0.0, 10_000.0, 500.0, 1.0, 2.0, 20.0).is_err());
    }

    #[test]
    fn test_kelly_monotonicity() {
        for wr in [0.40, 0.55, 0.70, 0.90] {
            let k = calculate_kelly_sizing(wr, 2.2, 0.25, 0.20);
            assert!(0.0 <= k.quarter_kelly_pct);
            assert!(k.quarter_kelly_pct <= k.half_kelly_pct);
            assert!(k.half_kelly_pct <= k.full_kelly_pct);
            assert!(k.full_kelly_pct <= 20.0);
        }
    }

    #[test]
    fn test_thesis_transitions() {
        assert_eq!(validate_thesis_transition("Hypothesis", "Leading Indicators").unwrap(), 0.25);
        assert_eq!(validate_thesis_transition("Leading Indicators", "Confirmation").unwrap(), 0.50);
        assert_eq!(validate_thesis_transition("Confirmation", "Position Scaling").unwrap(), 1.00);
        assert_eq!(validate_thesis_transition("Position Scaling", "Invalidation").unwrap(), 0.00);

        // Illegal jumps
        assert!(validate_thesis_transition("Hypothesis", "Position Scaling").is_err());
        assert!(validate_thesis_transition("Invalidation", "Confirmation").is_err());
    }

    #[test]
    fn test_drawdown_brake_and_sector_risk_cap() {
        let normal = compute_drawdown_brake(2.0, 1, 1.5);
        assert_eq!(normal.mode, "normal");
        assert_eq!(normal.effective_risk_pct, 1.5);
        assert!(normal.allow_risk_off_scout);

        let caution_dd = compute_drawdown_brake(5.5, 0, 1.5);
        assert_eq!(caution_dd.mode, "caution");
        assert_eq!(caution_dd.effective_risk_pct, 1.0);
        assert!(caution_dd.allow_risk_off_scout);

        let caution_loss = compute_drawdown_brake(1.0, 3, 2.0);
        assert_eq!(caution_loss.mode, "caution");
        assert_eq!(caution_loss.effective_risk_pct, 1.0);

        let def_dd = compute_drawdown_brake(10.0, 0, 1.5);
        assert_eq!(def_dd.mode, "defensive");
        assert_eq!(def_dd.effective_risk_pct, 0.5);
        assert!(!def_dd.allow_risk_off_scout);

        let def_loss = compute_drawdown_brake(2.0, 5, 0.4);
        assert_eq!(def_loss.mode, "defensive");
        assert_eq!(def_loss.effective_risk_pct, 0.4);
        assert!(!def_loss.allow_risk_off_scout);

        // Sector risk cap checks
        let ok = evaluate_sector_risk_cap(1.5, 1, 1.5, 3, 3.5);
        assert!(ok.allowed);
        assert_eq!(ok.allowed_risk_pct, 1.5);

        let clamped = evaluate_sector_risk_cap(2.6, 2, 1.5, 3, 3.5);
        assert!(clamped.allowed);
        assert!((clamped.allowed_risk_pct - 0.9).abs() < 1e-4);

        let count_blocked = evaluate_sector_risk_cap(0.0, 3, 1.0, 3, 3.5);
        assert!(!count_blocked.allowed);

        let risk_blocked = evaluate_sector_risk_cap(3.35, 2, 1.0, 3, 3.5);
        assert!(!risk_blocked.allowed);
    }
}
