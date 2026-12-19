use std::collections::HashMap;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

use crate::backtest::{
    simulate_backtest as rs_simulate_backtest,
    simulate_backtest_v2 as rs_simulate_backtest_v2,
    sweep_backtest_params as rs_sweep_backtest_params,
    sweep_backtest_v2 as rs_sweep_backtest_v2,
    BacktestInput, BacktestParams, BacktestV2Config, BacktestV2Input, CandidateEntry, CandidateV2,
    PriceBar,
};
use crate::indicators::{
    compute_bollinger as rs_compute_bollinger, compute_ema as rs_compute_ema,
    compute_flow_summary as rs_compute_flow_summary, compute_macd as rs_compute_macd,
    compute_multi_sma as rs_compute_multi_sma, compute_obv as rs_compute_obv,
    compute_rolling_vwap as rs_compute_rolling_vwap, compute_rsi as rs_compute_rsi,
    compute_sma as rs_compute_sma, compute_wma as rs_compute_wma, FlowWindowSummary,
};
use crate::risk::{
    calculate_kelly_sizing as rs_calculate_kelly_sizing,
    calculate_position_sizing as rs_calculate_position_sizing,
    compute_drawdown_brake as rs_compute_drawdown_brake,
    evaluate_sector_risk_cap as rs_evaluate_sector_risk_cap,
    evaluate_volatility_harvest as rs_evaluate_volatility_harvest,
    validate_thesis_transition as rs_validate_thesis_transition,
};

#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[pyfunction]
fn compute_sma(values: Vec<f64>, period: usize) -> Vec<Option<f64>> {
    rs_compute_sma(&values, period)
}

#[pyfunction]
fn compute_ema(values: Vec<f64>, period: usize) -> Vec<Option<f64>> {
    rs_compute_ema(&values, period)
}

#[pyfunction]
fn compute_wma(values: Vec<f64>, period: usize) -> Vec<Option<f64>> {
    rs_compute_wma(&values, period)
}

#[pyfunction]
fn compute_rolling_vwap(
    highs: Vec<f64>,
    lows: Vec<f64>,
    closes: Vec<f64>,
    volumes: Vec<f64>,
    period: usize,
) -> Vec<Option<f64>> {
    rs_compute_rolling_vwap(&highs, &lows, &closes, &volumes, period)
}

#[pyfunction]
fn compute_rsi(closes: Vec<f64>, period: usize) -> Vec<Option<f64>> {
    rs_compute_rsi(&closes, period)
}

#[pyfunction]
fn compute_macd<'py>(
    py: Python<'py>,
    closes: Vec<f64>,
    fast: usize,
    slow: usize,
    signal_period: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_compute_macd(&closes, fast, slow, signal_period);
    let dict = PyDict::new_bound(py);
    dict.set_item("macd", res.macd)?;
    dict.set_item("signal", res.signal)?;
    dict.set_item("histogram", res.histogram)?;
    Ok(dict)
}

#[pyfunction]
fn compute_bollinger<'py>(
    py: Python<'py>,
    closes: Vec<f64>,
    period: usize,
    mult: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_compute_bollinger(&closes, period, mult);
    let dict = PyDict::new_bound(py);
    dict.set_item("upper", res.upper)?;
    dict.set_item("middle", res.middle)?;
    dict.set_item("lower", res.lower)?;
    Ok(dict)
}

#[pyfunction]
fn compute_obv(closes: Vec<f64>, volumes: Vec<f64>) -> Vec<f64> {
    rs_compute_obv(&closes, &volumes)
}

#[pyfunction]
fn compute_multi_sma(closes: Vec<f64>, windows: Vec<usize>) -> HashMap<usize, Vec<Option<f64>>> {
    rs_compute_multi_sma(&closes, &windows)
}

fn flow_window_to_dict<'py>(py: Python<'py>, w: &FlowWindowSummary) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new_bound(py);
    d.set_item("days", w.days)?;
    d.set_item("foreign_buy", w.foreign_buy)?;
    d.set_item("institution_buy", w.institution_buy)?;
    d.set_item("individual_buy", w.individual_buy)?;
    d.set_item("foreign_value", w.foreign_value)?;
    d.set_item("institution_value", w.institution_value)?;
    d.set_item("individual_value", w.individual_value)?;
    d.set_item("dual_buy_days", w.dual_buy_days)?;
    d.set_item("foreign_buy_days", w.foreign_buy_days)?;
    d.set_item("inst_buy_days", w.inst_buy_days)?;
    Ok(d)
}

#[pyfunction]
fn compute_flow_summary<'py>(
    py: Python<'py>,
    foreign_buy: Vec<i64>,
    inst_buy: Vec<i64>,
    indiv_buy: Vec<i64>,
    closes: Vec<f64>,
    hold_ratios: Vec<Option<f64>>,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_compute_flow_summary(&foreign_buy, &inst_buy, &indiv_buy, &closes, &hold_ratios);
    let d = PyDict::new_bound(py);
    d.set_item("recent_5d", flow_window_to_dict(py, &res.recent_5d)?)?;
    d.set_item("recent_20d", flow_window_to_dict(py, &res.recent_20d)?)?;
    d.set_item("recent_60d", flow_window_to_dict(py, &res.recent_60d)?)?;
    d.set_item("foreign_streak", res.foreign_streak)?;
    d.set_item("inst_streak", res.inst_streak)?;
    d.set_item("latest_foreign_hold_ratio", res.latest_foreign_hold_ratio)?;
    d.set_item("foreign_hold_ratio_change_20d", res.foreign_hold_ratio_change_20d)?;
    Ok(d)
}

#[pyfunction]
fn calculate_position_sizing<'py>(
    py: Python<'py>,
    total_capital: f64,
    entry_price: f64,
    atr: f64,
    risk_pct: f64,
    atr_multiplier: f64,
    max_allocation_pct: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_calculate_position_sizing(
        total_capital,
        entry_price,
        atr,
        risk_pct,
        atr_multiplier,
        max_allocation_pct,
    )
    .map_err(PyValueError::new_err)?;
    let d = PyDict::new_bound(py);
    d.set_item("entry_price", res.entry_price)?;
    d.set_item("atr", res.atr)?;
    d.set_item("shares", res.shares)?;
    d.set_item("position_value", res.position_value)?;
    d.set_item("allocation_pct", res.allocation_pct)?;
    d.set_item("allowed_risk", res.allowed_risk)?;
    d.set_item("stop_loss", res.stop_loss)?;
    d.set_item("target", res.target)?;
    d.set_item("risk_reward_ratio", res.risk_reward_ratio)?;
    d.set_item("is_capped", res.is_capped)?;
    Ok(d)
}

#[pyfunction]
fn calculate_kelly_sizing<'py>(
    py: Python<'py>,
    win_rate: f64,
    win_loss_ratio: f64,
    volatility: f64,
    max_risk_budget: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_calculate_kelly_sizing(win_rate, win_loss_ratio, volatility, max_risk_budget);
    let d = PyDict::new_bound(py);
    d.set_item("win_rate_pct", res.win_rate_pct)?;
    d.set_item("win_loss_ratio", res.win_loss_ratio)?;
    d.set_item("volatility_pct", res.volatility_pct)?;
    d.set_item("full_kelly_pct", res.full_kelly_pct)?;
    d.set_item("half_kelly_pct", res.half_kelly_pct)?;
    d.set_item("quarter_kelly_pct", res.quarter_kelly_pct)?;
    d.set_item("recommended_allocation_mode", res.recommended_allocation_mode)?;
    d.set_item("recommended_allocation_pct", res.recommended_allocation_pct)?;
    Ok(d)
}

#[pyfunction]
fn evaluate_volatility_harvest<'py>(
    py: Python<'py>,
    correlation: f64,
    asset_volatility: f64,
    rebalance_cost_pct: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_evaluate_volatility_harvest(correlation, asset_volatility, rebalance_cost_pct);
    let d = PyDict::new_bound(py);
    d.set_item("volatility_harvest_score", res.volatility_harvest_score)?;
    d.set_item("correlation", res.correlation)?;
    d.set_item("asset_volatility_pct", res.asset_volatility_pct)?;
    d.set_item("should_trigger_rebalance", res.should_trigger_rebalance)?;
    d.set_item("rebalance_recommendation", res.rebalance_recommendation)?;
    Ok(d)
}

#[pyfunction]
fn validate_thesis_transition(current: &str, next: &str) -> PyResult<f64> {
    rs_validate_thesis_transition(current, next).map_err(PyValueError::new_err)
}

#[pyfunction]
fn compute_drawdown_brake<'py>(
    py: Python<'py>,
    current_drawdown_pct: f64,
    consecutive_losses: u32,
    base_risk_pct: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_compute_drawdown_brake(current_drawdown_pct, consecutive_losses, base_risk_pct);
    let d = PyDict::new_bound(py);
    d.set_item("mode", res.mode)?;
    d.set_item("effective_risk_pct", res.effective_risk_pct)?;
    d.set_item("allow_risk_off_scout", res.allow_risk_off_scout)?;
    d.set_item("current_drawdown_pct", res.current_drawdown_pct)?;
    d.set_item("consecutive_losses", res.consecutive_losses)?;
    Ok(d)
}

#[pyfunction]
fn evaluate_sector_risk_cap<'py>(
    py: Python<'py>,
    sector_open_risk_pct: f64,
    sector_position_count: usize,
    proposed_risk_pct: f64,
    max_sector_positions: usize,
    max_sector_open_risk_pct: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let res = rs_evaluate_sector_risk_cap(
        sector_open_risk_pct,
        sector_position_count,
        proposed_risk_pct,
        max_sector_positions,
        max_sector_open_risk_pct,
    );
    let d = PyDict::new_bound(py);
    d.set_item("allowed", res.allowed)?;
    d.set_item("allowed_risk_pct", res.allowed_risk_pct)?;
    d.set_item("remaining_risk_pct", res.remaining_risk_pct)?;
    d.set_item("reason", res.reason)?;
    Ok(d)
}

fn build_backtest_input(
    date_strs: Vec<String>,
    ticker_names: Vec<String>,
    entry_active: Vec<bool>,
    regimes: Vec<String>,
    prices_flat_raw: Vec<Option<(f64, f64, f64, f64)>>,
    beta_etf_raw: Vec<Option<(f64, f64, f64, f64)>>,
    candidates_raw: Vec<Vec<(usize, f64)>>,
) -> PyResult<BacktestInput> {
    let num_days = date_strs.len();
    let num_tickers = ticker_names.len();
    let expected_len = num_days * num_tickers;
    if prices_flat_raw.len() != expected_len {
        return Err(PyValueError::new_err(format!(
            "prices_flat length {} does not match num_tickers * num_days ({})",
            prices_flat_raw.len(),
            expected_len
        )));
    }
    let prices_flat = prices_flat_raw
        .into_iter()
        .map(|opt| opt.map(|(open, high, low, close)| PriceBar { open, high, low, close }))
        .collect();
    let beta_etf_prices = beta_etf_raw
        .into_iter()
        .map(|opt| opt.map(|(open, high, low, close)| PriceBar { open, high, low, close }))
        .collect();
    let candidates_by_day = candidates_raw
        .into_iter()
        .map(|day| {
            day.into_iter()
                .map(|(ticker_idx, close_price)| CandidateEntry {
                    ticker_idx,
                    close_price,
                })
                .collect()
        })
        .collect();

    Ok(BacktestInput {
        num_days,
        num_tickers,
        date_strs,
        ticker_names,
        entry_active,
        regimes,
        prices_flat,
        beta_etf_prices,
        candidates_by_day,
    })
}

#[pyfunction]
#[pyo3(signature = (
    date_strs,
    ticker_names,
    entry_active,
    regimes,
    prices_flat_raw,
    beta_etf_raw,
    candidates_raw,
    holding_days=10,
    capital=100000000.0,
    stop_loss_scale=1.0,
    target_scale=1.0
))]
fn simulate_backtest<'py>(
    py: Python<'py>,
    date_strs: Vec<String>,
    ticker_names: Vec<String>,
    entry_active: Vec<bool>,
    regimes: Vec<String>,
    prices_flat_raw: Vec<Option<(f64, f64, f64, f64)>>,
    beta_etf_raw: Vec<Option<(f64, f64, f64, f64)>>,
    candidates_raw: Vec<Vec<(usize, f64)>>,
    holding_days: i32,
    capital: f64,
    stop_loss_scale: f64,
    target_scale: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let input = build_backtest_input(
        date_strs,
        ticker_names,
        entry_active,
        regimes,
        prices_flat_raw,
        beta_etf_raw,
        candidates_raw,
    )?;
    let params = BacktestParams {
        holding_days,
        capital,
        stop_loss_scale,
        target_scale,
    };

    let out = py.allow_threads(|| rs_simulate_backtest(&input, &params, true));

    let trades_list = PyList::empty_bound(py);
    for t in out.trades {
        let td = PyDict::new_bound(py);
        td.set_item("ticker", t.ticker)?;
        td.set_item("entry_date", t.entry_date)?;
        td.set_item("entry_price", t.entry_price)?;
        td.set_item("exit_date", t.exit_date)?;
        td.set_item("exit_price", t.exit_price)?;
        td.set_item("return_pct", t.return_pct)?;
        td.set_item("pnl", t.pnl)?;
        td.set_item("shares", t.shares)?;
        td.set_item("position_value", t.position_value)?;
        td.set_item("exit_reason", t.exit_reason)?;
        trades_list.append(td)?;
    }

    let equity_list = PyList::empty_bound(py);
    for pt in out.daily_equity {
        let ed = PyDict::new_bound(py);
        ed.set_item("date", pt.date)?;
        ed.set_item("equity", pt.equity)?;
        equity_list.append(ed)?;
    }

    let root = PyDict::new_bound(py);
    root.set_item("total_trades", out.total_trades)?;
    root.set_item("winning_trades", out.winning_trades)?;
    root.set_item("losing_trades", out.losing_trades)?;
    root.set_item("win_rate", out.win_rate)?;
    root.set_item("avg_return_pct", out.avg_return_pct)?;
    root.set_item("profit_factor", out.profit_factor)?;
    root.set_item("net_profit", out.net_profit)?;
    root.set_item("strategy_return_pct", out.strategy_return_pct)?;
    root.set_item("max_drawdown_pct", out.max_drawdown_pct)?;
    root.set_item("sharpe_ratio", out.sharpe_ratio)?;
    root.set_item("trades", trades_list)?;
    root.set_item("daily_equity", equity_list)?;
    Ok(root)
}

#[pyfunction]
fn sweep_backtest_params<'py>(
    py: Python<'py>,
    date_strs: Vec<String>,
    ticker_names: Vec<String>,
    entry_active: Vec<bool>,
    regimes: Vec<String>,
    prices_flat_raw: Vec<Option<(f64, f64, f64, f64)>>,
    beta_etf_raw: Vec<Option<(f64, f64, f64, f64)>>,
    candidates_raw: Vec<Vec<(usize, f64)>>,
    param_tuples: Vec<(i32, f64, f64, f64)>,
) -> PyResult<Bound<'py, PyList>> {
    let input = build_backtest_input(
        date_strs,
        ticker_names,
        entry_active,
        regimes,
        prices_flat_raw,
        beta_etf_raw,
        candidates_raw,
    )?;
    let grid: Vec<BacktestParams> = param_tuples
        .into_iter()
        .map(|(holding_days, capital, stop_loss_scale, target_scale)| BacktestParams {
            holding_days,
            capital,
            stop_loss_scale,
            target_scale,
        })
        .collect();

    let rows = py.allow_threads(|| rs_sweep_backtest_params(&input, &grid));

    let list = PyList::empty_bound(py);
    for r in rows {
        let d = PyDict::new_bound(py);
        d.set_item("holding_days", r.holding_days)?;
        d.set_item("stop_loss_scale", r.stop_loss_scale)?;
        d.set_item("target_scale", r.target_scale)?;
        d.set_item("total_trades", r.total_trades)?;
        d.set_item("win_rate", r.win_rate)?;
        d.set_item("avg_return_pct", r.avg_return_pct)?;
        d.set_item("profit_factor", r.profit_factor)?;
        d.set_item("net_profit", r.net_profit)?;
        d.set_item("strategy_return_pct", r.strategy_return_pct)?;
        d.set_item("max_drawdown_pct", r.max_drawdown_pct)?;
        d.set_item("sharpe_ratio", r.sharpe_ratio)?;
        list.append(d)?;
    }
    Ok(list)
}

#[pyfunction]
#[pyo3(signature = (
    date_strs,
    ticker_names,
    ticker_sectors,
    entry_active,
    regimes,
    prices_flat_raw,
    ma10_flat,
    candidates_v2_raw,
    capital=100000000.0,
    holding_days=20,
    round_trip_cost_bps=30.0,
    max_gap_up_pct=5.0,
    partial_tp_pct=10.0,
    fixed_tp_pct=999.0,
    breakeven_buffer_pct=0.5,
    use_ma10_trailing=true,
    use_next_open=true,
    use_drawdown_brake=true,
    use_regime_caps=true,
    max_sector_positions=3,
    max_sector_open_risk_pct=3.5,
    min_score_bull=70.0,
    min_score_constructive=72.0,
    min_score_neutral=76.0,
    min_score_weakening=80.0
))]
#[allow(clippy::too_many_arguments)]
fn simulate_backtest_v2<'py>(
    py: Python<'py>,
    date_strs: Vec<String>,
    ticker_names: Vec<String>,
    ticker_sectors: Vec<usize>,
    entry_active: Vec<bool>,
    regimes: Vec<String>,
    prices_flat_raw: Vec<Option<(f64, f64, f64, f64)>>,
    ma10_flat: Vec<Option<f64>>,
    candidates_v2_raw: Vec<Vec<(usize, f64, f64, f64, bool)>>,
    capital: f64,
    holding_days: i32,
    round_trip_cost_bps: f64,
    max_gap_up_pct: f64,
    partial_tp_pct: f64,
    fixed_tp_pct: f64,
    breakeven_buffer_pct: f64,
    use_ma10_trailing: bool,
    use_next_open: bool,
    use_drawdown_brake: bool,
    use_regime_caps: bool,
    max_sector_positions: usize,
    max_sector_open_risk_pct: f64,
    min_score_bull: f64,
    min_score_constructive: f64,
    min_score_neutral: f64,
    min_score_weakening: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let num_days = date_strs.len();
    let num_tickers = ticker_names.len();
    let expected_len = num_days * num_tickers;
    if prices_flat_raw.len() != expected_len || ma10_flat.len() != expected_len {
        return Err(PyValueError::new_err(format!(
            "prices_flat/ma10_flat length must equal num_tickers * num_days ({})",
            expected_len
        )));
    }
    let prices_flat = prices_flat_raw
        .into_iter()
        .map(|opt| opt.map(|(open, high, low, close)| PriceBar { open, high, low, close }))
        .collect();
    let candidates_by_day = candidates_v2_raw
        .into_iter()
        .map(|day| {
            day.into_iter()
                .map(|(ticker_idx, ref_close, score, stop_pct, is_scout_eligible)| CandidateV2 {
                    ticker_idx,
                    ref_close,
                    score,
                    stop_pct,
                    is_scout_eligible,
                })
                .collect()
        })
        .collect();

    let input = BacktestV2Input {
        num_days,
        num_tickers,
        date_strs,
        ticker_names,
        ticker_sectors,
        entry_active,
        regimes,
        prices_flat,
        ma10_flat,
        candidates_by_day,
    };
    let cfg = BacktestV2Config {
        capital,
        holding_days,
        round_trip_cost_bps,
        max_gap_up_pct,
        partial_tp_pct,
        fixed_tp_pct,
        breakeven_buffer_pct,
        use_ma10_trailing,
        use_next_open,
        use_drawdown_brake,
        use_regime_caps,
        max_sector_positions,
        max_sector_open_risk_pct,
        min_score_bull,
        min_score_constructive,
        min_score_neutral,
        min_score_weakening,
    };

    let out = py.allow_threads(|| rs_simulate_backtest_v2(&input, &cfg, true));

    let trades_list = PyList::empty_bound(py);
    for t in out.trades {
        let td = PyDict::new_bound(py);
        td.set_item("ticker", t.ticker)?;
        td.set_item("entry_date", t.entry_date)?;
        td.set_item("entry_price", t.entry_price)?;
        td.set_item("exit_date", t.exit_date)?;
        td.set_item("exit_price", t.exit_price)?;
        td.set_item("return_pct", t.return_pct)?;
        td.set_item("pnl", t.pnl)?;
        td.set_item("shares", t.shares)?;
        td.set_item("position_value", t.position_value)?;
        td.set_item("exit_reason", t.exit_reason)?;
        trades_list.append(td)?;
    }
    let equity_list = PyList::empty_bound(py);
    for pt in out.daily_equity {
        let ed = PyDict::new_bound(py);
        ed.set_item("date", pt.date)?;
        ed.set_item("equity", pt.equity)?;
        equity_list.append(ed)?;
    }

    let root = PyDict::new_bound(py);
    root.set_item("total_trades", out.total_trades)?;
    root.set_item("winning_trades", out.winning_trades)?;
    root.set_item("losing_trades", out.losing_trades)?;
    root.set_item("win_rate", out.win_rate)?;
    root.set_item("avg_return_pct", out.avg_return_pct)?;
    root.set_item("profit_factor", out.profit_factor)?;
    root.set_item("net_profit", out.net_profit)?;
    root.set_item("strategy_return_pct", out.strategy_return_pct)?;
    root.set_item("max_drawdown_pct", out.max_drawdown_pct)?;
    root.set_item("sharpe_ratio", out.sharpe_ratio)?;
    root.set_item("skipped_gap_entries", out.skipped_gap_entries)?;
    root.set_item("partial_tp_count", out.partial_tp_count)?;
    root.set_item("trades", trades_list)?;
    root.set_item("daily_equity", equity_list)?;
    Ok(root)
}

#[pyfunction]
fn sweep_backtest_v2<'py>(
    py: Python<'py>,
    date_strs: Vec<String>,
    ticker_names: Vec<String>,
    ticker_sectors: Vec<usize>,
    entry_active: Vec<bool>,
    regimes: Vec<String>,
    prices_flat_raw: Vec<Option<(f64, f64, f64, f64)>>,
    ma10_flat: Vec<Option<f64>>,
    candidates_v2_raw: Vec<Vec<(usize, f64, f64, f64, bool)>>,
    capital: f64,
    config_tuples: Vec<(i32, f64, f64, bool, bool)>,
) -> PyResult<Bound<'py, PyList>> {
    let num_days = date_strs.len();
    let num_tickers = ticker_names.len();
    let expected_len = num_days * num_tickers;
    if prices_flat_raw.len() != expected_len || ma10_flat.len() != expected_len {
        return Err(PyValueError::new_err(format!(
            "prices_flat/ma10_flat length must equal num_tickers * num_days ({})",
            expected_len
        )));
    }
    let prices_flat = prices_flat_raw
        .into_iter()
        .map(|opt| opt.map(|(open, high, low, close)| PriceBar { open, high, low, close }))
        .collect();
    let candidates_by_day = candidates_v2_raw
        .into_iter()
        .map(|day| {
            day.into_iter()
                .map(|(ticker_idx, ref_close, score, stop_pct, is_scout_eligible)| CandidateV2 {
                    ticker_idx,
                    ref_close,
                    score,
                    stop_pct,
                    is_scout_eligible,
                })
                .collect()
        })
        .collect();

    let input = BacktestV2Input {
        num_days,
        num_tickers,
        date_strs,
        ticker_names,
        ticker_sectors,
        entry_active,
        regimes,
        prices_flat,
        ma10_flat,
        candidates_by_day,
    };
    let configs: Vec<BacktestV2Config> = config_tuples
        .iter()
        .map(|&(holding_days, partial_tp_pct, max_gap_up_pct, use_ma10_trailing, use_drawdown_brake)| BacktestV2Config {
            capital,
            holding_days,
            round_trip_cost_bps: 30.0,
            max_gap_up_pct,
            partial_tp_pct,
            fixed_tp_pct: 999.0,
            breakeven_buffer_pct: 0.5,
            use_ma10_trailing,
            use_next_open: true,
            use_drawdown_brake,
            use_regime_caps: true,
            max_sector_positions: 3,
            max_sector_open_risk_pct: 3.5,
            min_score_bull: 70.0,
            min_score_constructive: 72.0,
            min_score_neutral: 76.0,
            min_score_weakening: 80.0,
        })
        .collect();

    let outputs = py.allow_threads(|| rs_sweep_backtest_v2(&input, &configs));
    let list = PyList::empty_bound(py);
    for (cfg_t, out) in config_tuples.iter().zip(outputs.into_iter()) {
        let d = PyDict::new_bound(py);
        d.set_item("holding_days", cfg_t.0)?;
        d.set_item("partial_tp_pct", cfg_t.1)?;
        d.set_item("max_gap_up_pct", cfg_t.2)?;
        d.set_item("use_ma10_trailing", cfg_t.3)?;
        d.set_item("use_drawdown_brake", cfg_t.4)?;
        d.set_item("total_trades", out.total_trades)?;
        d.set_item("win_rate", (out.win_rate * 100.0).round() / 100.0)?;
        d.set_item("profit_factor", (out.profit_factor * 100.0).round() / 100.0)?;
        d.set_item("strategy_return_pct", (out.strategy_return_pct * 100.0).round() / 100.0)?;
        d.set_item("max_drawdown_pct", out.max_drawdown_pct)?;
        d.set_item("sharpe_ratio", out.sharpe_ratio)?;
        d.set_item("skipped_gap_entries", out.skipped_gap_entries)?;
        list.append(d)?;
    }
    Ok(list)
}

#[pymodule]
fn aios_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(version, m)?)?;
    m.add_function(wrap_pyfunction!(compute_sma, m)?)?;
    m.add_function(wrap_pyfunction!(compute_ema, m)?)?;
    m.add_function(wrap_pyfunction!(compute_wma, m)?)?;
    m.add_function(wrap_pyfunction!(compute_rolling_vwap, m)?)?;
    m.add_function(wrap_pyfunction!(compute_rsi, m)?)?;
    m.add_function(wrap_pyfunction!(compute_macd, m)?)?;
    m.add_function(wrap_pyfunction!(compute_bollinger, m)?)?;
    m.add_function(wrap_pyfunction!(compute_obv, m)?)?;
    m.add_function(wrap_pyfunction!(compute_multi_sma, m)?)?;
    m.add_function(wrap_pyfunction!(compute_flow_summary, m)?)?;
    m.add_function(wrap_pyfunction!(calculate_position_sizing, m)?)?;
    m.add_function(wrap_pyfunction!(calculate_kelly_sizing, m)?)?;
    m.add_function(wrap_pyfunction!(evaluate_volatility_harvest, m)?)?;
    m.add_function(wrap_pyfunction!(validate_thesis_transition, m)?)?;
    m.add_function(wrap_pyfunction!(compute_drawdown_brake, m)?)?;
    m.add_function(wrap_pyfunction!(evaluate_sector_risk_cap, m)?)?;
    m.add_function(wrap_pyfunction!(simulate_backtest, m)?)?;
    m.add_function(wrap_pyfunction!(sweep_backtest_params, m)?)?;
    m.add_function(wrap_pyfunction!(simulate_backtest_v2, m)?)?;
    m.add_function(wrap_pyfunction!(sweep_backtest_v2, m)?)?;
    Ok(())
}
