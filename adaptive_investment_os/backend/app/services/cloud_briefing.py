"""
Cloud Daily Briefing Service (Pattern A: GitHub Actions + Google Drive + Gemini App)
- Bidirectional AIOS_PORTFOLIO.csv replay into PortfolioState / TradeJournal
- Dark-theme headless matplotlib 3-pane stock chart PNG rendering
- Gemini-app-friendly Markdown briefing (AIOS_TODAY_BRIEF.md)
- Self-contained mobile-ready HTML report (AIOS_TODAY_REPORT.html) with embedded charts
- Optional Gemini API executive commentary (GEMINI_API_KEY)
"""
import base64
import csv
from datetime import date, datetime, timedelta, timezone
import html
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.portfolio import PortfolioState, TradeJournal
from app.services import chart_service, portfolio_tracker

KST = timezone(timedelta(hours=9))

PORTFOLIO_CSV_HEADERS = [
    "ticker",
    "company_name",
    "action",
    "quantity",
    "price",
    "stop_loss",
    "date",
    "notes",
]


def write_default_portfolio_csv(csv_path: Path) -> Path:
    """Writes a UTF-8-BOM template CSV editable directly in Google Sheets / Drive."""
    csv_path = Path(csv_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# AIOS 보유 종목 및 매매 기록 (모바일 Google Sheets / Drive에서 수정 가능)",
        "# action 값: BUY | PARTIAL_EXIT | CLOSE",
        "# 주석(#)으로 시작하는 줄과 빈 줄은 자동 무시됩니다.",
        "# 예시: 005930,삼성전자,BUY,100,72000,67500,2026-12-19,첫 진입",
        ",".join(PORTFOLIO_CSV_HEADERS),
    ]
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return csv_path


def _parse_row_date(val: str) -> date:
    s = (val or "").strip()
    if not s:
        return datetime.now(KST).date()
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return datetime.now(KST).date()


def sync_portfolio_csv_to_db(
    db: Session,
    csv_path: Path,
    total_capital: float = 100_000_000.0,
) -> Dict[str, Any]:
    """
    Deterministically replays AIOS_PORTFOLIO.csv rows into PortfolioState & TradeJournal.
    If the CSV does not exist or contains only header/comments (0 data rows),
    existing DB rows are preserved untouched.
    """
    path = Path(csv_path)
    if not path.exists():
        return {"status": "missing", "applied_rows": 0, "skipped_rows": 0, "errors": []}

    raw_text = path.read_text(encoding="utf-8-sig")
    data_lines = [
        line for line in raw_text.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(data_lines) <= 1:
        return {"status": "empty_template", "applied_rows": 0, "skipped_rows": 0, "errors": []}

    reader = csv.DictReader(data_lines)
    rows: List[Dict[str, str]] = []
    for row in reader:
        norm_row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        if not norm_row.get("ticker") or not norm_row.get("action"):
            continue
        rows.append(norm_row)

    if not rows:
        return {"status": "no_valid_rows", "applied_rows": 0, "skipped_rows": 0, "errors": []}

    # Replay deterministically in chronological order
    action_rank = {"BUY": 0, "PARTIAL_EXIT": 1, "CLOSE": 2}
    parsed_rows = []
    for idx, r in enumerate(rows):
        d = _parse_row_date(r.get("date", ""))
        act = r.get("action", "").upper()
        parsed_rows.append((d, action_rank.get(act, 9), idx, r))
    parsed_rows.sort(key=lambda item: (item[0], item[1], item[2]))

    # Clear tables only after confirming we have valid rows to replay
    db.query(PortfolioState).delete()
    db.query(TradeJournal).delete()
    db.commit()

    applied = 0
    skipped = 0
    errors: List[str] = []

    for dt, _, idx, r in parsed_rows:
        tkr = r["ticker"]
        act = r["action"].upper()
        try:
            qty = int(float(r.get("quantity") or 0))
            price = float((r.get("price") or "0").replace(",", ""))
            stop_raw = (r.get("stop_loss") or "").replace(",", "").strip()
            stop_loss = float(stop_raw) if stop_raw else round(price * 0.93, 2)
            notes = r.get("notes", "")

            if act == "BUY":
                if qty <= 0 or price <= 0:
                    skipped += 1
                    continue
                if stop_loss <= 0 or stop_loss >= price:
                    stop_loss = round(price * 0.93, 2)
                portfolio_tracker.record_buy(
                    db=db,
                    ticker=tkr,
                    quantity=qty,
                    entry_price=price,
                    stop_loss=stop_loss,
                    entry_date=dt,
                    total_capital=total_capital,
                )
                applied += 1
            elif act == "PARTIAL_EXIT":
                if price <= 0:
                    skipped += 1
                    continue
                portfolio_tracker.record_partial_exit(
                    db=db,
                    ticker=tkr,
                    exit_price=price,
                    exit_date=dt,
                    total_capital=total_capital,
                    notes=notes,
                )
                applied += 1
            elif act == "CLOSE":
                if price <= 0:
                    skipped += 1
                    continue
                portfolio_tracker.close_position(
                    db=db,
                    ticker=tkr,
                    exit_price=price,
                    exit_date=dt,
                    total_capital=total_capital,
                    reason=notes,
                )
                applied += 1
            else:
                skipped += 1
                errors.append(f"row {idx + 1}: unknown action '{act}'")
        except Exception as exc:
            skipped += 1
            errors.append(f"row {idx + 1} ({tkr} {act}): {exc}")

    return {"status": "synced", "applied_rows": applied, "skipped_rows": skipped, "errors": errors}


def _select_korean_font() -> str:
    try:
        from matplotlib import font_manager

        available = {f.name for f in font_manager.fontManager.ttflist}
        for candidate in ("AppleGothic", "NanumGothic", "Malgun Gothic", "Noto Sans CJK KR", "Noto Sans KR"):
            if candidate in available:
                return candidate
    except Exception:
        pass
    return "DejaVu Sans"


def render_stock_chart_png(
    db: Session,
    ticker: str,
    out_path: Path,
    stop_loss: Optional[float] = None,
    first_target: Optional[float] = None,
    target_date: Optional[date] = None,
    display_bars: int = 90,
) -> Optional[Path]:
    """Renders a dark-theme 3-pane (Price+MAs / Volume / Investor Flow) PNG for mobile & Drive."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    payload = chart_service.get_stock_chart_payload(
        db=db,
        ticker=ticker,
        target_date=target_date,
        days=max(display_bars, 90),
        sync_flow=False,
    )
    pts = payload["points"][payload["display_start_index"] :][-display_bars:]
    if not pts:
        return None

    font_name = _select_korean_font()
    plt.rcParams["font.family"] = font_name
    plt.rcParams["axes.unicode_minus"] = False

    x = list(range(len(pts)))
    dates = [p["date"][5:] for p in pts]
    highs = [p["high"] for p in pts]
    lows = [p["low"] for p in pts]
    closes = [p["close"] for p in pts]
    opens = [p["open"] for p in pts]
    vols = [p["volume"] / 1e3 for p in pts]
    f_eok = [p["foreign_value"] / 1e8 for p in pts]
    i_eok = [p["institution_value"] / 1e8 for p in pts]

    cum_major = []
    acc = 0.0
    for fv, iv in zip(f_eok, i_eok):
        acc += fv + iv
        cum_major.append(acc)

    meta = payload["meta"]
    title = f"{meta['company_name']} ({meta['ticker']})  |  {meta['latest_date']}  {meta['latest_close']:,.0f}"

    fig, (ax1, ax2, ax3) = plt.subplots(
        3,
        1,
        figsize=(10.5, 6.8),
        sharex=True,
        gridspec_kw={"height_ratios": [3.0, 1.0, 1.35], "hspace": 0.12},
    )
    fig.patch.set_facecolor("#0b1120")
    for ax in (ax1, ax2, ax3):
        ax.set_facecolor("#111827")
        ax.grid(True, color="#1f2937", linewidth=0.6, alpha=0.8)
        ax.tick_params(colors="#94a3b8", labelsize=8)
        for spine in ax.spines.values():
            spine.set_color("#334155")

    # Pane 1: Price range + close + MAs
    ax1.fill_between(x, lows, highs, color="#334155", alpha=0.45, linewidth=0)
    bar_colors = ["#ef4444" if c >= o else "#3b82f6" for o, c in zip(opens, closes)]
    ax1.vlines(x, lows, highs, color=bar_colors, linewidth=1.0, alpha=0.85)
    ax1.plot(x, closes, color="#f8fafc", linewidth=1.4, label="Close")
    for key, color, label in (
        ("ma5", "#f59e0b", "MA5"),
        ("ma20", "#ef4444", "MA20"),
        ("ma60", "#10b981", "MA60"),
        ("ma120", "#a855f7", "MA120"),
    ):
        vals = [p.get(key) for p in pts]
        if any(v is not None for v in vals):
            plot_vals = [float(v) if v is not None else float("nan") for v in vals]
            ax1.plot(x, plot_vals, color=color, linewidth=1.1, label=label)

    if stop_loss and stop_loss > 0:
        ax1.axhline(stop_loss, color="#f87171", linestyle="--", linewidth=1.1, label=f"SL {stop_loss:,.0f}")
    if first_target and first_target > 0:
        ax1.axhline(first_target, color="#34d399", linestyle="--", linewidth=1.1, label=f"TP1 {first_target:,.0f}")

    ax1.set_title(title, color="#f8fafc", fontsize=12, fontweight="bold", pad=10)
    ax1.legend(loc="upper left", fontsize=7.5, ncol=4, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    # Pane 2: Volume
    ax2.bar(x, vols, color=bar_colors, alpha=0.75, width=0.7)
    ax2.set_ylabel("Vol(K)", color="#94a3b8", fontsize=8)

    # Pane 3: Investor Flow (억원) + cumulative major line
    ax3.bar(x, f_eok, color="#f43f5e", alpha=0.7, width=0.45, label="Foreign(Eok)")
    ax3.bar([i + 0.35 for i in x], i_eok, color="#fbbf24", alpha=0.7, width=0.45, label="Inst(Eok)")
    ax3.axhline(0, color="#475569", linewidth=0.7)
    ax3.set_ylabel("Flow(Eok)", color="#94a3b8", fontsize=8)
    ax3_r = ax3.twinx()
    ax3_r.plot(x, cum_major, color="#c084fc", linewidth=1.3, label="Cum Major")
    ax3_r.tick_params(colors="#c084fc", labelsize=7.5)
    for spine in ax3_r.spines.values():
        spine.set_color("#334155")
    ax3.legend(loc="upper left", fontsize=7.5, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    step = max(1, len(dates) // 9)
    ticks = list(range(0, len(dates), step))
    ax3.set_xticks(ticks)
    ax3.set_xticklabels([dates[i] for i in ticks], rotation=0, fontsize=8, color="#94a3b8")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.08, right=0.92, top=0.92, bottom=0.08)
    fig.savefig(out_path, dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path


def generate_gemini_commentary(brief: Dict[str, Any]) -> Optional[str]:
    """Generates an optional 3-bullet executive risk note using GEMINI_API_KEY."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        sig = brief.get("market_signal", {})
        recs = [
            {
                "ticker": r["ticker"],
                "name": r["company_name"],
                "grade": r["grade"],
                "score": r["scores"]["total"],
                "reasons": r["reasons"],
                "caution": r["caution"],
            }
            for r in brief.get("recommendations", [])
        ]
        alerts = [a["message"] for a in (brief.get("portfolio", {}).get("alerts") or [])][:5]
        prompt = (
            "아래 주식 스윙 브리핑 데이터만을 근거로 한국어 3줄 핵심 실행 코멘트를 작성하라. "
            "없는 숫자를 만들지 말고 간결하게 위험 관리 중심으로 답하라.\n"
            f"기준일: {brief.get('effective_date')}\n"
            f"시장 국면: {sig.get('regime')} ({sig.get('health_score')}점) / {sig.get('label')}\n"
            f"보유 경고: {alerts}\n"
            f"추천 종목: {recs}\n"
        )
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        text = getattr(resp, "text", None)
        return text.strip() if text else None
    except Exception:
        return None


def _fmt_num(val: Any) -> str:
    try:
        return f"{int(round(float(val))):,}"
    except Exception:
        return "-"


def render_brief_markdown(brief: Dict[str, Any], gemini_note: Optional[str] = None) -> str:
    sig = brief.get("market_signal", {})
    fresh = brief.get("freshness", {})
    fs = brief.get("funnel_summary", {})
    pf = brief.get("portfolio", {})
    recs = brief.get("recommendations", [])
    watch = brief.get("watchlist_top", [])
    alerts = pf.get("alerts", [])
    positions = pf.get("positions", [])
    breadth = sig.get("market_breadth", {})
    js = pf.get("journal_stats", {})

    light_emoji = {"green": "🟢", "yellow": "🟡", "orange": "🟠", "red": "🔴"}.get(sig.get("traffic_light"), "🟡")
    stale_note = (
        f"⚠️ 지연 (시세 `{fresh.get('ohlcv_latest_date')}` / 분석 `{fresh.get('feature_latest_date')}`)"
        if fresh.get("is_feature_stale")
        else f"✅ 최신 (`{brief.get('effective_date')}`)"
    )

    lines: List[str] = [
        f"# AIOS 일일 스윙 브리핑 ({brief.get('effective_date')})",
        "",
        f"- **생성 시각**: {datetime.now(KST).strftime('%Y-%m-%d %H:%M')} KST",
        f"- **데이터 상태**: {stale_note}",
        f"- **운용 자금**: {_fmt_num(brief.get('capital'))}원",
        f"- **리스크 모드**: `{sig.get('brake_mode', 'normal')}` (허용 리스크 `{sig.get('effective_risk_pct')}%`)",
        f"- **누적 청산 기록**: {js.get('total_closed', 0)}건 · 승률 {js.get('win_rate', 0)}% · 연속손절 {js.get('consecutive_losses', 0)}회",
        "",
        "---",
        "",
        "## 1. 오늘의 시장 신호등",
        "",
        f"> **{light_emoji} {sig.get('label')} — {sig.get('headline')}**",
        f"> - 국면: `{sig.get('regime')}` (건강 점수 **{sig.get('health_score')}점 / 100**)",
        f"> - Breadth: 50일선 상회 `{breadth.get('above_ma50_pct', '-')}%` · 200일선 상회 `{breadth.get('above_ma200_pct', '-')}%` · A/D `{breadth.get('ad_ratio_pct', '-')}%`",
        f"> - 운영 가이드: {sig.get('guidance')}",
        f"> - 남은 진입 슬롯: **{sig.get('open_slots_remaining', 0)} / {sig.get('max_slots', 0)}**",
    ]
    idx_trend = sig.get("index_trend") or {}
    if idx_trend.get("available"):
        idx_parts = []
        for label, key in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
            item = idx_trend.get(key)
            if item:
                idx_parts.append(
                    f"{label} `{_fmt_num(item.get('close'))}` (MA50 `{item.get('dist_ma50_pct', 0):+.1f}%` · MA200 `{item.get('dist_ma200_pct', 0):+.1f}%`)"
                )
        if idx_parts:
            lines.append(f"> - 지수 추세: {' / '.join(idx_parts)}")
    if sig.get("regime_capped") and sig.get("regime_cap_reason"):
        lines.append(f"> - 하락장 가드 적용: {sig.get('regime_cap_reason')} _(원시 `{sig.get('raw_regime')}` → `{sig.get('regime')}`)_")
    lines.extend([
        "",
        "---",
        "",
        "## 2. 내 보유 종목 경고판 & 현황",
        "",
    ])

    if alerts:
        lines.append("### 우선 확인 경고")
        for a in alerts:
            lines.append(f"- **[{a['severity']}] {a['company_name']} ({a['ticker']})**: {a['message']}")
        lines.append("")

    if positions:
        lines.append("| 종목 | 보유수량 | 평단 → 현재가 | 수익률 | 손절가 | 1차목표(+10%) | 상태 |")
        lines.append("|---|---:|---:|---:|---:|---:|---|")
        for p in positions:
            state = "절반익절 완료(리스크 0%)" if p.get("partial_taken") else f"오픈리스크 {p.get('open_risk_pct')}%"
            lines.append(
                f"| {p['company_name']} ({p['ticker']}) | {p['quantity']}주 ({p['holding_days']}일) | "
                f"{_fmt_num(p['average_price'])} → {_fmt_num(p['current_price'])} | {p['pnl_pct']:+.2f}% | "
                f"{_fmt_num(p['stop_loss'])} | {_fmt_num(p['first_target'])} | {state} |"
            )
    else:
        lines.append("- 현재 등록된 보유 종목이 없습니다. Google Drive의 `AIOS_PORTFOLIO.csv`에 매수 행을 추가하면 다음 실행부터 손절·절반익절·수급이탈 경고를 자동 생성합니다.")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 3. 오늘의 추천 TOP 액션")
    lines.append("")
    v = fs.get("vetoed", {})
    lines.append(
        f"_깔때기 요약: 전 종목 {fs.get('universe_count', 0)} → 제외(유동성 {v.get('low_liquidity', 0)} · 추세미달 {v.get('weak_trend', 0)} · 과열 {v.get('overheat_disparity', 0) + v.get('overheat_5d_spike', 0)}) → 정밀평가 {fs.get('stage2_evaluated', 0)} → 최종 추천 **{fs.get('recommended_count', 0)}건**_"
    )
    lines.append("")

    if recs:
        lines.append("| 등급 | 종목 | 종합점수 | 매수상한(+5%) | 손절가 | 1차절반익절(+10%) | 추천 주수(금액) |")
        lines.append("|---|---|---:|---:|---:|---:|---:|")
        for r in recs:
            lines.append(
                f"| **{r['grade']}** | {r['company_name']} ({r['ticker']}) | {r['scores']['total']} | "
                f"{_fmt_num(r['max_entry_price'])}원 | {_fmt_num(r['stop_loss'])}원 (-{r['stop_loss_pct']}%) | "
                f"{_fmt_num(r['first_target'])}원 | {r['shares']:,}주 ({_fmt_num(r['position_value'])}원) |"
            )
        lines.append("")
        for r in recs:
            tags = []
            if r.get("is_scout"):
                tags.append("스카우트")
            if r.get("retail_crowding"):
                tags.append("개인쏠림")
            if r.get("flow_unverified"):
                tags.append("수급미확인")
            tag_str = f" [{' · '.join(tags)}]" if tags else ""
            lines.append(f"### [{r['grade']}등급] {r['company_name']} ({r['ticker']}){tag_str} — {r['sector']}")
            for reason in r.get("reasons", []):
                lines.append(f"- {reason}")
            lines.append(f"- **주의**: {r.get('caution', '')}")
            lines.append(
                f"- **실행 계획**: 익일 시가 ≤ `{_fmt_num(r['max_entry_price'])}원` 진입 / 손절 `{_fmt_num(r['stop_loss'])}원` / +10% 절반익절 `{_fmt_num(r['first_target'])}원` 후 본절(+0.5%) 스탑 & 10일선 이탈 시 청산"
            )
            lines.append("")
    else:
        lines.append(f"> **오늘은 신규 매수 추천이 없습니다 ({sig.get('regime')}).** 기준에 미달하는 억지 매수를 피하고 현금을 보존하세요.")
        lines.append("")
        if watch:
            lines.append("### 참고: 정밀 평가 상위 관찰 후보 (관심 목록용)")
            lines.append("| 순위 | 종목 | 업종 | 등급 | 종합 | RS | 수급(5일) | 주의 |")
            lines.append("|---:|---|---|---|---:|---:|---:|---|")
            for idx, w in enumerate(watch[:5], start=1):
                flow_lbl = "미확인" if w.get("flow_unverified") else f"{w.get('major_net_5d_eok', 0):+.1f}억"
                lines.append(
                    f"| {idx} | {w['company_name']} ({w['ticker']}) | {w['sector']} | {w['grade']} | "
                    f"{w['scores']['total']} | {w['rs_score']} | {flow_lbl} | {'개인쏠림' if w.get('retail_crowding') else '-'} |"
                )
            lines.append("")

    next_section = 4
    if gemini_note:
        lines.extend(["---", "", f"## {next_section}. Gemini AI 보조 코멘트", "", gemini_note, ""])
        next_section += 1

    target_items = recs[:3] if recs else watch[:2]
    check_targets = (
        ", ".join(f"{it['company_name']}({it['ticker']})" for it in target_items)
        if target_items
        else "상위 관찰 후보"
    )

    lines.extend([
        "---",
        "",
        f"## {next_section}. 제미나이 앱에서 바로 물어볼 질문",
        "",
        "1. `구글 드라이브의 AIOS_TODAY_BRIEF.md를 읽고 오늘 내가 실행해야 할 행동만 3줄로 정리해줘.`",
        f"2. `{check_targets}의 최신 뉴스·실적의 질·일회성 이익(충당금 환입·자산 매각)·유상증자·CB/BW·영업현금흐름 리스크를 웹과 공시에서 확인해 요약해줘.`",
        "3. `내 보유 종목 경고판에서 가장 먼저 대응해야 할 종목과 체크포인트를 알려줘.`",
        "",
    ])
    return "\n".join(lines)


def update_rolling_history_markdown(
    existing_text: str,
    eff_date_str: str,
    brief_md: str,
    max_entries: int = 30,
) -> str:
    """Maintains a single rolling Markdown history file capped at the latest `max_entries` trading days."""
    header = f"# AIOS 일일 브리핑 히스토리 (최근 {max_entries}거래일)"
    entries: Dict[str, str] = {}
    if existing_text:
        pattern = re.compile(
            r"<!-- AIOS_ENTRY_START:(\d{4}-\d{2}-\d{2}) -->\s*(.*?)\s*<!-- AIOS_ENTRY_END:\1 -->",
            re.DOTALL,
        )
        for m in pattern.finditer(existing_text):
            entries[m.group(1)] = m.group(2).strip()

    entries[str(eff_date_str)] = (brief_md or "").strip()
    sorted_dates = sorted(entries.keys(), reverse=True)[:max_entries]

    blocks = [header, ""]
    for d in sorted_dates:
        blocks.append(f"<!-- AIOS_ENTRY_START:{d} -->")
        blocks.append(entries[d])
        blocks.append(f"<!-- AIOS_ENTRY_END:{d} -->")
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def render_brief_html(
    brief: Dict[str, Any],
    chart_png_map: Optional[Dict[str, Path]] = None,
    gemini_note: Optional[str] = None,
) -> str:
    sig = brief.get("market_signal", {})
    pf = brief.get("portfolio", {})
    recs = brief.get("recommendations", [])
    watch = brief.get("watchlist_top", [])
    chart_png_map = chart_png_map or {}

    color_map = {"green": "#10b981", "yellow": "#f59e0b", "orange": "#f97316", "red": "#ef4444"}
    accent = color_map.get(sig.get("traffic_light"), "#3b82f6")

    def _embed_img(tkr: str) -> str:
        p = chart_png_map.get(tkr)
        if not p or not Path(p).exists():
            return ""
        b64 = base64.b64encode(Path(p).read_bytes()).decode("ascii")
        return f'<img src="data:image/png;base64,{b64}" alt="{html.escape(tkr)} chart" style="width:100%;border-radius:10px;margin-top:10px;border:1px solid #334155;">'

    alert_html = "".join(
        f'<div class="alert"><b>[{html.escape(a["severity"])}] {html.escape(a["company_name"])} ({html.escape(a["ticker"])})</b> — {html.escape(a["message"])}</div>'
        for a in (pf.get("alerts") or [])
    )

    if recs:
        cards_html = "".join(
            f"""
            <div class="card">
              <div class="row">
                <div><span class="badge">{html.escape(r['grade'])}등급</span> <b>{html.escape(r['company_name'])}</b> <span class="muted">{html.escape(r['ticker'])} · {html.escape(r['sector'])}</span></div>
                <div class="score">{round(r['scores']['total'])}</div>
              </div>
              <ul>{''.join(f'<li>{html.escape(x)}</li>' for x in r.get('reasons', []))}</ul>
              <div class="caution">{html.escape(r.get('caution', ''))}</div>
              <div class="grid">
                <div><span>매수상한(+5%)</span><b>{_fmt_num(r['max_entry_price'])}원</b></div>
                <div><span>손절가(-{r['stop_loss_pct']}%)</span><b class="neg">{_fmt_num(r['stop_loss'])}원</b></div>
                <div><span>1차익절(+10%)</span><b class="pos">{_fmt_num(r['first_target'])}원</b></div>
                <div><span>추천 주수</span><b>{r['shares']:,}주</b></div>
              </div>
              {_embed_img(r['ticker'])}
            </div>"""
            for r in recs
        )
    else:
        watch_imgs = "".join(
            f'<div class="card"><b>{html.escape(w["company_name"])} ({html.escape(w["ticker"])})</b> <span class="muted">{html.escape(w["grade"])}등급 · {w["scores"]["total"]}점 · {html.escape(w["sector"])}</span>{_embed_img(w["ticker"])}</div>'
            for w in watch[:3]
        )
        cards_html = f'<div class="empty">오늘은 신규 매수 추천이 없습니다 ({html.escape(sig.get("regime", ""))}). 현금 관망을 유지하세요.</div>{watch_imgs}'

    gemini_html = (
        f'<div class="section"><h3>Gemini AI 보조 코멘트</h3><p style="white-space:pre-line;line-height:1.6;">{html.escape(gemini_note)}</p></div>'
        if gemini_note
        else ""
    )
    idx_trend = sig.get("index_trend") or {}
    idx_html = ""
    if idx_trend.get("available"):
        parts = []
        for label, key in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
            item = idx_trend.get(key)
            if item:
                parts.append(f"{label} {_fmt_num(item.get('close'))} (MA200 {item.get('dist_ma200_pct', 0):+.1f}%)")
        if parts:
            idx_html = f'<div class="muted" style="margin-top:4px;">지수 추세: {html.escape(" · ".join(parts))}</div>'
    cap_html = (
        f'<div class="caution" style="margin-top:8px;">하락장 가드 적용: {html.escape(str(sig.get("regime_cap_reason")))}</div>'
        if sig.get("regime_capped") and sig.get("regime_cap_reason")
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AIOS 일일 브리핑 ({html.escape(str(brief.get('effective_date')))})</title>
<style>
  body {{ margin:0; padding:16px; font-family:-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic',sans-serif; background:#0b1120; color:#f1f5f9; }}
  .wrap {{ max-width:900px; margin:0 auto; display:flex; flex-direction:column; gap:14px; }}
  .hero {{ background:#111827; border:1px solid {accent}; border-left:6px solid {accent}; border-radius:14px; padding:16px; }}
  .section, .card {{ background:#111827; border:1px solid #1f2937; border-radius:14px; padding:14px; margin-bottom:10px; }}
  .row {{ display:flex; justify-content:space-between; align-items:center; gap:8px; }}
  .badge {{ background:{accent}33; color:{accent}; border:1px solid {accent}; padding:2px 8px; border-radius:6px; font-weight:700; font-size:12px; }}
  .score {{ font-size:20px; font-weight:800; color:#fff; }}
  .muted {{ color:#94a3b8; font-size:12px; }}
  .grid {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:8px; }}
  .grid > div {{ background:#0f172a; padding:8px; border-radius:8px; font-size:12px; }}
  .grid span {{ display:block; color:#94a3b8; font-size:11px; }}
  .caution {{ background:#78350f44; color:#fde68a; border:1px solid #d9770666; padding:7px 9px; border-radius:8px; font-size:12px; margin-top:6px; }}
  .alert {{ background:#7f1d1d44; border-left:3px solid #ef4444; padding:8px 10px; border-radius:6px; margin-bottom:6px; font-size:13px; }}
  .empty {{ padding:18px; text-align:center; background:#0f172a; border-radius:10px; color:#cbd5e1; margin-bottom:10px; }}
  .pos {{ color:#34d399; }} .neg {{ color:#f87171; }}
  ul {{ margin:8px 0; padding-left:18px; line-height:1.5; font-size:13px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <div class="muted">AIOS v6.0 · 기준일 {html.escape(str(brief.get('effective_date')))} · 리스크 모드 {html.escape(str(sig.get('brake_mode')))} ({sig.get('effective_risk_pct')}%)</div>
    <h2 style="margin:6px 0;color:{accent};">{html.escape(str(sig.get('label')))} — {html.escape(str(sig.get('headline')))}</h2>
    <div class="muted">건강 점수 {sig.get('health_score')}점 · 국면 {html.escape(str(sig.get('regime')))} · 남은 슬롯 {sig.get('open_slots_remaining')}/{sig.get('max_slots')} · {html.escape(str(sig.get('guidance')))}</div>
    {idx_html}
    {cap_html}
  </div>
  {f'<div class="section"><h3>보유 종목 경고</h3>{alert_html}</div>' if alert_html else ''}
  <div class="section"><h3>오늘의 추천 TOP 액션</h3>{cards_html}</div>
  {gemini_html}
</div>
</body>
</html>"""
