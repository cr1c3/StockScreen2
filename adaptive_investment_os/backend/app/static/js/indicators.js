/**
 * Pure Technical Analysis & Supply/Demand Indicator Calculations
 * Works both in browser (window.TechnicalIndicators) and Node tests (module.exports).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.TechnicalIndicators = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function getISOWeekKey(dateStr) {
    const [y, m, d] = dateStr.split("-").map(Number);
    const dt = new Date(Date.UTC(y, m - 1, d));
    const dayNum = dt.getUTCDay() || 7;
    dt.setUTCDate(dt.getUTCDate() + 4 - dayNum);
    const yearStart = new Date(Date.UTC(dt.getUTCFullYear(), 0, 1));
    const weekNo = Math.ceil(((dt - yearStart) / 86400000 + 1) / 7);
    return `${dt.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
  }

  /**
   * Resample daily OHLCV + flow bars into D (daily), W (weekly), or M (monthly) bars.
   */
  function resampleOHLCV(points, timeframe) {
    if (!Array.isArray(points) || points.length === 0) return [];
    if (!timeframe || timeframe === "D") return points;

    const groups = new Map();
    for (const p of points) {
      const key = timeframe === "W" ? getISOWeekKey(p.date) : p.date.slice(0, 7);
      let g = groups.get(key);
      if (!g) {
        g = {
          date: p.date,
          is_warmup: Boolean(p.is_warmup),
          open: Number(p.open),
          high: Number(p.high),
          low: Number(p.low),
          close: Number(p.close),
          volume: Number(p.volume || 0),
          value: Number(p.value || 0),
          institution_buy: Number(p.institution_buy || 0),
          foreign_buy: Number(p.foreign_buy || 0),
          individual_buy: Number(p.individual_buy || 0),
          institution_value: Number(p.institution_value || 0),
          foreign_value: Number(p.foreign_value || 0),
          individual_value: Number(p.individual_value || 0),
          foreign_hold_ratio: p.foreign_hold_ratio ?? null,
          rs_score: p.rs_score ?? null,
          vcp_count: Number(p.vcp_count || 0),
          pivot_price: p.pivot_price ?? null,
          volume_dryup: Boolean(p.volume_dryup),
          prevClose: null,
        };
        groups.set(key, g);
      } else {
        g.date = p.date;
        g.is_warmup = g.is_warmup && Boolean(p.is_warmup);
        g.high = Math.max(g.high, Number(p.high));
        g.low = Math.min(g.low, Number(p.low));
        g.close = Number(p.close);
        g.volume += Number(p.volume || 0);
        g.value += Number(p.value || 0);
        g.institution_buy += Number(p.institution_buy || 0);
        g.foreign_buy += Number(p.foreign_buy || 0);
        g.individual_buy += Number(p.individual_buy || 0);
        g.institution_value += Number(p.institution_value || 0);
        g.foreign_value += Number(p.foreign_value || 0);
        g.individual_value += Number(p.individual_value || 0);
        if (p.foreign_hold_ratio !== null && p.foreign_hold_ratio !== undefined) {
          g.foreign_hold_ratio = p.foreign_hold_ratio;
        }
        if (p.rs_score !== null && p.rs_score !== undefined) g.rs_score = p.rs_score;
        if (p.vcp_count) g.vcp_count = Math.max(g.vcp_count, Number(p.vcp_count));
        if (p.pivot_price !== null && p.pivot_price !== undefined) g.pivot_price = p.pivot_price;
        g.volume_dryup = Boolean(p.volume_dryup);
      }
    }

    const resampled = Array.from(groups.values());
    for (let i = 0; i < resampled.length; i++) {
      const prev = i > 0 ? resampled[i - 1].close : resampled[i].open;
      resampled[i].change_pct = prev > 0 ? Number((((resampled[i].close - prev) / prev) * 100).toFixed(2)) : 0;
    }
    return resampled;
  }

  function computeSMA(values, period) {
    const n = values.length;
    const out = new Array(n).fill(null);
    if (period <= 0 || n < period) return out;
    let sum = 0;
    for (let i = 0; i < n; i++) {
      sum += values[i];
      if (i >= period) sum -= values[i - period];
      if (i >= period - 1) out[i] = Number((sum / period).toFixed(2));
    }
    return out;
  }

  function computeEMA(values, period) {
    const n = values.length;
    const out = new Array(n).fill(null);
    if (period <= 0 || n < period) return out;
    let seed = 0;
    for (let i = 0; i < period; i++) seed += values[i];
    let ema = seed / period;
    out[period - 1] = Number(ema.toFixed(2));
    const k = 2 / (period + 1);
    for (let i = period; i < n; i++) {
      ema = values[i] * k + ema * (1 - k);
      out[i] = Number(ema.toFixed(2));
    }
    return out;
  }

  function computeWMA(values, period) {
    const n = values.length;
    const out = new Array(n).fill(null);
    if (period <= 0 || n < period) return out;
    const denom = (period * (period + 1)) / 2;
    for (let i = period - 1; i < n; i++) {
      let weighted = 0;
      for (let j = 0; j < period; j++) {
        weighted += values[i - period + 1 + j] * (j + 1);
      }
      out[i] = Number((weighted / denom).toFixed(2));
    }
    return out;
  }

  function computeRollingVWAP(points, period) {
    const n = points.length;
    const out = new Array(n).fill(null);
    if (period <= 0 || n < period) return out;
    let pvSum = 0;
    let vSum = 0;
    const pvs = new Array(n);
    const vols = new Array(n);
    for (let i = 0; i < n; i++) {
      const p = points[i];
      const typical = (Number(p.high) + Number(p.low) + Number(p.close)) / 3;
      const vol = Number(p.volume || 0);
      pvs[i] = typical * vol;
      vols[i] = vol;
      pvSum += pvs[i];
      vSum += vols[i];
      if (i >= period) {
        pvSum -= pvs[i - period];
        vSum -= vols[i - period];
      }
      if (i >= period - 1 && vSum > 0) {
        out[i] = Number((pvSum / vSum).toFixed(2));
      }
    }
    return out;
  }

  function computeMA(points, { type = "SMA", period = 20 } = {}) {
    const p = Math.max(1, Math.round(Number(period) || 20));
    const closes = points.map((pt) => Number(pt.close));
    switch (String(type).toUpperCase()) {
      case "EMA":
        return computeEMA(closes, p);
      case "WMA":
        return computeWMA(closes, p);
      case "VWAP":
        return computeRollingVWAP(points, p);
      case "SMA":
      default:
        return computeSMA(closes, p);
    }
  }

  function computeDisparity(close, maVal) {
    if (close === null || close === undefined || maVal === null || maVal === undefined || maVal === 0) {
      return null;
    }
    return Number((((close - maVal) / maVal) * 100).toFixed(2));
  }

  /**
   * Assess MA alignment given sorted (short -> long) MA values at an index.
   */
  function detectMATrendAlignment(maEntries) {
    const valid = maEntries
      .filter((m) => m.value !== null && m.value !== undefined)
      .sort((a, b) => a.period - b.period);
    if (valid.length < 2) return "판정불가";
    let bull = true;
    let bear = true;
    for (let i = 0; i < valid.length - 1; i++) {
      if (!(valid[i].value > valid[i + 1].value)) bull = false;
      if (!(valid[i].value < valid[i + 1].value)) bear = false;
    }
    if (bull) return "정배열";
    if (bear) return "역배열";
    return "혼조";
  }

  function detectCrossEvents(points, shortArr, longArr) {
    const events = [];
    for (let i = 1; i < points.length; i++) {
      const s0 = shortArr[i - 1], l0 = longArr[i - 1];
      const s1 = shortArr[i], l1 = longArr[i];
      if (s0 == null || l0 == null || s1 == null || l1 == null) continue;
      if (s0 <= l0 && s1 > l1) {
        events.push({ index: i, date: points[i].date, price: points[i].low, type: "GC" });
      } else if (s0 >= l0 && s1 < l1) {
        events.push({ index: i, date: points[i].date, price: points[i].high, type: "DC" });
      }
    }
    return events;
  }

  function computeBollingerBands(points, period = 20, mult = 2) {
    const closes = points.map((p) => Number(p.close));
    const n = closes.length;
    const upper = new Array(n).fill(null);
    const middle = new Array(n).fill(null);
    const lower = new Array(n).fill(null);
    if (n < period) return { upper, middle, lower };

    for (let i = period - 1; i < n; i++) {
      let sum = 0;
      for (let j = i - period + 1; j <= i; j++) sum += closes[j];
      const mean = sum / period;
      let sq = 0;
      for (let j = i - period + 1; j <= i; j++) {
        const diff = closes[j] - mean;
        sq += diff * diff;
      }
      const std = Math.sqrt(sq / period);
      middle[i] = Number(mean.toFixed(2));
      upper[i] = Number((mean + mult * std).toFixed(2));
      lower[i] = Number((mean - mult * std).toFixed(2));
    }
    return { upper, middle, lower };
  }

  function computeRSI(points, period = 14) {
    const closes = points.map((p) => Number(p.close));
    const n = closes.length;
    const out = new Array(n).fill(null);
    if (n <= period) return out;

    let gainSum = 0;
    let lossSum = 0;
    for (let i = 1; i <= period; i++) {
      const diff = closes[i] - closes[i - 1];
      if (diff > 0) gainSum += diff;
      else lossSum += -diff;
    }
    let avgGain = gainSum / period;
    let avgLoss = lossSum / period;
    out[period] = avgLoss === 0 ? 100 : Number((100 - 100 / (1 + avgGain / avgLoss)).toFixed(2));

    for (let i = period + 1; i < n; i++) {
      const diff = closes[i] - closes[i - 1];
      const gain = diff > 0 ? diff : 0;
      const loss = diff < 0 ? -diff : 0;
      avgGain = (avgGain * (period - 1) + gain) / period;
      avgLoss = (avgLoss * (period - 1) + loss) / period;
      out[i] = avgLoss === 0 ? 100 : Number((100 - 100 / (1 + avgGain / avgLoss)).toFixed(2));
    }
    return out;
  }

  function computeMACD(points, fast = 12, slow = 26, signalPeriod = 9) {
    const closes = points.map((p) => Number(p.close));
    const n = closes.length;
    const emaFast = computeEMA(closes, fast);
    const emaSlow = computeEMA(closes, slow);
    const macd = new Array(n).fill(null);
    const validMacd = [];
    const validIndices = [];

    for (let i = 0; i < n; i++) {
      if (emaFast[i] !== null && emaSlow[i] !== null) {
        const val = Number((emaFast[i] - emaSlow[i]).toFixed(2));
        macd[i] = val;
        validMacd.push(val);
        validIndices.push(i);
      }
    }

    const sigRaw = computeEMA(validMacd, signalPeriod);
    const signal = new Array(n).fill(null);
    const histogram = new Array(n).fill(null);
    for (let j = 0; j < validIndices.length; j++) {
      const idx = validIndices[j];
      if (sigRaw[j] !== null) {
        signal[idx] = sigRaw[j];
        histogram[idx] = Number((macd[idx] - sigRaw[j]).toFixed(2));
      }
    }
    return { macd, signal, histogram };
  }

  function computeOBV(points) {
    const n = points.length;
    const out = new Array(n).fill(0);
    for (let i = 1; i < n; i++) {
      const vol = Number(points[i].volume || 0);
      if (points[i].close > points[i - 1].close) out[i] = out[i - 1] + vol;
      else if (points[i].close < points[i - 1].close) out[i] = out[i - 1] - vol;
      else out[i] = out[i - 1];
    }
    return out;
  }

  function computeVolumeMA(points, period, field = "volume") {
    const vals = points.map((p) => Number(p[field] || 0));
    return computeSMA(vals, period);
  }

  function getActorRawValue(point, actor, unit) {
    let f = 0, inst = 0, ind = 0;
    if (unit === "shares") {
      f = Number(point.foreign_buy || 0);
      inst = Number(point.institution_buy || 0);
      ind = Number(point.individual_buy || 0);
    } else if (unit === "vol_ratio") {
      const vol = Number(point.volume || 0);
      if (vol > 0) {
        f = (Number(point.foreign_buy || 0) / vol) * 100;
        inst = (Number(point.institution_buy || 0) / vol) * 100;
        ind = (Number(point.individual_buy || 0) / vol) * 100;
      }
    } else {
      // value_eok (억 원)
      f = Number(point.foreign_value ?? Number(point.foreign_buy || 0) * Number(point.close || 0)) / 1e8;
      inst = Number(point.institution_value ?? Number(point.institution_buy || 0) * Number(point.close || 0)) / 1e8;
      ind = Number(point.individual_value ?? Number(point.individual_buy || 0) * Number(point.close || 0)) / 1e8;
    }

    if (actor === "foreign") return f;
    if (actor === "institution") return inst;
    if (actor === "individual") return ind;
    if (actor === "major") return f + inst;
    return 0;
  }

  function formatFlowNum(val, unit) {
    if (unit === "shares") return Math.round(val);
    return Number(val.toFixed(2));
  }

  /**
   * Compute multi-view supply/demand series across daily, cumulative, rolling sum/avg, or foreign hold ratio.
   */
  function computeSupplyDemandSeries(points, options = {}) {
    const {
      mode = "daily",
      unit = "value_eok",
      cumWindow = "visible",
      visibleStartIndex = 0,
      rollingWindow = 20,
      aggType = "sum",
    } = options;

    const n = points.length;
    const actors = ["foreign", "institution", "individual", "major"];
    const result = {};

    for (const actor of actors) {
      const raw = points.map((pt) => getActorRawValue(pt, actor, unit));
      if (mode === "cumulative") {
        let anchorIdx = 0;
        if (cumWindow === "visible") {
          anchorIdx = Math.max(0, Math.min(n - 1, visibleStartIndex));
        } else if (cumWindow !== "all") {
          const w = Number(cumWindow) || 60;
          anchorIdx = Math.max(0, n - w);
        }
        const series = new Array(n).fill(null);
        let acc = 0;
        for (let i = anchorIdx; i < n; i++) {
          acc += raw[i];
          series[i] = formatFlowNum(acc, unit);
        }
        result[actor] = series;
      } else if (mode === "rolling") {
        const w = Math.max(2, Number(rollingWindow) || 20);
        const series = new Array(n).fill(null);
        let sum = 0;
        for (let i = 0; i < n; i++) {
          sum += raw[i];
          if (i >= w) sum -= raw[i - w];
          if (i >= w - 1) {
            const v = aggType === "avg" ? sum / w : sum;
            series[i] = formatFlowNum(v, unit);
          }
        }
        result[actor] = series;
      } else {
        // daily or foreign_ratio (bar base)
        result[actor] = raw.map((v) => formatFlowNum(v, unit));
      }
    }

    result.foreign_hold_ratio = points.map((p) =>
      p.foreign_hold_ratio !== null && p.foreign_hold_ratio !== undefined ? Number(p.foreign_hold_ratio) : null
    );
    return result;
  }

  /**
   * Detect contiguous blocks where both Foreign & Institution are net buyers ("쌍끌이").
   */
  function detectDualBuyingBlocks(points) {
    const blocks = [];
    let start = null;
    for (let i = 0; i < points.length; i++) {
      const isDual = Number(points[i].foreign_buy || 0) > 0 && Number(points[i].institution_buy || 0) > 0;
      if (isDual && start === null) {
        start = i;
      } else if (!isDual && start !== null) {
        blocks.push([start, i - 1]);
        start = null;
      }
    }
    if (start !== null) blocks.push([start, points.length - 1]);
    return blocks;
  }

  function computeStreakFromEnd(arr) {
    let i = arr.length - 1;
    while (i >= 0 && arr[i] === 0) i--;
    if (i < 0) return 0;
    const sign = arr[i] > 0 ? 1 : -1;
    let streak = 0;
    while (i >= 0 && ((arr[i] > 0 && sign > 0) || (arr[i] < 0 && sign < 0))) {
      streak += sign;
      i--;
    }
    return streak;
  }

  function computeWindowFlowSummary(points, startIdx = 0, endIdx = null) {
    if (!points || points.length === 0) {
      return {
        bars: 0,
        foreignShares: 0,
        instShares: 0,
        indivShares: 0,
        foreignEok: 0,
        instEok: 0,
        indivEok: 0,
        dualBuyDays: 0,
        foreignStreak: 0,
        instStreak: 0,
        latestHoldRatio: null,
        holdRatioDelta: null,
      };
    }
    const s = Math.max(0, startIdx);
    const e = endIdx === null ? points.length - 1 : Math.min(points.length - 1, endIdx);
    const sub = points.slice(s, e + 1);
    let foreignShares = 0, instShares = 0, indivShares = 0;
    let foreignVal = 0, instVal = 0, indivVal = 0;
    let dualBuyDays = 0;

    for (const p of sub) {
      const fb = Number(p.foreign_buy || 0);
      const ib = Number(p.institution_buy || 0);
      const pb = Number(p.individual_buy || 0);
      foreignShares += fb;
      instShares += ib;
      indivShares += pb;
      foreignVal += Number(p.foreign_value ?? fb * Number(p.close || 0));
      instVal += Number(p.institution_value ?? ib * Number(p.close || 0));
      indivVal += Number(p.individual_value ?? pb * Number(p.close || 0));
      if (fb > 0 && ib > 0) dualBuyDays += 1;
    }

    const holdRatios = sub.map((p) => p.foreign_hold_ratio).filter((v) => v !== null && v !== undefined);
    const latestHoldRatio = holdRatios.length ? Number(holdRatios[holdRatios.length - 1]) : null;
    const holdRatioDelta = holdRatios.length >= 2 ? Number((latestHoldRatio - holdRatios[0]).toFixed(2)) : null;

    return {
      bars: sub.length,
      foreignShares,
      instShares,
      indivShares,
      foreignEok: Number((foreignVal / 1e8).toFixed(1)),
      instEok: Number((instVal / 1e8).toFixed(1)),
      indivEok: Number((indivVal / 1e8).toFixed(1)),
      dualBuyDays,
      foreignStreak: computeStreakFromEnd(sub.map((p) => Number(p.foreign_buy || 0))),
      instStreak: computeStreakFromEnd(sub.map((p) => Number(p.institution_buy || 0))),
      latestHoldRatio,
      holdRatioDelta,
    };
  }

  return {
    resampleOHLCV,
    computeSMA,
    computeEMA,
    computeWMA,
    computeMA,
    computeDisparity,
    detectMATrendAlignment,
    detectCrossEvents,
    computeBollingerBands,
    computeRSI,
    computeMACD,
    computeOBV,
    computeVolumeMA,
    computeSupplyDemandSeries,
    detectDualBuyingBlocks,
    computeWindowFlowSummary,
  };
});
