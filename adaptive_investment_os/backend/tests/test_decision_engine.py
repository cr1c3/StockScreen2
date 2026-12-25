from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core_bridge import HAS_RUST_CORE, aios_core
from app.database import Base
from app.main import app
from app.models.feature import FeatureStore
from app.models.stock import DailyOHLCV, StockMetadata
from app.portfolio.market_health_engine import MarketHealthEngine, apply_bear_market_regime_cap
from app.services import decision_engine, portfolio_tracker


class TestAiosCoreV2:
    def test_v2_version_and_risk_guards(self):
        assert HAS_RUST_CORE is True
        assert aios_core.version() == "0.2.0"

        normal = aios_core.compute_drawdown_brake(1.5, 0, 1.5)
        assert normal["mode"] == "normal" and normal["effective_risk_pct"] == 1.5

        caution = aios_core.compute_drawdown_brake(6.0, 0, 1.5)
        assert caution["mode"] == "caution" and caution["effective_risk_pct"] == 1.0

        defensive = aios_core.compute_drawdown_brake(11.0, 0, 1.5)
        assert defensive["mode"] == "defensive" and defensive["effective_risk_pct"] == 0.5
        assert defensive["allow_risk_off_scout"] is False

        cap_ok = aios_core.evaluate_sector_risk_cap(1.5, 1, 1.5, 3, 3.5)
        assert cap_ok["allowed"] is True and cap_ok["allowed_risk_pct"] == 1.5

        cap_clamped = aios_core.evaluate_sector_risk_cap(2.8, 2, 1.5, 3, 3.5)
        assert cap_clamped["allowed"] is True and abs(cap_clamped["allowed_risk_pct"] - 0.7) < 1e-4

        cap_blocked = aios_core.evaluate_sector_risk_cap(0.0, 3, 1.0, 3, 3.5)
        assert cap_blocked["allowed"] is False

    def test_simulate_backtest_v2_single_share_and_costs(self):
        num_days = 6
        dates = [f"2026-07-0{i}" for i in range(1, num_days + 1)]
        # High-price stock where only 1 share fits inside budget -> must not split into 0 shares
        prices = [
            (1_000_000.0, 1_010_000.0, 990_000.0, 1_000_000.0),
            (1_000_000.0, 1_120_000.0, 995_000.0, 1_110_000.0),
            (1_110_000.0, 1_120_000.0, 1_050_000.0, 1_060_000.0),
            (1_060_000.0, 1_070_000.0, 1_040_000.0, 1_050_000.0),
            (1_050_000.0, 1_060_000.0, 1_030_000.0, 1_040_000.0),
            (1_040_000.0, 1_050_000.0, 1_020_000.0, 1_030_000.0),
        ]
        ma10 = [None, None, 1_080_000.0, 1_080_000.0, 1_080_000.0, 1_080_000.0]
        cands = [[(0, 1_000_000.0, 85.0, 6.0, True)]] + [[] for _ in range(num_days - 1)]

        out = aios_core.simulate_backtest_v2(
            dates,
            ["EXPENSIVE"],
            [0],
            [True] * num_days,
            ["Bull"] * num_days,
            prices,
            ma10,
            cands,
            5_000_000.0,
            20,
            30.0,
            5.0,
            10.0,
            999.0,
            0.5,
            True,
            True,
            True,
            True,
            3,
            3.5,
            70.0,
            72.0,
            76.0,
            80.0,
        )
        assert out["partial_tp_count"] == 1
        assert out["total_trades"] == 1
        assert out["trades"][0]["shares"] == 1
        assert out["trades"][0]["exit_reason"] == "MA10 Trailing Exit"


class TestPortfolioTrackerLifecycle:
    @staticmethod
    def _memory_db():
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        return sessionmaker(bind=engine)()

    def test_buy_partial_exit_and_close_updates_journal_and_risk(self):
        db = self._memory_db()
        try:
            db.add(StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", sector="반도체", is_active=True))
            start = date(2026, 7, 1)
            for i in range(15):
                d = start + timedelta(days=i)
                close = 70000 + (8000 if i == 14 else i * 300)
                db.add(
                    DailyOHLCV(
                        ticker="005930",
                        trade_date=d,
                        open=close - 200,
                        high=close + 500,
                        low=close - 500,
                        close=close,
                        volume=1_000_000,
                        value=close * 1_000_000,
                    )
                )
            db.commit()

            portfolio_tracker.record_buy(
                db,
                ticker="5930",
                quantity=100,
                entry_price=70000.0,
                stop_loss=65800.0,
                entry_date=date(2026, 7, 2),
                total_capital=100_000_000.0,
            )
            ov1 = portfolio_tracker.get_portfolio_overview(db, 100_000_000.0, date(2026, 7, 15))
            assert ov1["open_count"] == 1
            assert ov1["sector_open_risk_pct"]["반도체"] > 0
            assert any(a["code"] == "partial_tp_ready" for a in ov1["alerts"])

            # Partial exit halves shares, raises stop to breakeven (+0.5%), zeroes open risk
            px = portfolio_tracker.record_partial_exit(db, "005930", 77000.0, date(2026, 7, 15), 100_000_000.0)
            assert px["sold_quantity"] == 50
            assert px["remaining_quantity"] == 50
            assert px["new_stop_loss"] == 70350.0

            ov2 = portfolio_tracker.get_portfolio_overview(db, 100_000_000.0, date(2026, 7, 15))
            assert ov2["total_open_risk_pct"] == 0.0
            assert ov2["journal_stats"]["total_closed"] == 1

            cl = portfolio_tracker.close_position(db, "005930", 76000.0, date(2026, 7, 16), 100_000_000.0, "MA10 exit")
            assert cl["closed_quantity"] == 50
            ov3 = portfolio_tracker.get_portfolio_overview(db, 100_000_000.0, date(2026, 7, 16))
            assert ov3["open_count"] == 0
            assert ov3["journal_stats"]["total_closed"] == 2
        finally:
            db.close()

    def test_refresh_missing_features_handles_datetime64_ms(self):
        db = self._memory_db()
        try:
            d0 = date(2026, 12, 18)
            d1 = date(2026, 12, 24)
            db.add(StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", sector="반도체", is_active=True))
            db.add(
                FeatureStore(
                    base_date=d0,
                    ticker="005930",
                    close_price=70000.0,
                    prev_close=69500.0,
                    change_pct=0.72,
                    volume=1_000_000,
                )
            )
            for d, px in ((d0, 70000.0), (d1, 71500.0)):
                db.add(
                    DailyOHLCV(
                        ticker="005930",
                        trade_date=d,
                        open=px - 200,
                        high=px + 300,
                        low=px - 300,
                        close=px,
                        volume=1_000_000,
                        value=int(px * 1_000_000),
                    )
                )
            db.commit()

            # Simulate Polars to_pandas() returning datetime64[ms] trade_date
            fake_feat = pd.DataFrame([
                {
                    "ticker": "005930",
                    "trade_date": pd.Timestamp("2026-12-18").as_unit("ms"),
                    "close_price": 70000.0,
                    "prev_close": 69500.0,
                    "change_pct": 0.72,
                    "volume": 1_000_000,
                    "ma20": 69000.0,
                },
                {
                    "ticker": "005930",
                    "trade_date": pd.Timestamp("2026-12-24").as_unit("ms"),
                    "close_price": 71500.0,
                    "prev_close": 70000.0,
                    "change_pct": 2.14,
                    "volume": 1_000_000,
                    "ma20": 69500.0,
                },
            ])
            with patch("app.pipeline.calculator.Calculator.calculate_features", return_value=fake_feat):
                res = decision_engine.refresh_missing_features(db, max_days=10)

            assert res["status"] == "updated"
            assert res["updated_days"] == 1
            assert res["updated_rows"] == 1
            assert res["freshness"]["feature_latest_date"] == "2026-12-24"
            assert res["freshness"]["is_feature_stale"] is False
            stored = db.query(FeatureStore).filter(FeatureStore.base_date == d1, FeatureStore.ticker == "005930").first()
            assert stored is not None
            assert float(stored.close_price) == 71500.0
        finally:
            db.close()


class TestDecisionEndpoints:
    def setup_method(self):
        self.client = TestClient(app)

    def test_system_core_v2_and_decision_today(self):
        core = self.client.get("/api/system/core")
        assert core.status_code == 200
        assert core.json()["version"] == "0.2.0"

        asset = self.client.get("/static/js/decision_ui.js")
        assert asset.status_code == 200

        resp = self.client.get("/api/decision/today?capital=100000000&target_date=2026-07-20&sync_flow=false")
        assert resp.status_code == 200
        data = resp.json()
        assert "market_signal" in data
        assert "freshness" in data
        assert "funnel_summary" in data
        assert "recommendations" in data
        assert "portfolio" in data
        assert 0.0 <= data["market_signal"]["health_score"] <= 100.0

        pos_resp = self.client.get("/api/decision/positions?capital=100000000")
        assert pos_resp.status_code == 200

    def test_recalibrated_market_health_formula(self):
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            rec = MarketHealthEngine().run_market_health_check(db, date(2026, 7, 3))
            assert rec is not None
            assert isinstance(rec.details_json, dict)
            assert "breadth_composite" in rec.details_json["market_breadth"]
            assert "raw_regime" in rec.details_json
            assert "regime_capped" in rec.details_json
            assert "index_trend" in rec.details_json
            assert 0.0 <= rec.details_json["health_score"] <= 100.0
        finally:
            db.close()


class TestMarketHealthV14Guards:
    def test_bear_market_regime_cap_matrix(self):
        bear_idx = {
            "available": True,
            "score": 18.0,
            "kospi": {"above_ma50": False, "above_ma200": False, "dist_ma200_pct": -19.1, "dist_ma50_pct": -1.0},
            "kosdaq": {"above_ma50": True, "above_ma200": False, "dist_ma200_pct": -18.3, "dist_ma50_pct": 2.8},
        }
        # Deep bear + failing breakout/PF -> Risk Off
        reg, capped, reason = apply_bear_market_regime_cap(
            raw_regime="Constructive",
            ratio_ma50=51.5,
            ratio_ma200=25.1,
            index_trend=bear_idx,
            breakout_failure_rate=71.0,
            profit_factor=0.29,
        )
        assert reg == "Risk Off"
        assert capped is True
        assert reason is not None

        # Deep bear without failing strategy -> capped at Weakening
        reg2, capped2, _ = apply_bear_market_regime_cap(
            raw_regime="Constructive",
            ratio_ma50=51.5,
            ratio_ma200=25.1,
            index_trend=bear_idx,
            breakout_failure_rate=40.0,
            profit_factor=1.2,
        )
        assert reg2 == "Weakening"
        assert capped2 is True

        # Bear rally with both indices above MA50, breadth50 >= 55%, low failure rate -> Neutral cap
        rally_idx = {
            "available": True,
            "score": 38.0,
            "kospi": {"above_ma50": True, "above_ma200": False, "dist_ma200_pct": -6.0, "dist_ma50_pct": 2.0},
            "kosdaq": {"above_ma50": True, "above_ma200": False, "dist_ma200_pct": -5.0, "dist_ma50_pct": 3.0},
        }
        reg3, capped3, _ = apply_bear_market_regime_cap(
            raw_regime="Bull",
            ratio_ma50=60.0,
            ratio_ma200=28.0,
            index_trend=rally_idx,
            breakout_failure_rate=35.0,
            profit_factor=1.3,
        )
        assert reg3 == "Neutral"
        assert capped3 is True

        # Healthy bull market -> uncapped
        bull_idx = {
            "available": True,
            "score": 95.0,
            "kospi": {"above_ma50": True, "above_ma200": True, "dist_ma200_pct": 12.0, "dist_ma50_pct": 4.0},
            "kosdaq": {"above_ma50": True, "above_ma200": True, "dist_ma200_pct": 8.0, "dist_ma50_pct": 3.0},
        }
        reg4, capped4, reason4 = apply_bear_market_regime_cap(
            raw_regime="Bull",
            ratio_ma50=70.0,
            ratio_ma200=62.0,
            index_trend=bull_idx,
            breakout_failure_rate=30.0,
            profit_factor=1.8,
        )
        assert reg4 == "Bull"
        assert capped4 is False
        assert reason4 is None

    def test_setup_density_ignores_bear_market_vcp_below_ma200(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        db = sessionmaker(bind=engine)()
        try:
            d = date(2026, 12, 24)
            # 100 stocks below MA200 with vcp_count=2 should NOT saturate setup_score at 100
            for i in range(100):
                tkr = f"{i:06d}"
                db.add(StockMetadata(ticker=tkr, company_name=f"종목{i}", market="KOSPI", sector="IT", is_active=True))
                db.add(
                    FeatureStore(
                        base_date=d,
                        ticker=tkr,
                        close_price=9000.0,
                        prev_close=9000.0,
                        change_pct=0.0,
                        volume=100_000,
                        ma50=9500.0,
                        ma200=12000.0,
                        trend_stage=1,
                        vcp_count=2,
                        pivot_price=9100.0,
                        volume_dryup=True,
                    )
                )
            db.commit()
            score, details = MarketHealthEngine().calculate_setup_density(db, d)
            assert score == 0.0
            assert details["vcp_active_count"] == 100
            assert details["vcp_uptrend_count"] == 0
        finally:
            db.close()

    def test_risk_off_scout_rejects_high_unclamped_atr(self):
        from unittest.mock import MagicMock

        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        db = sessionmaker(bind=engine)()
        try:
            d = date(2026, 12, 24)
            for idx, (tkr, name, atr_val) in enumerate([
                ("089590", "제주항공", 823.0),   # 8.23% ATR -> 12.35% natural stop -> must reject
                ("005930", "삼성전자", 350.0),   # 3.50% ATR -> 5.25% natural stop -> must pass
            ]):
                db.add(StockMetadata(ticker=tkr, company_name=name, market="KOSPI", sector=f"섹터{idx}", is_active=True))
                for offset in range(25):
                    dt = d - timedelta(days=24 - offset)
                    db.add(
                        DailyOHLCV(
                            ticker=tkr,
                            trade_date=dt,
                            open=10000.0,
                            high=10200.0,
                            low=9800.0,
                            close=10000.0,
                            volume=1_000_000,
                            value=10_000_000_000,
                        )
                    )
                db.add(
                    FeatureStore(
                        base_date=d,
                        ticker=tkr,
                        close_price=10000.0,
                        prev_close=9900.0,
                        change_pct=1.0,
                        volume=1_000_000,
                        ma10=9850.0,
                        ma20=9700.0,
                        ma50=9200.0,
                        ma150=8500.0,
                        ma200=8000.0,
                        rs_score=95.0,
                        trend_score=10.0,
                        trend_stage=2,
                        atr14=atr_val,
                        atr_pct=round(atr_val / 100.0, 2),
                        vcp_score=90.0,
                        volume_dryup=True,
                    )
                )
            db.commit()

            fake_health = MagicMock()
            fake_health.market_regime = "Risk Off"
            fake_health.details_json = {"health_score": 25.0, "market_breadth": {"above_ma50_pct": 40.0, "above_ma200_pct": 25.1}}

            def fake_score(f, m, avg_val, ret5, sec_rank, flow_rows):
                return {
                    "ticker": f.ticker,
                    "company_name": m.company_name,
                    "sector": m.sector,
                    "close": 10000.0,
                    "grade": "S",
                    "scores": {"total": 86.0, "trend": 33.0, "flow": 25.0, "sector": 12.0, "setup": 16.0},
                    "rs_score": 95.0,
                    "atr_pct": float(f.atr_pct),
                    "disparity_20d": 3.0,
                    "retail_crowding": False,
                    "flow_unverified": False,
                    "reasons": ["테스트"],
                    "caution": "주의",
                }

            with patch("app.services.decision_engine.MarketHealthEngine.run_market_health_check", return_value=fake_health), \
                 patch("app.services.decision_engine._score_candidate", side_effect=fake_score):
                brief = decision_engine.get_daily_decision_brief(db, capital=100_000_000.0, target_date=d, sync_flow=False)

            rec_tickers = [r["ticker"] for r in brief["recommendations"]]
            assert "089590" not in rec_tickers
            assert "005930" in rec_tickers
            assert brief["recommendations"][0]["stop_loss_pct"] == 5.25
        finally:
            db.close()
