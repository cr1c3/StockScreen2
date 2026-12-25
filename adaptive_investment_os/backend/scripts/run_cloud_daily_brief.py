"""
AIOS Pattern A Cloud Daily Briefing Runner
Generates Gemini-App-ready Markdown brief, self-contained HTML report, 3-pane PNG charts,
and syncs bidirectionally with Google Drive (`AIOS_Briefings/`).
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Dict

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import DATA_DIR
from app.database import Base, SessionLocal, engine, ensure_schema_migrations
from app.models.stock import DailyOHLCV
from app.pipeline.collector import Collector
from app.services import cloud_briefing, cloud_drive_sync, decision_engine


KST = timezone(timedelta(hours=9))


def _update_recent_ohlcv(db, lookback_days: int = 10) -> int:
    from sqlalchemy import desc, func
    from app.models.stock import StockMetadata
    from app.services.chart_service import _upsert_rows

    latest = (
        db.query(DailyOHLCV.trade_date)
        .group_by(DailyOHLCV.trade_date)
        .having(func.count(DailyOHLCV.ticker) >= 500)
        .order_by(desc(DailyOHLCV.trade_date))
        .limit(1)
        .scalar()
    )
    if latest is None:
        latest = db.query(func.max(DailyOHLCV.trade_date)).scalar()
    today = datetime.now(KST).date()
    start_dt = (latest - timedelta(days=3)) if latest else (today - timedelta(days=lookback_days))
    if start_dt > today:
        return 0

    tickers = [r[0] for r in db.query(StockMetadata.ticker).filter(StockMetadata.is_active == True).all()]
    if not tickers:
        return 0
    df = Collector().fetch_ohlcv_batch(tickers, start_dt.isoformat(), today.isoformat())
    if df is None or df.empty:
        return 0
    records = df.to_dict(orient="records")
    _upsert_rows(db, DailyOHLCV, records, ["ticker", "trade_date"])
    return len(records)


def _decompress_gz(gz_path: Path, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(gz_path, "rb") as src, open(dst_path, "wb") as dst:
        shutil.copyfileobj(src, dst)


def _compress_gz(src_path: Path, gz_path: Path) -> None:
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    with open(src_path, "rb") as src, gzip.open(gz_path, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run AIOS Pattern A cloud daily briefing")
    parser.add_argument("--capital", type=float, default=100_000_000.0)
    parser.add_argument("--target-date", type=str, default=None)
    parser.add_argument("--output-dir", type=str, default=str(BACKEND_DIR / "cloud_output"))
    parser.add_argument("--sync-flow", dest="sync_flow", action="store_true", default=True)
    parser.add_argument("--no-sync-flow", dest="sync_flow", action="store_false")
    parser.add_argument("--update-market", action="store_true", default=False)
    parser.add_argument("--with-gemini", action="store_true", default=False)
    parser.add_argument("--sync-drive", action="store_true", default=False)
    parser.add_argument("--transport", choices=["api", "gdrive-cli"], default="api")
    parser.add_argument("--folder-id", type=str, default=os.getenv("GDRIVE_FOLDER_ID", ""))
    parser.add_argument("--pull-db", action="store_true", default=False)
    parser.add_argument("--push-db", action="store_true", default=False)
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    charts_dir = out_dir / "charts"
    out_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)

    db_path = Path(DATA_DIR) / "stock_data_v6.db"
    transport = None
    folders: Dict[str, str] = {}

    if args.sync_drive:
        transport = cloud_drive_sync.create_transport(args.transport)
        folders = cloud_drive_sync.ensure_aios_folder_tree(transport, root_folder_id=args.folder_id or None)

    if args.sync_drive and args.pull_db and transport and folders:
        remote_db_id = transport.find_child("stock_data_v6.db.gz", parent_id=folders["state"])
        if remote_db_id:
            gz_tmp = out_dir / "stock_data_v6.db.gz"
            transport.download_file(remote_db_id, gz_tmp)
            _decompress_gz(gz_tmp, db_path)

    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations(engine)

    t_date = datetime.strptime(args.target_date, "%Y-%m-%d").date() if args.target_date else None
    portfolio_csv_local = out_dir / "AIOS_PORTFOLIO.csv"
    portfolio_sync_res = {"status": "skipped"}

    db = SessionLocal()
    try:
        # 1. Pull AIOS_PORTFOLIO.csv from Google Drive (or initialize template)
        if args.sync_drive and transport and folders:
            pf_id = transport.find_child("AIOS_PORTFOLIO.csv", parent_id=folders["root"])
            if pf_id:
                transport.download_file(pf_id, portfolio_csv_local)
            else:
                cloud_briefing.write_default_portfolio_csv(portfolio_csv_local)
                transport.upsert_file(portfolio_csv_local, folders["root"], "AIOS_PORTFOLIO.csv", mime_type="text/csv")
        elif not portfolio_csv_local.exists():
            cloud_briefing.write_default_portfolio_csv(portfolio_csv_local)

        portfolio_sync_res = cloud_briefing.sync_portfolio_csv_to_db(db, portfolio_csv_local, total_capital=args.capital)

        # 2. Optional market delta & feature refresh
        ohlcv_rows_upserted = None
        feature_refresh_res = {"status": "skipped"}
        if args.update_market:
            ohlcv_rows_upserted = _update_recent_ohlcv(db, lookback_days=10)
            feature_refresh_res = decision_engine.refresh_missing_features(db, max_days=120)
            print(
                f"🔄 [Market Refresh] ohlcv_upserted={ohlcv_rows_upserted} feature_refresh={json.dumps(feature_refresh_res, ensure_ascii=False)}",
                file=sys.stderr,
            )

        # 3. Compute daily decision brief
        brief = decision_engine.get_daily_decision_brief(
            db=db,
            capital=args.capital,
            target_date=t_date,
            sync_flow=args.sync_flow,
        )
        eff_date_str = brief["effective_date"]
        eff_date = date.fromisoformat(eff_date_str)

        # 4. Render 3-pane PNG charts for recommended (or top 3 watchlist) tickers
        chart_png_map: Dict[str, Path] = {}
        targets = brief["recommendations"][:5] if brief["recommendations"] else brief["watchlist_top"][:3]
        for item in targets:
            tkr = item["ticker"]
            png_path = charts_dir / f"{tkr}_{eff_date_str}.png"
            try:
                rendered = cloud_briefing.render_stock_chart_png(
                    db=db,
                    ticker=tkr,
                    out_path=png_path,
                    stop_loss=item.get("stop_loss"),
                    first_target=item.get("first_target"),
                    target_date=eff_date,
                )
                if rendered:
                    chart_png_map[tkr] = rendered
            except Exception as exc:
                print(f"⚠️ Chart render failed for {tkr}: {exc}", file=sys.stderr)

        gemini_note = cloud_briefing.generate_gemini_commentary(brief) if args.with_gemini else None

        # 5. Write Markdown & HTML reports
        brief_md_path = out_dir / "AIOS_TODAY_BRIEF.md"
        brief_md_path.write_text(cloud_briefing.render_brief_markdown(brief, gemini_note=gemini_note), encoding="utf-8")

        archive_md_path = out_dir / f"{eff_date_str}_AIOS_BRIEF.md"
        shutil.copy2(brief_md_path, archive_md_path)

        report_html_path = out_dir / "AIOS_TODAY_REPORT.html"
        report_html_path.write_text(
            cloud_briefing.render_brief_html(brief, chart_png_map=chart_png_map, gemini_note=gemini_note),
            encoding="utf-8",
        )

        # 6. Upload artifacts to Google Drive (in-place update preserves URLs)
        drive_result: Dict[str, str] = {}
        if args.sync_drive and transport and folders:
            brief_id = transport.upsert_file(brief_md_path, folders["root"], "AIOS_TODAY_BRIEF.md", mime_type="text/markdown")
            report_id = transport.upsert_file(report_html_path, folders["root"], "AIOS_TODAY_REPORT.html", mime_type="text/html")
            transport.upsert_file(archive_md_path, folders["archive"], f"{eff_date_str}_AIOS_BRIEF.md", mime_type="text/markdown")
            for tkr, png_path in chart_png_map.items():
                transport.upsert_file(png_path, folders["charts"], png_path.name, mime_type="image/png")

            drive_result = {
                "folder_id": folders["root"],
                "folder_url": transport.get_url(folders["root"]),
                "brief_file_id": brief_id,
                "brief_url": transport.get_url(brief_id),
                "report_file_id": report_id,
                "report_url": transport.get_url(report_id),
            }

        if args.sync_drive and args.push_db and transport and folders and db_path.exists():
            gz_out = out_dir / "stock_data_v6.db.gz"
            _compress_gz(db_path, gz_out)
            db_file_id = transport.upsert_file(gz_out, folders["state"], "stock_data_v6.db.gz", mime_type="application/gzip")
            drive_result["db_file_id"] = db_file_id

        summary = {
            "effective_date": eff_date_str,
            "regime": brief["market_signal"]["regime"],
            "health_score": brief["market_signal"]["health_score"],
            "recommended_count": len(brief["recommendations"]),
            "alerts_count": len(brief["portfolio"]["alerts"]),
            "charts_rendered": len(chart_png_map),
            "portfolio_sync": portfolio_sync_res,
            "ohlcv_rows_upserted": ohlcv_rows_upserted,
            "feature_refresh": feature_refresh_res,
            "gemini_used": bool(gemini_note),
            "drive": drive_result,
            "local_brief_md": str(brief_md_path),
            "local_report_html": str(report_html_path),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
