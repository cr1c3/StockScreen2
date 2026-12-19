use std::collections::HashMap;

#[derive(Debug, Clone, PartialEq)]
pub struct MacdResult {
    pub macd: Vec<Option<f64>>,
    pub signal: Vec<Option<f64>>,
    pub histogram: Vec<Option<f64>>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct BollingerResult {
    pub upper: Vec<Option<f64>>,
    pub middle: Vec<Option<f64>>,
    pub lower: Vec<Option<f64>>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct FlowWindowSummary {
    pub days: usize,
    pub foreign_buy: i64,
    pub institution_buy: i64,
    pub individual_buy: i64,
    pub foreign_value: f64,
    pub institution_value: f64,
    pub individual_value: f64,
    pub dual_buy_days: usize,
    pub foreign_buy_days: usize,
    pub inst_buy_days: usize,
}

#[derive(Debug, Clone, PartialEq)]
pub struct FlowSummaryResult {
    pub recent_5d: FlowWindowSummary,
    pub recent_20d: FlowWindowSummary,
    pub recent_60d: FlowWindowSummary,
    pub foreign_streak: i64,
    pub inst_streak: i64,
    pub latest_foreign_hold_ratio: Option<f64>,
    pub foreign_hold_ratio_change_20d: Option<f64>,
}

#[inline]
pub fn round2(v: f64) -> f64 {
    let r = (v * 100.0).round() / 100.0;
    if r == 0.0 { 0.0 } else { r }
}

pub fn compute_sma(values: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = values.len();
    let mut out = vec![None; n];
    if period == 0 || n < period {
        return out;
    }
    let mut sum = 0.0_f64;
    for i in 0..n {
        sum += values[i];
        if i >= period {
            sum -= values[i - period];
        }
        if i >= period - 1 {
            out[i] = Some(round2(sum / period as f64));
        }
    }
    out
}

pub fn compute_ema(values: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = values.len();
    let mut out = vec![None; n];
    if period == 0 || n < period {
        return out;
    }
    let seed: f64 = values[..period].iter().sum();
    let mut ema = seed / period as f64;
    out[period - 1] = Some(round2(ema));
    let k = 2.0 / (period as f64 + 1.0);
    for i in period..n {
        ema = values[i] * k + ema * (1.0 - k);
        out[i] = Some(round2(ema));
    }
    out
}

pub fn compute_wma(values: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = values.len();
    let mut out = vec![None; n];
    if period == 0 || n < period {
        return out;
    }
    let denom = (period * (period + 1) / 2) as f64;
    for i in (period - 1)..n {
        let mut weighted = 0.0_f64;
        for j in 0..period {
            weighted += values[i + 1 - period + j] * (j + 1) as f64;
        }
        out[i] = Some(round2(weighted / denom));
    }
    out
}

pub fn compute_rolling_vwap(
    highs: &[f64],
    lows: &[f64],
    closes: &[f64],
    volumes: &[f64],
    period: usize,
) -> Vec<Option<f64>> {
    let n = highs.len().min(lows.len()).min(closes.len()).min(volumes.len());
    let mut out = vec![None; n];
    if period == 0 || n < period {
        return out;
    }
    let mut pvs = vec![0.0_f64; n];
    let mut vols = vec![0.0_f64; n];
    let mut pv_sum = 0.0_f64;
    let mut v_sum = 0.0_f64;

    for i in 0..n {
        let typical = (highs[i] + lows[i] + closes[i]) / 3.0;
        let vol = volumes[i];
        pvs[i] = typical * vol;
        vols[i] = vol;
        pv_sum += pvs[i];
        v_sum += vols[i];
        if i >= period {
            pv_sum -= pvs[i - period];
            v_sum -= vols[i - period];
        }
        if i >= period - 1 && v_sum > 0.0 {
            out[i] = Some(round2(pv_sum / v_sum));
        }
    }
    out
}

pub fn compute_rsi(closes: &[f64], period: usize) -> Vec<Option<f64>> {
    let n = closes.len();
    let mut out = vec![None; n];
    if period == 0 || n <= period {
        return out;
    }
    let mut gain_sum = 0.0_f64;
    let mut loss_sum = 0.0_f64;
    for i in 1..=period {
        let diff = closes[i] - closes[i - 1];
        if diff > 0.0 {
            gain_sum += diff;
        } else {
            loss_sum += -diff;
        }
    }
    let p = period as f64;
    let mut avg_gain = gain_sum / p;
    let mut avg_loss = loss_sum / p;
    out[period] = Some(if avg_loss == 0.0 {
        100.0
    } else {
        round2(100.0 - 100.0 / (1.0 + avg_gain / avg_loss))
    });

    for i in (period + 1)..n {
        let diff = closes[i] - closes[i - 1];
        let gain = if diff > 0.0 { diff } else { 0.0 };
        let loss = if diff < 0.0 { -diff } else { 0.0 };
        avg_gain = (avg_gain * (p - 1.0) + gain) / p;
        avg_loss = (avg_loss * (p - 1.0) + loss) / p;
        out[i] = Some(if avg_loss == 0.0 {
            100.0
        } else {
            round2(100.0 - 100.0 / (1.0 + avg_gain / avg_loss))
        });
    }
    out
}

pub fn compute_macd(closes: &[f64], fast: usize, slow: usize, signal_period: usize) -> MacdResult {
    let n = closes.len();
    let ema_fast = compute_ema(closes, fast);
    let ema_slow = compute_ema(closes, slow);
    let mut macd = vec![None; n];
    let mut valid_macd = Vec::new();
    let mut valid_indices = Vec::new();

    for i in 0..n {
        if let (Some(ef), Some(es)) = (ema_fast[i], ema_slow[i]) {
            let val = round2(ef - es);
            macd[i] = Some(val);
            valid_macd.push(val);
            valid_indices.push(i);
        }
    }

    let sig_raw = compute_ema(&valid_macd, signal_period);
    let mut signal = vec![None; n];
    let mut histogram = vec![None; n];
    for (j, &idx) in valid_indices.iter().enumerate() {
        if let Some(sig) = sig_raw[j] {
            signal[idx] = Some(sig);
            if let Some(m) = macd[idx] {
                histogram[idx] = Some(round2(m - sig));
            }
        }
    }

    MacdResult {
        macd,
        signal,
        histogram,
    }
}

pub fn compute_bollinger(closes: &[f64], period: usize, mult: f64) -> BollingerResult {
    let n = closes.len();
    let mut upper = vec![None; n];
    let mut middle = vec![None; n];
    let mut lower = vec![None; n];
    if period == 0 || n < period {
        return BollingerResult { upper, middle, lower };
    }
    for i in (period - 1)..n {
        let slice = &closes[(i + 1 - period)..=i];
        let mean = slice.iter().sum::<f64>() / period as f64;
        let sq: f64 = slice.iter().map(|&x| (x - mean) * (x - mean)).sum();
        let std = (sq / period as f64).sqrt();
        middle[i] = Some(round2(mean));
        upper[i] = Some(round2(mean + mult * std));
        lower[i] = Some(round2(mean - mult * std));
    }
    BollingerResult { upper, middle, lower }
}

pub fn compute_obv(closes: &[f64], volumes: &[f64]) -> Vec<f64> {
    let n = closes.len().min(volumes.len());
    let mut out = vec![0.0_f64; n];
    for i in 1..n {
        if closes[i] > closes[i - 1] {
            out[i] = out[i - 1] + volumes[i];
        } else if closes[i] < closes[i - 1] {
            out[i] = out[i - 1] - volumes[i];
        } else {
            out[i] = out[i - 1];
        }
    }
    out
}

pub fn compute_multi_sma(closes: &[f64], windows: &[usize]) -> HashMap<usize, Vec<Option<f64>>> {
    let mut map = HashMap::with_capacity(windows.len());
    for &w in windows {
        map.insert(w, compute_sma(closes, w));
    }
    map
}

fn compute_streak(values: &[i64]) -> i64 {
    if values.is_empty() {
        return 0;
    }
    let mut idx = values.len() as isize - 1;
    while idx >= 0 && values[idx as usize] == 0 {
        idx -= 1;
    }
    if idx < 0 {
        return 0;
    }
    let sign: i64 = if values[idx as usize] > 0 { 1 } else { -1 };
    let mut streak: i64 = 0;
    while idx >= 0 {
        let v = values[idx as usize];
        if (v > 0 && sign > 0) || (v < 0 && sign < 0) {
            streak += sign;
            idx -= 1;
        } else {
            break;
        }
    }
    streak
}

fn summarize_window(
    foreign_buy: &[i64],
    inst_buy: &[i64],
    indiv_buy: &[i64],
    closes: &[f64],
    n: usize,
) -> FlowWindowSummary {
    let total = foreign_buy.len().min(inst_buy.len()).min(indiv_buy.len()).min(closes.len());
    let start = if n > 0 && total > n { total - n } else { 0 };
    let mut fb_sum: i64 = 0;
    let mut ib_sum: i64 = 0;
    let mut pb_sum: i64 = 0;
    let mut f_val = 0.0_f64;
    let mut i_val = 0.0_f64;
    let mut p_val = 0.0_f64;
    let mut dual_days = 0usize;
    let mut f_days = 0usize;
    let mut i_days = 0usize;

    for idx in start..total {
        let fb = foreign_buy[idx];
        let ib = inst_buy[idx];
        let pb = indiv_buy[idx];
        let c = closes[idx];
        fb_sum += fb;
        ib_sum += ib;
        pb_sum += pb;
        f_val += (fb as f64) * c;
        i_val += (ib as f64) * c;
        p_val += (pb as f64) * c;
        if fb > 0 && ib > 0 {
            dual_days += 1;
        }
        if fb > 0 {
            f_days += 1;
        }
        if ib > 0 {
            i_days += 1;
        }
    }

    FlowWindowSummary {
        days: total - start,
        foreign_buy: fb_sum,
        institution_buy: ib_sum,
        individual_buy: pb_sum,
        foreign_value: f_val.round(),
        institution_value: i_val.round(),
        individual_value: p_val.round(),
        dual_buy_days: dual_days,
        foreign_buy_days: f_days,
        inst_buy_days: i_days,
    }
}

pub fn compute_flow_summary(
    foreign_buy: &[i64],
    inst_buy: &[i64],
    indiv_buy: &[i64],
    closes: &[f64],
    hold_ratios: &[Option<f64>],
) -> FlowSummaryResult {
    let len = foreign_buy
        .len()
        .min(inst_buy.len())
        .min(indiv_buy.len())
        .min(closes.len());
    if len == 0 {
        let empty = FlowWindowSummary {
            days: 0,
            foreign_buy: 0,
            institution_buy: 0,
            individual_buy: 0,
            foreign_value: 0.0,
            institution_value: 0.0,
            individual_value: 0.0,
            dual_buy_days: 0,
            foreign_buy_days: 0,
            inst_buy_days: 0,
        };
        return FlowSummaryResult {
            recent_5d: empty.clone(),
            recent_20d: empty.clone(),
            recent_60d: empty,
            foreign_streak: 0,
            inst_streak: 0,
            latest_foreign_hold_ratio: None,
            foreign_hold_ratio_change_20d: None,
        };
    }

    let r_len = len.min(hold_ratios.len());
    let latest_ratio = hold_ratios[..r_len].iter().rev().find_map(|&v| v);
    let ratio_20d = if len >= 20 && r_len >= 20 {
        let start = r_len - 20;
        let first_in_20 = hold_ratios[start..r_len].iter().find_map(|&v| v);
        match (latest_ratio, first_in_20) {
            (Some(latest), Some(first)) => Some(round2(latest - first)),
            _ => None,
        }
    } else {
        None
    };

    FlowSummaryResult {
        recent_5d: summarize_window(foreign_buy, inst_buy, indiv_buy, closes, 5),
        recent_20d: summarize_window(foreign_buy, inst_buy, indiv_buy, closes, 20),
        recent_60d: summarize_window(foreign_buy, inst_buy, indiv_buy, closes, 60),
        foreign_streak: compute_streak(&foreign_buy[..len]),
        inst_streak: compute_streak(&inst_buy[..len]),
        latest_foreign_hold_ratio: latest_ratio,
        foreign_hold_ratio_change_20d: ratio_20d,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_sma_ema_wma_vwap() {
        let closes: Vec<f64> = (0..30).map(|i| 1000.0 + (i as f64) * 10.0).collect();
        let highs: Vec<f64> = closes.iter().map(|c| c + 15.0).collect();
        let lows: Vec<f64> = closes.iter().map(|c| c - 15.0).collect();
        let vols: Vec<f64> = (0..30).map(|i| 100_000.0 + (i as f64) * 1000.0).collect();

        let sma = compute_sma(&closes, 10);
        assert_eq!(sma[8], None);
        assert_eq!(sma[9], Some(1045.0));

        // Linear ramp has equal steady-state lag for EMA and SMA; WMA leads
        let ema = compute_ema(&closes, 10);
        assert_eq!(ema[8], None);
        assert!((ema[29].unwrap() - sma[29].unwrap()).abs() <= 0.1);

        let wma = compute_wma(&closes, 10);
        assert_eq!(wma[8], None);
        assert!(wma[29].unwrap() > sma[29].unwrap());

        // Convex / accelerating series: EMA leads SMA
        let accel: Vec<f64> = (0..30).map(|i| 1000.0 + (i * i) as f64).collect();
        let sma_a = compute_sma(&accel, 10);
        let ema_a = compute_ema(&accel, 10);
        assert!(ema_a[29].unwrap() > sma_a[29].unwrap());

        let vwap = compute_rolling_vwap(&highs, &lows, &closes, &vols, 10);
        assert!(vwap[9].is_some() && vwap[29].unwrap() > vwap[9].unwrap());
    }

    #[test]
    fn test_rsi_macd_bb_obv() {
        let closes: Vec<f64> = (0..60).map(|i| 1000.0 + (i as f64) * 10.0).collect();
        let vols: Vec<f64> = vec![10_000.0; 60];
        let rsi = compute_rsi(&closes, 14);
        assert_eq!(rsi[13], None);
        assert_eq!(rsi[59], Some(100.0));

        let macd = compute_macd(&closes, 12, 26, 9);
        assert!(macd.macd[59].unwrap() > 0.0);
        assert!(macd.signal[59].is_some());
        assert!(macd.histogram[59].is_some());

        let bb = compute_bollinger(&closes, 20, 2.0);
        assert!(bb.upper[59].unwrap() > bb.middle[59].unwrap());
        assert!(bb.middle[59].unwrap() > bb.lower[59].unwrap());

        let obv = compute_obv(&closes, &vols);
        assert_eq!(obv[0], 0.0);
        assert_eq!(obv[59], 590_000.0);
    }

    #[test]
    fn test_flow_summary() {
        let fb = vec![100, 200, -50, 300, 400];
        let ib = vec![50, 100, 100, 200, 300];
        let pb = vec![-150, -300, -50, -500, -700];
        let closes = vec![1000.0; 5];
        let ratios = vec![Some(50.0), Some(50.1), Some(50.1), Some(50.2), Some(50.3)];
        let res = compute_flow_summary(&fb, &ib, &pb, &closes, &ratios);
        assert_eq!(res.recent_5d.dual_buy_days, 4);
        assert_eq!(res.foreign_streak, 2);
        assert_eq!(res.inst_streak, 5);
        assert_eq!(res.latest_foreign_hold_ratio, Some(50.3));
        assert_eq!(res.foreign_hold_ratio_change_20d, None);
    }
}
