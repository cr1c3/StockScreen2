use rayon::prelude::*;

use crate::risk::{compute_drawdown_brake, evaluate_sector_risk_cap};

#[derive(Debug, Clone, Copy)]
pub struct PriceBar {
    pub open: f64,
    pub high: f64,
    pub low: f64,
    pub close: f64,
}

#[derive(Debug, Clone, Copy)]
pub struct CandidateEntry {
    pub ticker_idx: usize,
    pub close_price: f64,
}

#[derive(Debug, Clone, Copy)]
pub struct BacktestParams {
    pub holding_days: i32,
    pub capital: f64,
    pub stop_loss_scale: f64,
    pub target_scale: f64,
}

#[derive(Debug, Clone)]
pub struct BacktestInput {
    pub num_days: usize,
    pub num_tickers: usize,
    pub date_strs: Vec<String>,
    pub ticker_names: Vec<String>,
    pub entry_active: Vec<bool>,
    pub regimes: Vec<String>,
    /// Flat row-major `[ticker_idx * num_days + day_idx]`
    pub prices_flat: Vec<Option<PriceBar>>,
    pub beta_etf_prices: Vec<Option<PriceBar>>,
    pub candidates_by_day: Vec<Vec<CandidateEntry>>,
}

#[derive(Debug, Clone)]
pub struct TradeRecord {
    pub ticker: String,
    pub entry_date: String,
    pub entry_price: f64,
    pub exit_date: String,
    pub exit_price: f64,
    pub return_pct: f64,
    pub pnl: f64,
    pub shares: i64,
    pub position_value: f64,
    pub exit_reason: String,
}

#[derive(Debug, Clone)]
pub struct DailyEquityPoint {
    pub date: String,
    pub equity: f64,
}

#[derive(Debug, Clone)]
pub struct BacktestOutput {
    pub total_trades: usize,
    pub winning_trades: usize,
    pub losing_trades: usize,
    pub win_rate: f64,
    pub avg_return_pct: f64,
    pub profit_factor: f64,
    pub net_profit: f64,
    pub strategy_return_pct: f64,
    pub max_drawdown_pct: f64,
    pub sharpe_ratio: f64,
    pub trades: Vec<TradeRecord>,
    pub daily_equity: Vec<DailyEquityPoint>,
}

#[derive(Debug, Clone)]
pub struct SweepSummary {
    pub holding_days: i32,
    pub stop_loss_scale: f64,
    pub target_scale: f64,
    pub total_trades: usize,
    pub win_rate: f64,
    pub avg_return_pct: f64,
    pub profit_factor: f64,
    pub net_profit: f64,
    pub strategy_return_pct: f64,
    pub max_drawdown_pct: f64,
    pub sharpe_ratio: f64,
}

#[derive(Debug, Clone)]
struct ActivePosition {
    ticker_idx: Option<usize>, // None => Beta ETF slot
    ticker_label: String,
    entry_date: String,
    entry_price: f64,
    stop_loss: f64,
    target: f64,
    holding_days_left: i32,
    shares: i64,
    position_value: f64,
}

#[inline]
fn regime_rules(regime: &str, stop_scale: f64, target_scale: f64) -> (usize, f64, f64, f64) {
    let (slots, alloc, sl, tgt) = match regime {
        "Bull" => (5, 0.20, 0.07, 0.21),
        "Constructive" => (3, 0.15, 0.06, 0.18),
        "Neutral" => (2, 0.10, 0.05, 0.15),
        "Weakening" => (1, 0.05, 0.04, 0.10),
        _ => (0, 0.0, 0.0, 0.0),
    };
    (slots, alloc, (sl * stop_scale).clamp(0.005, 0.90), (tgt * target_scale).max(0.01))
}

fn compute_drawdown_and_sharpe(daily_equity: &[DailyEquityPoint]) -> (f64, f64) {
    if daily_equity.is_empty() {
        return (0.0, 0.0);
    }
    let mut peak = daily_equity[0].equity;
    let mut max_dd = 0.0_f64;
    let mut rets = Vec::with_capacity(daily_equity.len().saturating_sub(1));

    for (i, pt) in daily_equity.iter().enumerate() {
        if pt.equity > peak {
            peak = pt.equity;
        }
        if peak > 0.0 {
            let dd = ((peak - pt.equity) / peak) * 100.0;
            if dd > max_dd {
                max_dd = dd;
            }
        }
        if i > 0 {
            let prev = daily_equity[i - 1].equity;
            if prev > 0.0 {
                rets.push((pt.equity - prev) / prev);
            }
        }
    }

    let sharpe = if rets.len() >= 2 {
        let mean = rets.iter().sum::<f64>() / rets.len() as f64;
        let var = rets.iter().map(|&r| (r - mean) * (r - mean)).sum::<f64>() / rets.len() as f64;
        let std = var.sqrt();
        if std > 1e-12 {
            (mean / std) * 252.0_f64.sqrt()
        } else {
            0.0
        }
    } else {
        0.0
    };

    ((max_dd * 100.0).round() / 100.0, (sharpe * 100.0).round() / 100.0)
}

pub fn simulate_backtest(input: &BacktestInput, params: &BacktestParams, record_trades: bool) -> BacktestOutput {
    if input.num_days == 0 {
        return BacktestOutput {
            total_trades: 0,
            winning_trades: 0,
            losing_trades: 0,
            win_rate: 0.0,
            avg_return_pct: 0.0,
            profit_factor: 0.0,
            net_profit: 0.0,
            strategy_return_pct: 0.0,
            max_drawdown_pct: 0.0,
            sharpe_ratio: 0.0,
            trades: Vec::new(),
            daily_equity: Vec::new(),
        };
    }

    let mut cash = params.capital;
    let mut active_positions: Vec<ActivePosition> = Vec::with_capacity(8);
    let mut trades: Vec<TradeRecord> = Vec::new();
    let mut daily_equity: Vec<DailyEquityPoint> = Vec::with_capacity(input.num_days);

    let mut total_trades: usize = 0;
    let mut winning_trades: usize = 0;
    let mut sum_return_pct: f64 = 0.0;
    let mut total_gains: f64 = 0.0;
    let mut total_losses: f64 = 0.0;

    for day_idx in 0..input.num_days {
        let t_date = &input.date_strs[day_idx];

        // A. Evaluate exits on existing positions
        let mut remaining: Vec<ActivePosition> = Vec::with_capacity(active_positions.len());
        for mut pos in active_positions.drain(..) {
            let price_opt = match pos.ticker_idx {
                Some(tid) => input.prices_flat[tid * input.num_days + day_idx],
                None => input.beta_etf_prices.get(day_idx).copied().flatten(),
            };

            let exit_outcome: Option<(f64, &'static str)> = match price_opt {
                None => {
                    pos.holding_days_left -= 1;
                    if pos.holding_days_left <= 0 {
                        Some((pos.entry_price, "Time Exit (No Data)"))
                    } else {
                        None
                    }
                }
                Some(bar) => {
                    if bar.low <= pos.stop_loss {
                        let ep = if bar.open <= pos.stop_loss { bar.open } else { pos.stop_loss };
                        Some((ep, "Stop Loss"))
                    } else if bar.high >= pos.target {
                        let ep = if bar.open >= pos.target { bar.open } else { pos.target };
                        Some((ep, "Target Limit"))
                    } else {
                        pos.holding_days_left -= 1;
                        if pos.holding_days_left <= 0 {
                            Some((bar.close, "Time Exit"))
                        } else {
                            None
                        }
                    }
                }
            };

            if let Some((exit_price, reason)) = exit_outcome {
                let return_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100.0;
                let pnl = pos.position_value * (return_pct / 100.0);
                total_trades += 1;
                sum_return_pct += return_pct;
                if pnl > 0.0 {
                    winning_trades += 1;
                    total_gains += pnl;
                } else {
                    total_losses += pnl.abs();
                }
                cash += pos.position_value + pnl;

                if record_trades {
                    trades.push(TradeRecord {
                        ticker: pos.ticker_label,
                        entry_date: pos.entry_date,
                        entry_price: pos.entry_price,
                        exit_date: t_date.clone(),
                        exit_price,
                        return_pct,
                        pnl,
                        shares: pos.shares,
                        position_value: pos.position_value,
                        exit_reason: reason.to_string(),
                    });
                }
            } else {
                remaining.push(pos);
            }
        }
        active_positions = remaining;

        // B. Scan new entries inside [start_date, end_date]
        if *input.entry_active.get(day_idx).unwrap_or(&false) {
            let regime = input.regimes.get(day_idx).map(|s| s.as_str()).unwrap_or("Bull");
            let (max_slots, allocation_pct, stop_loss_pct, target_pct) =
                regime_rules(regime, params.stop_loss_scale, params.target_scale);

            if active_positions.len() < max_slots && allocation_pct > 0.0 {
                if let Some(day_cands) = input.candidates_by_day.get(day_idx) {
                    for cand in day_cands {
                        if active_positions.len() >= max_slots {
                            break;
                        }
                        if active_positions.iter().any(|p| p.ticker_idx == Some(cand.ticker_idx)) {
                            continue;
                        }
                        let entry_price = cand.close_price;
                        if entry_price <= 0.0 {
                            continue;
                        }
                        let current_equity: f64 = cash + active_positions.iter().map(|p| p.position_value).sum::<f64>();
                        let target_alloc = current_equity * allocation_pct;
                        let pos_value = cash.min(target_alloc);
                        if pos_value < entry_price {
                            continue;
                        }
                        let shares = (pos_value / entry_price).floor() as i64;
                        if shares <= 0 {
                            continue;
                        }
                        let actual_pos_value = (shares as f64) * entry_price;
                        cash -= actual_pos_value;

                        active_positions.push(ActivePosition {
                            ticker_idx: Some(cand.ticker_idx),
                            ticker_label: input.ticker_names[cand.ticker_idx].clone(),
                            entry_date: t_date.clone(),
                            entry_price,
                            stop_loss: entry_price * (1.0 - stop_loss_pct),
                            target: entry_price * (1.0 + target_pct),
                            holding_days_left: params.holding_days,
                            shares,
                            position_value: actual_pos_value,
                        });
                    }
                }

                // Beta ETF fallback slots in Bull / Constructive
                if active_positions.len() < max_slots && (regime == "Bull" || regime == "Constructive") {
                    if let Some(beta_bar) = input.beta_etf_prices.get(day_idx).copied().flatten() {
                        let empty_slots = max_slots - active_positions.len();
                        for _ in 0..empty_slots {
                            let entry_price = beta_bar.close;
                            if entry_price <= 0.0 {
                                break;
                            }
                            let current_equity: f64 =
                                cash + active_positions.iter().map(|p| p.position_value).sum::<f64>();
                            let target_alloc = current_equity * allocation_pct;
                            let pos_value = cash.min(target_alloc);
                            if pos_value < entry_price {
                                break;
                            }
                            let shares = (pos_value / entry_price).floor() as i64;
                            if shares <= 0 {
                                break;
                            }
                            let actual_pos_value = (shares as f64) * entry_price;
                            cash -= actual_pos_value;
                            let suffix = active_positions.len();

                            active_positions.push(ActivePosition {
                                ticker_idx: None,
                                ticker_label: format!("069500.KS_beta_{}", suffix),
                                entry_date: t_date.clone(),
                                entry_price,
                                stop_loss: entry_price * (1.0 - stop_loss_pct),
                                target: entry_price * (1.0 + target_pct),
                                holding_days_left: params.holding_days,
                                shares,
                                position_value: actual_pos_value,
                            });
                        }
                    }
                }
            }
        }

        let current_equity: f64 = cash + active_positions.iter().map(|p| p.position_value).sum::<f64>();
        daily_equity.push(DailyEquityPoint {
            date: t_date.clone(),
            equity: current_equity,
        });
    }

    let losing_trades = total_trades.saturating_sub(winning_trades);
    let win_rate = if total_trades > 0 {
        (winning_trades as f64 / total_trades as f64) * 100.0
    } else {
        0.0
    };
    let avg_return_pct = if total_trades > 0 {
        sum_return_pct / total_trades as f64
    } else {
        0.0
    };
    let profit_factor = if total_losses > 0.0 {
        total_gains / total_losses
    } else if total_gains > 0.0 {
        99.9
    } else {
        0.0
    };

    let final_equity: f64 = cash + active_positions.iter().map(|p| p.position_value).sum::<f64>();
    let net_profit = final_equity - params.capital;
    let strategy_return_pct = if params.capital > 0.0 {
        (net_profit / params.capital) * 100.0
    } else {
        0.0
    };
    let (max_drawdown_pct, sharpe_ratio) = compute_drawdown_and_sharpe(&daily_equity);

    BacktestOutput {
        total_trades,
        winning_trades,
        losing_trades,
        win_rate,
        avg_return_pct,
        profit_factor,
        net_profit,
        strategy_return_pct,
        max_drawdown_pct,
        sharpe_ratio,
        trades,
        daily_equity,
    }
}

pub fn sweep_backtest_params(input: &BacktestInput, param_grid: &[BacktestParams]) -> Vec<SweepSummary> {
    let mut results: Vec<SweepSummary> = param_grid
        .par_iter()
        .map(|params| {
            let out = simulate_backtest(input, params, false);
            SweepSummary {
                holding_days: params.holding_days,
                stop_loss_scale: params.stop_loss_scale,
                target_scale: params.target_scale,
                total_trades: out.total_trades,
                win_rate: (out.win_rate * 100.0).round() / 100.0,
                avg_return_pct: (out.avg_return_pct * 100.0).round() / 100.0,
                profit_factor: (out.profit_factor * 100.0).round() / 100.0,
                net_profit: out.net_profit.round(),
                strategy_return_pct: (out.strategy_return_pct * 100.0).round() / 100.0,
                max_drawdown_pct: out.max_drawdown_pct,
                sharpe_ratio: out.sharpe_ratio,
            }
        })
        .collect();

    results.sort_by(|a, b| {
        b.strategy_return_pct
            .partial_cmp(&a.strategy_return_pct)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| b.sharpe_ratio.partial_cmp(&a.sharpe_ratio).unwrap_or(std::cmp::Ordering::Equal))
    });
    results
}

// =========================================================================
// V2 Realistic Event-Driven Backtester (t+1 Open, Costs, Trailing, Caps)
// =========================================================================

#[derive(Debug, Clone, Copy)]
pub struct CandidateV2 {
    pub ticker_idx: usize,
    pub ref_close: f64,
    pub score: f64,
    pub stop_pct: f64,
    pub is_scout_eligible: bool,
}

#[derive(Debug, Clone, Copy)]
pub struct BacktestV2Config {
    pub capital: f64,
    pub holding_days: i32,
    pub round_trip_cost_bps: f64,
    pub max_gap_up_pct: f64,
    pub partial_tp_pct: f64,
    pub fixed_tp_pct: f64,
    pub breakeven_buffer_pct: f64,
    pub use_ma10_trailing: bool,
    pub use_next_open: bool,
    pub use_drawdown_brake: bool,
    pub use_regime_caps: bool,
    pub max_sector_positions: usize,
    pub max_sector_open_risk_pct: f64,
    pub min_score_bull: f64,
    pub min_score_constructive: f64,
    pub min_score_neutral: f64,
    pub min_score_weakening: f64,
}

#[derive(Debug, Clone)]
pub struct BacktestV2Input {
    pub num_days: usize,
    pub num_tickers: usize,
    pub date_strs: Vec<String>,
    pub ticker_names: Vec<String>,
    pub ticker_sectors: Vec<usize>,
    pub entry_active: Vec<bool>,
    pub regimes: Vec<String>,
    pub prices_flat: Vec<Option<PriceBar>>,
    pub ma10_flat: Vec<Option<f64>>,
    pub candidates_by_day: Vec<Vec<CandidateV2>>,
}

#[derive(Debug, Clone)]
pub struct BacktestV2Output {
    pub total_trades: usize,
    pub winning_trades: usize,
    pub losing_trades: usize,
    pub win_rate: f64,
    pub avg_return_pct: f64,
    pub profit_factor: f64,
    pub net_profit: f64,
    pub strategy_return_pct: f64,
    pub max_drawdown_pct: f64,
    pub sharpe_ratio: f64,
    pub skipped_gap_entries: usize,
    pub partial_tp_count: usize,
    pub trades: Vec<TradeRecord>,
    pub daily_equity: Vec<DailyEquityPoint>,
}

#[derive(Debug, Clone)]
struct ActivePosV2 {
    ticker_idx: usize,
    sector_idx: usize,
    ticker_label: String,
    entry_date: String,
    entry_price: f64,
    entry_cost_per_share: f64,
    last_close: f64,
    stop_loss: f64,
    first_target: f64,
    fixed_target: Option<f64>,
    partial_taken: bool,
    open_risk_pct: f64,
    holding_days_left: i32,
    shares: i64,
}

#[inline]
fn regime_rules_v2(regime: &str, cfg: &BacktestV2Config) -> (usize, f64, f64, f64) {
    if !cfg.use_regime_caps {
        return (5, 0.20, 1.5, 0.0);
    }
    match regime {
        "Bull" => (5, 0.25, 1.5, cfg.min_score_bull),
        "Constructive" => (4, 0.20, 1.5, cfg.min_score_constructive),
        "Neutral" => (2, 0.15, 1.0, cfg.min_score_neutral),
        "Weakening" => (1, 0.12, 0.75, cfg.min_score_weakening),
        _ => (1, 0.10, 0.75, 82.0), // Risk Off scout-only
    }
}

pub fn simulate_backtest_v2(
    input: &BacktestV2Input,
    cfg: &BacktestV2Config,
    record_trades: bool,
) -> BacktestV2Output {
    if input.num_days == 0 {
        return BacktestV2Output {
            total_trades: 0,
            winning_trades: 0,
            losing_trades: 0,
            win_rate: 0.0,
            avg_return_pct: 0.0,
            profit_factor: 0.0,
            net_profit: 0.0,
            strategy_return_pct: 0.0,
            max_drawdown_pct: 0.0,
            sharpe_ratio: 0.0,
            skipped_gap_entries: 0,
            partial_tp_count: 0,
            trades: Vec::new(),
            daily_equity: Vec::new(),
        };
    }

    let side_cost_rate = (cfg.round_trip_cost_bps.max(0.0) / 2.0) / 10_000.0;
    let mut cash = cfg.capital;
    let mut peak_equity = cfg.capital;
    let mut consecutive_losses: u32 = 0;

    let mut active_positions: Vec<ActivePosV2> = Vec::with_capacity(8);
    let mut pending_signals: Vec<(String, CandidateV2)> = Vec::new();
    let mut trades: Vec<TradeRecord> = Vec::new();
    let mut daily_equity: Vec<DailyEquityPoint> = Vec::with_capacity(input.num_days);

    let mut total_trades: usize = 0;
    let mut winning_trades: usize = 0;
    let mut sum_return_pct: f64 = 0.0;
    let mut total_gains: f64 = 0.0;
    let mut total_losses: f64 = 0.0;
    let mut skipped_gap_entries: usize = 0;
    let mut partial_tp_count: usize = 0;

    let execute_entries = |day_idx: usize,
                           t_date: &str,
                           regime: &str,
                           cands: &[CandidateV2],
                           use_open: bool,
                           cash_ref: &mut f64,
                           peak_ref: f64,
                           cons_losses: u32,
                           active_ref: &mut Vec<ActivePosV2>,
                           skipped_ref: &mut usize| {
        let (max_slots, max_weight_frac, base_risk_pct, min_score) = regime_rules_v2(regime, cfg);
        let current_equity = *cash_ref
            + active_ref
                .iter()
                .map(|p| (p.shares as f64) * p.last_close)
                .sum::<f64>();
        let dd_pct = if peak_ref > 0.0 {
            ((peak_ref - current_equity) / peak_ref * 100.0).max(0.0)
        } else {
            0.0
        };
        let brake = if cfg.use_drawdown_brake {
            compute_drawdown_brake(dd_pct, cons_losses, base_risk_pct)
        } else {
            compute_drawdown_brake(0.0, 0, base_risk_pct)
        };

        if active_ref.len() >= max_slots {
            return;
        }

        let mut sorted: Vec<CandidateV2> = cands.to_vec();
        sorted.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap_or(std::cmp::Ordering::Equal));

        for cand in sorted {
            if active_ref.len() >= max_slots {
                break;
            }
            if cfg.use_regime_caps {
                if regime == "Risk Off" {
                    if !brake.allow_risk_off_scout || !cand.is_scout_eligible {
                        continue;
                    }
                } else if cand.score < min_score {
                    continue;
                }
            }
            if active_ref.iter().any(|p| p.ticker_idx == cand.ticker_idx) {
                continue;
            }

            let bar_opt = input.prices_flat[cand.ticker_idx * input.num_days + day_idx];
            let bar = match bar_opt {
                Some(b) if b.open > 0.0 && b.close > 0.0 => b,
                _ => continue,
            };

            let entry_price = if use_open { bar.open } else { bar.close };
            let ref_close = if cand.ref_close > 0.0 { cand.ref_close } else { entry_price };
            if use_open && entry_price > ref_close * (1.0 + cfg.max_gap_up_pct / 100.0) {
                *skipped_ref += 1;
                continue;
            }

            let max_stop = if regime == "Risk Off" && cfg.use_regime_caps { 6.0 } else { 8.0 };
            let eff_stop_pct = cand.stop_pct.clamp(2.0, max_stop);
            let stop_loss = entry_price * (1.0 - eff_stop_pct / 100.0);
            if stop_loss <= 0.0 || (use_open && bar.open <= stop_loss) {
                *skipped_ref += 1;
                continue;
            }

            let sec_idx = input.ticker_sectors.get(cand.ticker_idx).copied().unwrap_or(0);
            let sec_count = active_ref.iter().filter(|p| p.sector_idx == sec_idx).count();
            let sec_open_risk: f64 = active_ref
                .iter()
                .filter(|p| p.sector_idx == sec_idx)
                .map(|p| p.open_risk_pct)
                .sum();

            let mut target_risk = brake.effective_risk_pct;
            if cfg.use_regime_caps && regime == "Bull" && cand.score >= 80.0 && brake.mode == "normal" {
                target_risk = 2.0;
            }

            let sec_check = evaluate_sector_risk_cap(
                sec_open_risk,
                sec_count,
                target_risk,
                cfg.max_sector_positions,
                cfg.max_sector_open_risk_pct,
            );
            if !sec_check.allowed {
                continue;
            }

            let eq_now = *cash_ref
                + active_ref
                    .iter()
                    .map(|p| (p.shares as f64) * p.last_close)
                    .sum::<f64>();
            let allowed_risk_amt = eq_now * (sec_check.allowed_risk_pct / 100.0);
            let stop_dist = entry_price - stop_loss;
            let raw_shares = allowed_risk_amt / stop_dist;
            let max_pos_val = (eq_now * max_weight_frac).min(*cash_ref / (1.0 + side_cost_rate));
            let pos_val = (raw_shares * entry_price).min(max_pos_val);
            if pos_val < entry_price {
                continue;
            }
            let shares = (pos_val / entry_price).floor() as i64;
            if shares <= 0 {
                continue;
            }

            let gross_entry = (shares as f64) * entry_price;
            let entry_fee = gross_entry * side_cost_rate;
            if gross_entry + entry_fee > *cash_ref {
                continue;
            }
            *cash_ref -= gross_entry + entry_fee;

            let realized_open_risk_pct = if eq_now > 0.0 {
                ((shares as f64) * stop_dist / eq_now) * 100.0
            } else {
                0.0
            };

            let fixed_target = if cfg.fixed_tp_pct > 0.0 && cfg.fixed_tp_pct < 500.0 {
                Some(entry_price * (1.0 + cfg.fixed_tp_pct / 100.0))
            } else {
                None
            };

            active_ref.push(ActivePosV2 {
                ticker_idx: cand.ticker_idx,
                sector_idx: sec_idx,
                ticker_label: input.ticker_names[cand.ticker_idx].clone(),
                entry_date: t_date.to_string(),
                entry_price,
                entry_cost_per_share: entry_price * side_cost_rate,
                last_close: bar.close,
                stop_loss,
                first_target: entry_price * (1.0 + cfg.partial_tp_pct / 100.0),
                fixed_target,
                partial_taken: false,
                open_risk_pct: realized_open_risk_pct,
                holding_days_left: cfg.holding_days,
                shares,
            });
        }
    };

    for day_idx in 0..input.num_days {
        let t_date = &input.date_strs[day_idx];

        // 1. Execute yesterday's queued signals at today's open
        if cfg.use_next_open && !pending_signals.is_empty() {
            let sig_regime = pending_signals[0].0.clone();
            let cands: Vec<CandidateV2> = pending_signals.drain(..).map(|(_, c)| c).collect();
            execute_entries(
                day_idx,
                t_date,
                &sig_regime,
                &cands,
                true,
                &mut cash,
                peak_equity,
                consecutive_losses,
                &mut active_positions,
                &mut skipped_gap_entries,
            );
        }

        // 2. Evaluate exits & update mark-to-market close prices
        let mut remaining: Vec<ActivePosV2> = Vec::with_capacity(active_positions.len());
        for mut pos in active_positions.drain(..) {
            let bar_opt = input.prices_flat[pos.ticker_idx * input.num_days + day_idx];
            match bar_opt {
                None => {
                    pos.holding_days_left -= 1;
                    if pos.holding_days_left <= 0 {
                        let gross_exit = (pos.shares as f64) * pos.last_close;
                        let exit_fee = gross_exit * side_cost_rate;
                        let entry_basis = (pos.shares as f64) * (pos.entry_price + pos.entry_cost_per_share);
                        let net_proceeds = gross_exit - exit_fee;
                        let pnl = net_proceeds - entry_basis;
                        let ret_pct = (pnl / entry_basis) * 100.0;
                        cash += net_proceeds;
                        total_trades += 1;
                        sum_return_pct += ret_pct;
                        if pnl > 0.0 {
                            winning_trades += 1;
                            total_gains += pnl;
                            consecutive_losses = 0;
                        } else {
                            total_losses += pnl.abs();
                            consecutive_losses += 1;
                        }
                        if record_trades {
                            trades.push(TradeRecord {
                                ticker: pos.ticker_label,
                                entry_date: pos.entry_date,
                                entry_price: pos.entry_price,
                                exit_date: t_date.clone(),
                                exit_price: pos.last_close,
                                return_pct: ret_pct,
                                pnl,
                                shares: pos.shares,
                                position_value: entry_basis,
                                exit_reason: "Time Exit (No Data)".to_string(),
                            });
                        }
                    } else {
                        remaining.push(pos);
                    }
                }
                Some(bar) => {
                    pos.last_close = bar.close;
                    let mut closed_reason: Option<(f64, &'static str)> = None;

                    if bar.low <= pos.stop_loss {
                        let ep = bar.open.min(pos.stop_loss);
                        closed_reason = Some((ep, if pos.partial_taken { "Breakeven Stop" } else { "Stop Loss" }));
                    } else if let Some(ft) = pos.fixed_target {
                        if bar.high >= ft {
                            closed_reason = Some((bar.open.max(ft), "Target Limit"));
                        } else {
                            pos.holding_days_left -= 1;
                            if pos.holding_days_left <= 0 {
                                closed_reason = Some((bar.close, "Time Exit"));
                            }
                        }
                    } else if !pos.partial_taken && bar.high >= pos.first_target {
                        pos.partial_taken = true;
                        pos.open_risk_pct = 0.0;
                        partial_tp_count += 1;
                        let be_stop = pos.entry_price * (1.0 + cfg.breakeven_buffer_pct / 100.0);
                        pos.stop_loss = pos.stop_loss.max(be_stop);

                        if pos.shares >= 2 {
                            let sell_shares = pos.shares / 2;
                            let sell_price = bar.open.max(pos.first_target);
                            let gross_exit = (sell_shares as f64) * sell_price;
                            let exit_fee = gross_exit * side_cost_rate;
                            let entry_basis = (sell_shares as f64) * (pos.entry_price + pos.entry_cost_per_share);
                            let net_proceeds = gross_exit - exit_fee;
                            let pnl = net_proceeds - entry_basis;
                            let ret_pct = (pnl / entry_basis) * 100.0;
                            cash += net_proceeds;
                            pos.shares -= sell_shares;
                            total_trades += 1;
                            sum_return_pct += ret_pct;
                            if pnl > 0.0 {
                                winning_trades += 1;
                                total_gains += pnl;
                                consecutive_losses = 0;
                            } else {
                                total_losses += pnl.abs();
                                consecutive_losses += 1;
                            }
                            if record_trades {
                                trades.push(TradeRecord {
                                    ticker: pos.ticker_label.clone(),
                                    entry_date: pos.entry_date.clone(),
                                    entry_price: pos.entry_price,
                                    exit_date: t_date.clone(),
                                    exit_price: sell_price,
                                    return_pct: ret_pct,
                                    pnl,
                                    shares: sell_shares,
                                    position_value: entry_basis,
                                    exit_reason: "Partial TP (+10%)".to_string(),
                                });
                            }
                        }
                        pos.holding_days_left -= 1;
                        if pos.holding_days_left <= 0 {
                            closed_reason = Some((bar.close, "Time Exit"));
                        }
                    } else if pos.partial_taken && cfg.use_ma10_trailing {
                        let ma10_opt = input.ma10_flat.get(pos.ticker_idx * input.num_days + day_idx).copied().flatten();
                        if let Some(m10) = ma10_opt {
                            if bar.close < m10 {
                                closed_reason = Some((bar.close, "MA10 Trailing Exit"));
                            }
                        }
                        if closed_reason.is_none() {
                            pos.holding_days_left -= 1;
                            if pos.holding_days_left <= 0 {
                                closed_reason = Some((bar.close, "Time Exit"));
                            }
                        }
                    } else {
                        pos.holding_days_left -= 1;
                        if pos.holding_days_left <= 0 {
                            closed_reason = Some((bar.close, "Time Exit"));
                        }
                    }

                    if let Some((exit_price, reason)) = closed_reason {
                        let gross_exit = (pos.shares as f64) * exit_price;
                        let exit_fee = gross_exit * side_cost_rate;
                        let entry_basis = (pos.shares as f64) * (pos.entry_price + pos.entry_cost_per_share);
                        let net_proceeds = gross_exit - exit_fee;
                        let pnl = net_proceeds - entry_basis;
                        let ret_pct = (pnl / entry_basis) * 100.0;
                        cash += net_proceeds;
                        total_trades += 1;
                        sum_return_pct += ret_pct;
                        if pnl > 0.0 {
                            winning_trades += 1;
                            total_gains += pnl;
                            consecutive_losses = 0;
                        } else {
                            total_losses += pnl.abs();
                            consecutive_losses += 1;
                        }
                        if record_trades {
                            trades.push(TradeRecord {
                                ticker: pos.ticker_label,
                                entry_date: pos.entry_date,
                                entry_price: pos.entry_price,
                                exit_date: t_date.clone(),
                                exit_price,
                                return_pct: ret_pct,
                                pnl,
                                shares: pos.shares,
                                position_value: entry_basis,
                                exit_reason: reason.to_string(),
                            });
                        }
                    } else {
                        remaining.push(pos);
                    }
                }
            }
        }
        active_positions = remaining;

        // 3. Queue signals (for t+1 open) or enter at close
        if *input.entry_active.get(day_idx).unwrap_or(&false) {
            if let Some(day_cands) = input.candidates_by_day.get(day_idx) {
                if !day_cands.is_empty() {
                    let regime = input.regimes.get(day_idx).map(|s| s.as_str()).unwrap_or("Bull");
                    if cfg.use_next_open {
                        if day_idx + 1 < input.num_days {
                            pending_signals = day_cands.iter().map(|&c| (regime.to_string(), c)).collect();
                        }
                    } else {
                        execute_entries(
                            day_idx,
                            t_date,
                            regime,
                            day_cands,
                            false,
                            &mut cash,
                            peak_equity,
                            consecutive_losses,
                            &mut active_positions,
                            &mut skipped_gap_entries,
                        );
                    }
                }
            }
        }

        let current_equity = cash
            + active_positions
                .iter()
                .map(|p| (p.shares as f64) * p.last_close)
                .sum::<f64>();
        if current_equity > peak_equity {
            peak_equity = current_equity;
        }
        daily_equity.push(DailyEquityPoint {
            date: t_date.clone(),
            equity: current_equity,
        });
    }

    let losing_trades = total_trades.saturating_sub(winning_trades);
    let win_rate = if total_trades > 0 { (winning_trades as f64 / total_trades as f64) * 100.0 } else { 0.0 };
    let avg_return_pct = if total_trades > 0 { sum_return_pct / total_trades as f64 } else { 0.0 };
    let profit_factor = if total_losses > 0.0 {
        total_gains / total_losses
    } else if total_gains > 0.0 {
        99.9
    } else {
        0.0
    };
    let final_equity = cash
        + active_positions
            .iter()
            .map(|p| (p.shares as f64) * p.last_close)
            .sum::<f64>();
    let net_profit = final_equity - cfg.capital;
    let strategy_return_pct = if cfg.capital > 0.0 { (net_profit / cfg.capital) * 100.0 } else { 0.0 };
    let (max_drawdown_pct, sharpe_ratio) = compute_drawdown_and_sharpe(&daily_equity);

    BacktestV2Output {
        total_trades,
        winning_trades,
        losing_trades,
        win_rate,
        avg_return_pct,
        profit_factor,
        net_profit,
        strategy_return_pct,
        max_drawdown_pct,
        sharpe_ratio,
        skipped_gap_entries,
        partial_tp_count,
        trades,
        daily_equity,
    }
}

pub fn sweep_backtest_v2(input: &BacktestV2Input, configs: &[BacktestV2Config]) -> Vec<BacktestV2Output> {
    configs
        .par_iter()
        .map(|cfg| simulate_backtest_v2(input, cfg, false))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn synthetic_input() -> BacktestInput {
        let num_days = 10;
        let date_strs: Vec<String> = (1..=10).map(|d| format!("2026-07-{:02}", d)).collect();
        let ticker_names = vec!["005930".to_string(), "000660".to_string()];
        let mut prices_flat = vec![None; 2 * num_days];
        // 005930: hits target (+25%) on day 2
        // 000660: gaps below stop_loss on day 2
        for d in 0..num_days {
            prices_flat[0 * num_days + d] = Some(if d == 2 {
                PriceBar { open: 100.0, high: 126.0, low: 99.0, close: 125.0 }
            } else {
                PriceBar { open: 100.0, high: 102.0, low: 98.0, close: 100.0 }
            });
            prices_flat[1 * num_days + d] = Some(if d == 2 {
                PriceBar { open: 85.0, high: 90.0, low: 84.0, close: 88.0 }
            } else {
                PriceBar { open: 100.0, high: 101.0, low: 99.0, close: 100.0 }
            });
        }
        let mut candidates_by_day = vec![Vec::new(); num_days];
        candidates_by_day[0] = vec![
            CandidateEntry { ticker_idx: 0, close_price: 100.0 },
            CandidateEntry { ticker_idx: 1, close_price: 100.0 },
        ];
        BacktestInput {
            num_days,
            num_tickers: 2,
            date_strs,
            ticker_names,
            entry_active: vec![true; num_days],
            regimes: vec!["Bull".to_string(); num_days],
            prices_flat,
            beta_etf_prices: vec![None; num_days],
            candidates_by_day,
        }
    }

    #[test]
    fn test_simulate_gap_stop_target_and_sweep() {
        let input = synthetic_input();
        let params = BacktestParams {
            holding_days: 5,
            capital: 10_000_000.0,
            stop_loss_scale: 1.0,
            target_scale: 1.0,
        };
        let out = simulate_backtest(&input, &params, true);
        assert_eq!(out.total_trades, 2);
        assert_eq!(out.trades[0].exit_reason, "Target Limit");
        assert_eq!(out.trades[0].exit_price, 121.0);
        // Gap below 93.0 executes at open 85.0
        assert_eq!(out.trades[1].exit_reason, "Stop Loss");
        assert_eq!(out.trades[1].exit_price, 85.0);
        assert!(out.daily_equity.iter().all(|p| p.equity >= 0.0));

        // Risk Off blocks entries
        let mut risk_off_input = input.clone();
        risk_off_input.regimes = vec!["Risk Off".to_string(); 10];
        let ro_out = simulate_backtest(&risk_off_input, &params, true);
        assert_eq!(ro_out.total_trades, 0);

        // Parallel sweep returns sorted grid
        let grid = vec![
            params,
            BacktestParams { holding_days: 3, capital: 10_000_000.0, stop_loss_scale: 0.8, target_scale: 1.2 },
            BacktestParams { holding_days: 7, capital: 10_000_000.0, stop_loss_scale: 1.2, target_scale: 0.8 },
        ];
        let swept = sweep_backtest_params(&input, &grid);
        assert_eq!(swept.len(), 3);
        assert!(swept[0].strategy_return_pct >= swept[1].strategy_return_pct);
    }

    #[test]
    fn test_v2_next_open_gap_skip_partial_tp_and_ma10_trailing() {
        let num_days = 8;
        let date_strs: Vec<String> = (1..=8).map(|d| format!("2026-07-{:02}", d)).collect();
        let ticker_names = vec!["LEAD".to_string(), "GAPUP".to_string()];
        let ticker_sectors = vec![0usize, 0usize];
        let mut prices_flat = vec![None; 2 * num_days];
        let mut ma10_flat = vec![None; 2 * num_days];

        // LEAD: enters day 1 open=100, hits +10% day 2 high=112 -> partial TP + BE stop=100.5,
        // day 3 closes below MA10=108 -> MA10 Trailing Exit
        let lead_bars = [
            (100.0, 101.0, 99.0, 100.0),
            (100.0, 103.0, 99.0, 102.0),
            (103.0, 112.0, 102.0, 111.0),
            (109.0, 110.0, 105.0, 106.0),
            (106.0, 107.0, 104.0, 105.0),
            (105.0, 106.0, 103.0, 104.0),
            (104.0, 105.0, 102.0, 103.0),
            (103.0, 104.0, 101.0, 102.0),
        ];
        // GAPUP: day 1 open=108 > +5% above ref_close=100 -> skipped!
        for d in 0..num_days {
            let (o, h, l, c) = lead_bars[d];
            prices_flat[0 * num_days + d] = Some(PriceBar { open: o, high: h, low: l, close: c });
            ma10_flat[0 * num_days + d] = if d >= 3 { Some(108.0) } else { None };
            prices_flat[1 * num_days + d] = Some(PriceBar {
                open: if d == 1 { 108.0 } else { 100.0 },
                high: if d == 1 { 110.0 } else { 101.0 },
                low: if d == 1 { 107.0 } else { 99.0 },
                close: if d == 1 { 109.0 } else { 100.0 },
            });
        }

        let mut candidates_by_day = vec![Vec::new(); num_days];
        candidates_by_day[0] = vec![
            CandidateV2 { ticker_idx: 0, ref_close: 100.0, score: 85.0, stop_pct: 6.0, is_scout_eligible: true },
            CandidateV2 { ticker_idx: 1, ref_close: 100.0, score: 84.0, stop_pct: 6.0, is_scout_eligible: true },
        ];

        let input = BacktestV2Input {
            num_days,
            num_tickers: 2,
            date_strs,
            ticker_names,
            ticker_sectors,
            entry_active: vec![true; num_days],
            regimes: vec!["Bull".to_string(); num_days],
            prices_flat,
            ma10_flat,
            candidates_by_day,
        };
        let cfg = BacktestV2Config {
            capital: 10_000_000.0,
            holding_days: 20,
            round_trip_cost_bps: 30.0,
            max_gap_up_pct: 5.0,
            partial_tp_pct: 10.0,
            fixed_tp_pct: 999.0,
            breakeven_buffer_pct: 0.5,
            use_ma10_trailing: true,
            use_next_open: true,
            use_drawdown_brake: true,
            use_regime_caps: true,
            max_sector_positions: 3,
            max_sector_open_risk_pct: 3.5,
            min_score_bull: 70.0,
            min_score_constructive: 72.0,
            min_score_neutral: 76.0,
            min_score_weakening: 80.0,
        };
        let out = simulate_backtest_v2(&input, &cfg, true);
        assert_eq!(out.skipped_gap_entries, 1);
        assert_eq!(out.partial_tp_count, 1);
        assert_eq!(out.total_trades, 2);
        assert_eq!(out.trades[0].exit_reason, "Partial TP (+10%)");
        assert_eq!(out.trades[1].exit_reason, "MA10 Trailing Exit");
        assert!(out.net_profit > 0.0);
    }
}
