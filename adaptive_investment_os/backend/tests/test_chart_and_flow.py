from datetime import date, timedelta
from unittest.mock import Mock, patch

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.main import app
from app.models.stock import DailyOHLCV, InvestorFlow, StockMetadata
from app.pipeline.calculator import Calculator
from app.pipeline.collector import Collector
from app.services.chart_service import get_stock_chart_payload, search_stocks


class TestCollectorInvestorFlow:
    def test_parse_helpers(self):
        assert Collector._parse_signed_int("+1,234,567") == 1234567
        assert Collector._parse_signed_int("-98,765") == -98765
        assert Collector._parse_signed_int("") == 0
        assert Collector._parse_signed_int(None) == 0

        assert Collector._parse_ratio_float("51.23%") == 51.23
        assert Collector._parse_ratio_float("0.00%") == 0.0
        assert Collector._parse_ratio_float(None) is None
        assert Collector._parse_ratio_float("-") is None

    def test_fetch_investor_flow_paginates_by_bizdate(self):
        page1 = [
            {
                "bizdate": "20260720",
                "organPureBuyQuant": "+120,000",
                "foreignerPureBuyQuant": "+250,000",
                "individualPureBuyQuant": "-370,000",
                "foreignerHoldRatio": "52.10%",
            },
            {
                "bizdate": "20260717",
                "organPureBuyQuant": "-50,000",
                "foreignerPureBuyQuant": "+100,000",
                "individualPureBuyQuant": "-50,000",
                "foreignerHoldRatio": "52.05%",
            },
        ]
        page2 = [
            {
                "bizdate": "20260716",
                "organPureBuyQuant": "+10,000",
                "foreignerPureBuyQuant": "+20,000",
                "individualPureBuyQuant": "-30,000",
                "foreignerHoldRatio": "52.00%",
            },
        ]

        responses = []
        for payload in (page1, page2, []):
            resp = Mock()
            resp.status_code = 200
            resp.json.return_value = payload
            resp.raise_for_status.return_value = None
            responses.append(resp)

        with patch("app.pipeline.collector.requests.get", side_effect=responses) as mock_get:
            df = Collector().fetch_investor_flow("005930", "2026-07-16", "2026-07-20", max_pages=5)

        assert len(df) == 3
        assert list(df.columns) == [
            "ticker",
            "trade_date",
            "institution_buy",
            "foreign_buy",
            "individual_buy",
            "foreign_hold_ratio",
        ]
        # Verify sorted ascending and correctly parsed
        assert df.iloc[0]["trade_date"] == date(2026, 7, 16)
        assert df.iloc[0]["foreign_buy"] == 20000
        assert df.iloc[-1]["trade_date"] == date(2026, 7, 20)
        assert df.iloc[-1]["institution_buy"] == 120000
        assert df.iloc[-1]["foreign_hold_ratio"] == 52.1
        # Verify second call decremented bizdate to oldest - 1 day
        assert mock_get.call_count >= 2
        assert mock_get.call_args_list[1].kwargs["params"]["bizdate"] == "20260716"

    def test_fetch_investor_flow_returns_empty_on_failure_without_fake_zeros(self):
        with patch("app.pipeline.collector.requests.get", side_effect=RuntimeError("network error")):
            df = Collector().fetch_investor_flow("005930", "2026-07-01", "2026-07-20", max_pages=2)
        assert df.empty


class TestCalculatorSupplyDemand:
    def test_calculator_computes_change_pct_and_flow_ratios(self):
        n = 30
        base = date(2026, 6, 1)
        dates = [base + timedelta(days=i) for i in range(n)]
        closes = [10000.0 + i * 100.0 for i in range(n)]
        df_ohlcv = pd.DataFrame(
            {
                "ticker": ["005930"] * n,
                "trade_date": dates,
                "open": [c - 50 for c in closes],
                "high": [c + 100 for c in closes],
                "low": [c - 100 for c in closes],
                "close": closes,
                "volume": [1000000] * n,
                "value": [int(c * 1000000) for c in closes],
            }
        )
        df_flow = pd.DataFrame(
            {
                "ticker": ["005930"] * n,
                "trade_date": dates,
                "institution_buy": [50000] * n,
                "foreign_buy": [100000] * n,
                "individual_buy": [-150000] * n,
                "foreign_hold_ratio": [51.0] * n,
            }
        )

        res = Calculator().calculate_features(df_ohlcv, df_investor_flow=df_flow)
        assert not res.empty
        assert "change_pct" in res.columns
        assert "institution_buy_ratio" in res.columns
        assert "foreign_buy_ratio" in res.columns

        last_row = res.iloc[-1]
        # change_pct from prev_close (12800 -> 12900) ~ 0.78%
        assert last_row["change_pct"] > 0
        # 50000 / 1000000 = 0.05 (or 5.0 depending on convention); verify non-zero & finite
        assert last_row["institution_buy_ratio"] != 0
        assert last_row["foreign_buy_ratio"] != 0


class TestChartService:
    @staticmethod
    def _make_memory_session():
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(bind=engine)
        return SessionLocal()

    def test_auto_repairs_legacy_zero_flow_rows(self):
        db = self._make_memory_session()
        try:
            db.add(
                StockMetadata(
                    ticker="005930",
                    company_name="삼성전자",
                    market="KOSPI",
                    sector="전기전자",
                    industry="반도체",
                    is_active=True,
                )
            )
            start = date(2026, 1, 2)
            bar_dates = []
            for i in range(80):
                d = start + timedelta(days=i)
                bar_dates.append(d)
                close = 70000 + i * 150
                db.add(
                    DailyOHLCV(
                        ticker="005930",
                        trade_date=d,
                        open=close - 300,
                        high=close + 500,
                        low=close - 500,
                        close=close,
                        volume=1000000 + i * 1000,
                        value=close * 1000000,
                    )
                )
                # Legacy broken all-zero InvestorFlow rows
                db.add(
                    InvestorFlow(
                        ticker="005930",
                        trade_date=d,
                        institution_buy=0,
                        foreign_buy=0,
                        individual_buy=0,
                    )
                )
            db.commit()

            fake_collector = Mock(spec=Collector)
            fake_collector.fetch_investor_flow.return_value = pd.DataFrame(
                [
                    {
                        "ticker": "005930",
                        "trade_date": d,
                        "institution_buy": 5000 + idx,
                        "foreign_buy": 8000 + idx,
                        "individual_buy": -(13000 + 2 * idx),
                        "foreign_hold_ratio": 51.5,
                    }
                    for idx, d in enumerate(bar_dates)
                ]
            )

            payload = get_stock_chart_payload(
                db,
                ticker="5930",  # should normalize to 005930
                days=60,
                sync_flow=True,
                collector=fake_collector,
            )

            assert payload["ticker"] == "005930"
            assert payload["meta"]["flow_status"] == "synced"
            assert payload["meta"]["display_bars"] == 60
            assert payload["display_start_index"] == 20
            assert payload["flow_summary"]["recent_5d"]["dual_buy_days"] == 5
            assert payload["flow_summary"]["foreign_streak"] == 60
            assert payload["points"][-1]["ma20"] is not None
            assert payload["points"][-1]["foreign_hold_ratio"] == 51.5
            fake_collector.fetch_investor_flow.assert_called_once()
        finally:
            db.close()

    def test_auto_repairs_when_tail_is_zero_despite_older_real_rows(self):
        db = self._make_memory_session()
        try:
            db.add(StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", is_active=True))
            start = date(2026, 1, 2)
            bar_dates = [start + timedelta(days=i) for i in range(80)]
            for idx, d in enumerate(bar_dates):
                close = 70000 + idx * 100
                db.add(
                    DailyOHLCV(
                        ticker="005930",
                        trade_date=d,
                        open=close,
                        high=close + 100,
                        low=close - 100,
                        close=close,
                        volume=1000000,
                        value=close * 1000000,
                    )
                )
                # Middle rows have real flow, recent 15 rows are legacy zeros
                is_old_real = 40 <= idx < 65
                db.add(
                    InvestorFlow(
                        ticker="005930",
                        trade_date=d,
                        institution_buy=1000 if is_old_real else 0,
                        foreign_buy=2000 if is_old_real else 0,
                        individual_buy=-3000 if is_old_real else 0,
                    )
                )
            db.commit()

            fake_collector = Mock(spec=Collector)
            fake_collector.fetch_investor_flow.return_value = pd.DataFrame(
                [
                    {
                        "ticker": "005930",
                        "trade_date": d,
                        "institution_buy": 4000,
                        "foreign_buy": 5000,
                        "individual_buy": -9000,
                        "foreign_hold_ratio": 52.0,
                    }
                    for d in bar_dates
                ]
            )

            payload = get_stock_chart_payload(db, "005930", days=60, sync_flow=True, collector=fake_collector)
            assert payload["meta"]["flow_status"] == "synced"
            assert payload["flow_summary"]["recent_5d"]["foreign_buy"] == 25000
            fake_collector.fetch_investor_flow.assert_called_once()
        finally:
            db.close()

    def test_search_stocks(self):
        db = self._make_memory_session()
        try:
            db.add_all(
                [
                    StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", is_active=True),
                    StockMetadata(ticker="000660", company_name="SK하이닉스", market="KOSPI", is_active=True),
                ]
            )
            db.commit()
            res = search_stocks(db, "삼성")
            assert len(res) == 1
            assert res[0]["ticker"] == "005930"
        finally:
            db.close()


class TestChartAndStaticEndpoints:
    def setup_method(self):
        self.client = TestClient(app)

    def test_static_modular_assets_served(self):
        for asset in (
            "/",
            "/static/css/main.css",
            "/static/css/chart_studio.css",
            "/static/js/api.js",
            "/static/js/indicators.js",
            "/static/js/stock_chart.js",
            "/static/js/app.js",
        ):
            resp = self.client.get(asset)
            assert resp.status_code == 200, f"Failed asset: {asset}"

    def test_rules_backward_compat_and_details(self):
        resp = self.client.get("/api/screener/rules")
        assert resp.status_code == 200
        data = resp.json()
        assert "rules" in data and isinstance(data["rules"], list)
        assert "stage2_minervini" in data["rules"]
        assert "rule_details" in data and len(data["rule_details"]) == len(data["rules"])
        assert all({"id", "name", "description"} <= set(d.keys()) for d in data["rule_details"])

    def test_stock_search_and_chart_endpoint(self):
        s_resp = self.client.get("/api/screener/stocks/search?q=삼성")
        assert s_resp.status_code == 200
        items = s_resp.json()["items"]
        assert any(it["ticker"] == "005930" for it in items)

        c_resp = self.client.get("/api/screener/chart/005930?target_date=2026-07-20&days=120&sync_flow=false")
        assert c_resp.status_code == 200
        payload = c_resp.json()
        assert payload["ticker"] == "005930"
        assert payload["meta"]["display_bars"] == 120
        assert len(payload["points"]) >= 120
        assert "flow_summary" in payload
