from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.portfolio import PortfolioState, TradeJournal
from app.models.stock import DailyOHLCV, InvestorFlow, StockMetadata
from app.services import cloud_briefing, cloud_drive_sync


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


class TestCloudBriefing:
    def test_portfolio_csv_replay_and_empty_template_safety(self, tmp_path: Path):
        db = _make_memory_db()
        try:
            db.add(StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", sector="반도체", is_active=True))
            db.commit()

            tpl = tmp_path / "empty.csv"
            cloud_briefing.write_default_portfolio_csv(tpl)
            res_empty = cloud_briefing.sync_portfolio_csv_to_db(db, tpl, total_capital=100_000_000.0)
            assert res_empty["status"] == "empty_template"
            assert res_empty["applied_rows"] == 0

            csv_file = tmp_path / "AIOS_PORTFOLIO.csv"
            csv_file.write_text(
                "\n".join([
                    "# comment line",
                    "ticker,company_name,action,quantity,price,stop_loss,date,notes",
                    "",
                    "5930,삼성전자,BUY,100,70000,65800,2026-07-01,첫진입",
                    "005930,삼성전자,PARTIAL_EXIT,50,77000,,2026-07-10,절반익절",
                    "005930,삼성전자,CLOSE,50,76000,,2026-07-15,MA10이탈",
                ]) + "\n",
                encoding="utf-8-sig",
            )
            res = cloud_briefing.sync_portfolio_csv_to_db(db, csv_file, total_capital=100_000_000.0)
            assert res["status"] == "synced"
            assert res["applied_rows"] == 3
            assert res["skipped_rows"] == 0
            assert db.query(PortfolioState).count() == 0
            assert db.query(TradeJournal).count() == 2

            # Replaying again is idempotent (same 2 journal records, no duplicates)
            res2 = cloud_briefing.sync_portfolio_csv_to_db(db, csv_file, total_capital=100_000_000.0)
            assert res2["applied_rows"] == 3
            assert db.query(TradeJournal).count() == 2
        finally:
            db.close()

    def test_render_markdown_html_and_png(self, tmp_path: Path):
        db = _make_memory_db()
        try:
            db.add(StockMetadata(ticker="005930", company_name="삼성전자", market="KOSPI", sector="반도체", is_active=True))
            start = date(2026, 4, 1)
            for i in range(95):
                d = start + timedelta(days=i)
                close = 70000 + i * 120
                db.add(
                    DailyOHLCV(
                        ticker="005930",
                        trade_date=d,
                        open=close - 150,
                        high=close + 400,
                        low=close - 350,
                        close=close,
                        volume=1_000_000 + i * 5000,
                        value=close * 1_000_000,
                    )
                )
                db.add(
                    InvestorFlow(
                        ticker="005930",
                        trade_date=d,
                        institution_buy=5000 if i % 2 == 0 else -2000,
                        foreign_buy=8000,
                        individual_buy=-10000,
                        foreign_hold_ratio=51.0 + i * 0.01,
                    )
                )
            db.commit()

            png_path = tmp_path / "005930.png"
            out = cloud_briefing.render_stock_chart_png(
                db=db,
                ticker="005930",
                out_path=png_path,
                stop_loss=76000.0,
                first_target=88000.0,
            )
            assert out is not None and png_path.exists() and png_path.stat().st_size > 10_000

            sample_brief = {
                "effective_date": "2026-07-20",
                "capital": 100_000_000.0,
                "freshness": {"ohlcv_latest_date": "2026-07-20", "feature_latest_date": "2026-07-20", "is_feature_stale": False},
                "market_signal": {
                    "regime": "Constructive",
                    "health_score": 58.2,
                    "traffic_light": "green",
                    "label": "선별 매수",
                    "headline": "건전한 추세 구간",
                    "guidance": "최대 4종목 · 비중 20%",
                    "max_slots": 4,
                    "open_slots_remaining": 4,
                    "effective_risk_pct": 1.5,
                    "brake_mode": "normal",
                    "market_breadth": {"above_ma50_pct": 52.0, "above_ma200_pct": 48.0, "ad_ratio_pct": 55.0},
                },
                "funnel_summary": {"universe_count": 2600, "vetoed": {}, "stage2_evaluated": 40, "recommended_count": 1},
                "portfolio": {"alerts": [], "positions": [], "journal_stats": {"total_closed": 0, "win_rate": 0, "consecutive_losses": 0}},
                "recommendations": [
                    {
                        "ticker": "005930",
                        "company_name": "삼성전자",
                        "sector": "반도체",
                        "grade": "S",
                        "scores": {"total": 84.5},
                        "reasons": ["추세 강함", "쌍끌이 7일", "이격 양호"],
                        "caution": "익일 시가 +5% 초과 금지",
                        "max_entry_price": 84000.0,
                        "stop_loss": 75200.0,
                        "stop_loss_pct": 6.0,
                        "first_target": 88000.0,
                        "shares": 250,
                        "position_value": 20_000_000.0,
                        "flow_unverified": False,
                        "retail_crowding": False,
                        "is_scout": False,
                    }
                ],
                "watchlist_top": [],
            }

            md = cloud_briefing.render_brief_markdown(sample_brief, gemini_note="테스트 코멘트")
            assert "AIOS 일일 스윙 브리핑" in md
            assert "삼성전자 (005930)" in md
            assert "## 4. Gemini AI 보조 코멘트" in md
            assert "## 5. 제미나이 앱에서 바로 물어볼 질문" in md
            assert "삼성전자(005930)" in md
            assert "일회성 이익" in md
            assert "CB/BW" in md
            assert "테스트 코멘트" in md

            md_no_gemini = cloud_briefing.render_brief_markdown(sample_brief, gemini_note=None)
            assert "## 4. 제미나이 앱에서 바로 물어볼 질문" in md_no_gemini
            assert "## 5." not in md_no_gemini

            fixed_utc = datetime(2026, 12, 25, 9, 51, tzinfo=timezone.utc)
            with patch("app.services.cloud_briefing.datetime") as mock_dt:
                mock_dt.now.side_effect = lambda tz=None: fixed_utc.astimezone(tz) if tz else fixed_utc.replace(tzinfo=None)
                md_kst = cloud_briefing.render_brief_markdown(sample_brief, gemini_note=None)
            assert "2026-12-25 18:51 KST" in md_kst

            sample_brief["market_signal"]["raw_regime"] = "Constructive"
            sample_brief["market_signal"]["regime"] = "Risk Off"
            sample_brief["market_signal"]["regime_capped"] = True
            sample_brief["market_signal"]["regime_cap_reason"] = "하락장 경보 테스트"
            sample_brief["market_signal"]["index_trend"] = {
                "available": True,
                "score": 18.0,
                "kospi": {"close": 5246.43, "dist_ma50_pct": -1.0, "dist_ma200_pct": -19.1},
                "kosdaq": {"close": 737.23, "dist_ma50_pct": 2.8, "dist_ma200_pct": -18.3},
            }
            md_cap = cloud_briefing.render_brief_markdown(sample_brief, gemini_note=None)
            assert "KOSPI" in md_cap and "-19.1%" in md_cap
            assert "KOSDAQ" in md_cap and "-18.3%" in md_cap
            assert "하락장 가드 적용" in md_cap

            html_doc = cloud_briefing.render_brief_html(sample_brief, chart_png_map={"005930": png_path}, gemini_note="테스트 코멘트")
            assert "data:image/png;base64," in html_doc
            assert "삼성전자" in html_doc
        finally:
            db.close()

    def test_gdrive_cli_transport_updates_in_place_when_file_exists(self, tmp_path: Path):
        sample_file = tmp_path / "AIOS_TODAY_BRIEF.md"
        sample_file.write_text("# test", encoding="utf-8")

        tr = cloud_drive_sync.GDriveCLITransport()
        calls = []

        def fake_run(cmd, capture_output, text, check):
            calls.append(cmd)
            m = Mock()
            m.returncode = 0
            m.stderr = ""
            if "search" in cmd:
                m.stdout = json.dumps([{"id": "EXISTING_ID_123", "name": "AIOS_TODAY_BRIEF.md"}])
            else:
                m.stdout = json.dumps({"id": "EXISTING_ID_123"})
            return m

        with patch("app.services.cloud_drive_sync.subprocess.run", side_effect=fake_run):
            file_id = tr.upsert_file(sample_file, "PARENT_FOLDER", "AIOS_TODAY_BRIEF.md", mime_type="text/markdown")

        assert file_id == "EXISTING_ID_123"
        assert any("update" in c and "EXISTING_ID_123" in c for c in calls)
        assert not any("upload" in c for c in calls)

    def test_rolling_history_markdown_dedup_order_and_cap(self):
        hist = ""
        hist = cloud_briefing.update_rolling_history_markdown(hist, "2026-12-18", "# Brief 18", max_entries=3)
        hist = cloud_briefing.update_rolling_history_markdown(hist, "2026-12-22", "# Brief 22", max_entries=3)
        hist = cloud_briefing.update_rolling_history_markdown(hist, "2026-12-19", "# Brief 19", max_entries=3)
        # Update existing date in place (deduplicate)
        hist = cloud_briefing.update_rolling_history_markdown(hist, "2026-12-22", "# Brief 22 UPDATED", max_entries=3)
        # Add 4th date -> oldest (2026-12-18) dropped
        hist = cloud_briefing.update_rolling_history_markdown(hist, "2026-12-24", "# Brief 24", max_entries=3)

        assert "AIOS_ENTRY_START:2026-12-24" in hist
        assert "AIOS_ENTRY_START:2026-12-22" in hist
        assert "AIOS_ENTRY_START:2026-12-19" in hist
        assert "AIOS_ENTRY_START:2026-12-18" not in hist
        assert hist.count("AIOS_ENTRY_START:2026-12-22") == 1
        assert "# Brief 22 UPDATED" in hist
        # Descending order
        assert hist.index("2026-12-24") < hist.index("2026-12-22") < hist.index("2026-12-19")

    def test_is_storage_quota_error(self):
        assert cloud_drive_sync.is_storage_quota_error(RuntimeError("reason: storageQuotaExceeded")) is True
        assert cloud_drive_sync.is_storage_quota_error(RuntimeError("Service Accounts do not have storage quota")) is True
        assert cloud_drive_sync.is_storage_quota_error(RuntimeError("404 Not Found")) is False
