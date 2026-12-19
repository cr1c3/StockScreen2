from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.database import SessionLocal
from app.main import app
from app.portfolio.backtester import BacktestEngine
from app.portfolio.engine import PortfolioEngine
from app.portfolio.kelly_position_engine import KellyPositionEngine
from app.portfolio.thesis_lifecycle import InvestmentThesis, ThesisStage

STATIC_INDICATORS_JS = Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "indicators.js"


def _assert_series_close(rust_arr, js_arr, label: str, tol: float = 0.02):
    assert len(rust_arr) == len(js_arr), f"{label}: length mismatch"
    for idx, (r, j) in enumerate(zip(rust_arr, js_arr)):
        if r is None or j is None:
            assert r is None and j is None, f"{label}[{idx}]: null mismatch rust={r}, js={j}"
        else:
            assert abs(float(r) - float(j)) <= tol, f"{label}[{idx}]: rust={r} vs js={j}"


class TestRustCoreBridgeAndParity:
    def test_rust_core_loaded(self):
        assert HAS_RUST_CORE is True
        assert aios_core is not None
        assert aios_core.version() == "0.2.0"

    def test_indicators_parity_with_frontend_js(self):
        bars = []
        base = date(2026, 1, 5)
        for i in range(120):
            close = round(10000.0 + i * 35.0 + 180.0 * math.sin(i * 0.4), 2)
            open_p = round(close - 40.0 * math.cos(i * 0.3), 2)
            high = round(max(open_p, close) + 95.0, 2)
            low = round(min(open_p, close) - 95.0, 2)
            vol = float(100_000 + (i % 15) * 12_500)
            bars.append(
                {
                    "date": (base + timedelta(days=i)).isoformat(),
                    "open": open_p,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": vol,
                }
            )

        node_script = """
const fs = require("fs");
const TI = require(process.argv[1]);
const bars = JSON.parse(fs.readFileSync(0, "utf8"));
const out = {
  sma20: TI.computeMA(bars, { type: "SMA", period: 20 }),
  ema20: TI.computeMA(bars, { type: "EMA", period: 20 }),
  wma20: TI.computeMA(bars, { type: "WMA", period: 20 }),
  vwap20: TI.computeMA(bars, { type: "VWAP", period: 20 }),
  rsi14: TI.computeRSI(bars, 14),
  macd: TI.computeMACD(bars, 12, 26, 9),
  bb20: TI.computeBollingerBands(bars, 20, 2),
  obv: TI.computeOBV(bars),
};
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            ["node", "-e", node_script, str(STATIC_INDICATORS_JS)],
            input=json.dumps(bars),
            text=True,
            capture_output=True,
            check=True,
        )
        js_res = json.loads(proc.stdout)

        highs = [b["high"] for b in bars]
        lows = [b["low"] for b in bars]
        closes = [b["close"] for b in bars]
        vols = [b["volume"] for b in bars]

        _assert_series_close(aios_core.compute_sma(closes, 20), js_res["sma20"], "SMA20")
        _assert_series_close(aios_core.compute_ema(closes, 20), js_res["ema20"], "EMA20")
        _assert_series_close(aios_core.compute_wma(closes, 20), js_res["wma20"], "WMA20")
        _assert_series_close(aios_core.compute_rolling_vwap(highs, lows, closes, vols, 20), js_res["vwap20"], "VWAP20")
        _assert_series_close(aios_core.compute_rsi(closes, 14), js_res["rsi14"], "RSI14")

        r_macd = aios_core.compute_macd(closes, 12, 26, 9)
        _assert_series_close(r_macd["macd"], js_res["macd"]["macd"], "MACD")
        _assert_series_close(r_macd["signal"], js_res["macd"]["signal"], "MACD_Signal")
        _assert_series_close(r_macd["histogram"], js_res["macd"]["histogram"], "MACD_Hist")

        r_bb = aios_core.compute_bollinger(closes, 20, 2.0)
        _assert_series_close(r_bb["upper"], js_res["bb20"]["upper"], "BB_Upper")
        _assert_series_close(r_bb["middle"], js_res["bb20"]["middle"], "BB_Middle")
        _assert_series_close(r_bb["lower"], js_res["bb20"]["lower"], "BB_Lower")

        _assert_series_close(aios_core.compute_obv(closes, vols), js_res["obv"], "OBV", tol=1e-6)


class TestRiskAndStateInvariants:
    def test_position_sizing_invariants(self):
        pe = PortfolioEngine(default_risk_pct=1.0, default_atr_multiplier=2.0, max_allocation_pct=20.0)

        # Extreme ATR (> entry_price) must never produce negative/zero stop_loss
        extreme = pe.calculate_position(total_capital=50_000_000.0, entry_price=10_000.0, atr=50_000.0, risk_pct=2.0)
        assert 0.0 < extreme["stop_loss"] < 10_000.0 < extreme["target"]
        assert extreme["allocation_pct"] <= 20.0001

        # Zero / negative inputs rejected cleanly
        with pytest.raises(ValueError):
            pe.calculate_position(total_capital=0.0, entry_price=10_000.0, atr=500.0)
        with pytest.raises(ValueError):
            pe.calculate_position(total_capital=10_000_000.0, entry_price=-100.0, atr=500.0)

        # Allocation cap holds across parameter combinations
        for cap in (5_000_000.0, 25_000_000.0, 200_000_000.0):
            for atr in (0.0, 150.0, 2500.0):
                for r in (0.5, 2.0, 5.0):
                    out = pe.calculate_position(cap, 10_000.0, atr, risk_pct=r)
                    assert out["shares"] >= 0
                    assert out["position_value"] <= cap * 0.20 + 1e-6
                    assert 0.0 < out["stop_loss"] < 10_000.0 < out["target"]

    def test_kelly_bounds_and_monotonicity(self):
        ke = KellyPositionEngine(max_portfolio_risk_budget=0.20)
        for wr in (0.35, 0.55, 0.65, 0.85):
            res = ke.compute_position_sizing(wr, 2.2, 0.25)
            assert 0.0 <= res["quarter_kelly_pct"] <= res["half_kelly_pct"] <= res["full_kelly_pct"] <= 20.0

    def test_thesis_stage_state_machine(self):
        thesis = InvestmentThesis("th-1", "005930", "HBM4", "Packaging bottleneck")
        assert thesis.update_stage(ThesisStage.LEADING_INDICATORS, "Order growth")["kelly_scale"] == 0.25
        assert thesis.update_stage(ThesisStage.CONFIRMATION, "EPS beat")["kelly_scale"] == 0.50
        assert thesis.update_stage(ThesisStage.POSITION_SCALING, "Breakout")["kelly_scale"] == 1.00
        assert thesis.update_stage(ThesisStage.INVALIDATION, "Thesis broken")["kelly_scale"] == 0.00

        # Terminal invalidation cannot recover directly
        with pytest.raises(ValueError):
            thesis.update_stage(ThesisStage.POSITION_SCALING, "Invalid retry")

        # Hypothesis cannot jump directly to Position Scaling
        fresh = InvestmentThesis("th-2", "000660", "HBM", "Supply squeeze")
        with pytest.raises(ValueError):
            fresh.update_stage(ThesisStage.POSITION_SCALING, "Illegal skip")


class TestRustBacktesterAndEndpoints:
    def setup_method(self):
        self.client = TestClient(app)

    def test_system_core_and_chart_meta_endpoints(self):
        resp = self.client.get("/api/system/core")
        assert resp.status_code == 200
        data = resp.json()
        assert data["rust_core_enabled"] is True
        assert data["engine"] == "rust"
        assert data["version"] == "0.2.0"

        c_resp = self.client.get("/api/screener/chart/005930?target_date=2026-07-20&days=120&sync_flow=false")
        assert c_resp.status_code == 200
        assert c_resp.json()["meta"]["core_engine"] == "rust"

    def test_vnext_thesis_http_404_and_400(self):
        not_found = self.client.patch(
            "/api/vnext/thesis/non-existent-id/stage",
            json={"new_stage": "Confirmation", "reason": "check 404"},
        )
        assert not_found.status_code == 404

        create_r = self.client.post(
            "/api/vnext/thesis",
            json={
                "thesis_id": "rust-test-thesis-1",
                "ticker": "005930",
                "title": "Test",
                "hypothesis": "H1",
                "leading_indicators": ["ind1"],
                "confirmation_criteria": ["conf1"],
                "invalidation_rules": ["inv1"],
            },
        )
        assert create_r.status_code == 200

        illegal = self.client.patch(
            "/api/vnext/thesis/rust-test-thesis-1/stage",
            json={"new_stage": "Position Scaling", "reason": "skip stages"},
        )
        assert illegal.status_code == 400

    def test_backtest_python_vs_rust_parity_on_synthetic_ctx(self):
        engine = BacktestEngine()
        dates = [date(2026, 6, 1) + timedelta(days=i) for i in range(12)]
        ticker_names = ["T1", "T2"]
        num_days = len(dates)
        prices_flat = [None] * (2 * num_days)
        price_map = {"T1": {}, "T2": {}}
        for d_idx, td in enumerate(dates):
            b1 = (100.0, 125.0, 99.0, 122.0) if d_idx == 2 else (100.0, 103.0, 98.0, 101.0)
            b2 = (88.0, 91.0, 86.0, 89.0) if d_idx == 2 else (100.0, 102.0, 98.0, 100.0)
            prices_flat[0 * num_days + d_idx] = b1
            prices_flat[1 * num_days + d_idx] = b2
            price_map["T1"][td] = {"open": b1[0], "high": b1[1], "low": b1[2], "close": b1[3]}
            price_map["T2"][td] = {"open": b2[0], "high": b2[1], "low": b2[2], "close": b2[3]}

        raw_candidates = [[] for _ in range(num_days)]
        raw_candidates[0] = [("T1", 100.0), ("T2", 100.0)]
        candidates_indexed = [[(0, 100.0), (1, 100.0)]] + [[] for _ in range(num_days - 1)]

        ctx = {
            "trading_dates": dates,
            "date_strs": [str(d) for d in dates],
            "entry_active": [True] * num_days,
            "regimes": ["Bull"] * num_days,
            "ticker_names": ticker_names,
            "prices_flat": prices_flat,
            "beta_etf_bars": [None] * num_days,
            "candidates_indexed": candidates_indexed,
            "raw_candidates": raw_candidates,
            "price_map": price_map,
        }

        py_out = engine._run_python_simulation(ctx, holding_days=5, capital=10_000_000.0)
        rs_out = dict(
            aios_core.simulate_backtest(
                ctx["date_strs"],
                ctx["ticker_names"],
                ctx["entry_active"],
                ctx["regimes"],
                ctx["prices_flat"],
                ctx["beta_etf_bars"],
                ctx["candidates_indexed"],
                5,
                10_000_000.0,
                1.0,
                1.0,
            )
        )
        assert rs_out["total_trades"] == py_out["total_trades"]
        assert abs(rs_out["net_profit"] - py_out["net_profit"]) < 1e-6
        assert abs(rs_out["max_drawdown_pct"] - py_out["max_drawdown_pct"]) < 1e-6
        assert abs(rs_out["sharpe_ratio"] - py_out["sharpe_ratio"]) < 1e-6

    def test_backtest_run_and_parallel_sweep_endpoint(self):
        session = SessionLocal()
        try:
            bt = BacktestEngine()
            res = bt.run_backtest(
                session=session,
                rule_name="stage2_minervini",
                start_date=datetime.strptime("2026-06-22", "%Y-%m-%d").date(),
                end_date=datetime.strptime("2026-07-03", "%Y-%m-%d").date(),
                holding_days=5,
            )
            assert res["summary"]["engine_backend"] == "rust"
            assert "max_drawdown_pct" in res["summary"]
            assert "sharpe_ratio" in res["summary"]
        finally:
            session.close()

        sweep_resp = self.client.post(
            "/api/backtest/sweep",
            json={
                "rule_name": "stage2_minervini",
                "start_date": "2026-06-22",
                "end_date": "2026-07-03",
                "holding_days_list": [5, 10],
                "stop_loss_scales": [0.8, 1.0],
                "target_scales": [1.0, 1.2],
                "capital": 100000000.0,
            },
        )
        assert sweep_resp.status_code == 200
        sweep_data = sweep_resp.json()
        assert sweep_data["engine_backend"] == "rust"
        assert sweep_data["total_combinations"] == 8
        assert len(sweep_data["results"]) == 8
        assert sweep_data["results"][0]["strategy_return_pct"] >= sweep_data["results"][-1]["strategy_return_pct"]
