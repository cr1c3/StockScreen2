/**
 * AIOS v1.3 "오늘의 행동" (5-Minute Daily Action UI)
 * - Simple 3-block front-end: Traffic Light -> Portfolio Alerts -> Top 3-5 Action Cards
 * - Full multi-factor scoring, Veto gates, Drawdown Brake, and Walk-Forward live in backend/Rust.
 */
(function (global) {
  "use strict";

  const CAPITAL_STORAGE_KEY = "aios_decision_capital_krw_v1";
  const API_BASE = (global.AIOSApi && global.AIOSApi.API_BASE) || "";
  const esc = (global.AIOSApi && global.AIOSApi.escapeHtml) || ((v) => String(v ?? ""));

  let initialized = false;
  let lastBrief = null;

  function loadCapital() {
    try {
      const raw = global.localStorage && global.localStorage.getItem(CAPITAL_STORAGE_KEY);
      const val = Number(raw);
      if (Number.isFinite(val) && val >= 1000000) return Math.round(val);
    } catch (_) {}
    return 100000000;
  }

  function saveCapital(val) {
    try {
      if (global.localStorage) global.localStorage.setItem(CAPITAL_STORAGE_KEY, String(Math.round(val)));
    } catch (_) {}
  }

  function fmtNum(n) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "-";
    return Math.round(num).toLocaleString("ko-KR");
  }

  function fmtWon(n) {
    const num = Number(n);
    if (!Number.isFinite(num)) return "-";
    if (Math.abs(num) >= 1e8) return `${(num / 1e8).toFixed(2)}억`;
    if (Math.abs(num) >= 1e4) return `${Math.round(num / 1e4).toLocaleString("ko-KR")}만`;
    return `${Math.round(num).toLocaleString("ko-KR")}원`;
  }

  async function apiJson(url, options) {
    if (global.AIOSApi && typeof global.AIOSApi.fetchJson === "function") {
      return global.AIOSApi.fetchJson(url, options);
    }
    const res = await fetch(url, options);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  function buildShell(root) {
    root.innerHTML = `
      <div class="decision-shell">
        <div class="decision-topbar glass-card">
          <div class="decision-topbar-left">
            <span id="dec-freshness-badge" class="dec-pill">데이터 확인 중...</span>
            <button type="button" id="dec-refresh-feat-btn" class="btn btn-secondary dec-btn-sm" style="display:none;">피처 최신화</button>
            <span id="dec-brake-badge" class="dec-pill">리스크 모드: --</span>
          </div>
          <div class="decision-topbar-right">
            <label for="dec-capital-input" class="dec-inline-label">운용 자금(원)</label>
            <input type="number" id="dec-capital-input" class="form-control dec-capital-input" min="1000000" step="1000000" value="${loadCapital()}">
            <button type="button" id="dec-reload-btn" class="btn dec-btn-sm">🔄 오늘의 분석</button>
            <button type="button" id="dec-wf-btn" class="btn btn-secondary dec-btn-sm">🧪 성과 검증(WF)</button>
          </div>
        </div>

        <div id="dec-status-msg" class="dec-status-msg" style="display:none;"></div>

        <!-- Block 1: Traffic Light -->
        <section id="dec-signal-card" class="decision-signal glass-card">
          <div class="dec-signal-main">
            <span id="dec-signal-badge" class="dec-light dec-light-neutral">분석 대기</span>
            <div>
              <h2 id="dec-signal-headline" class="dec-signal-headline">오늘의 시장 상태를 평가하고 있습니다...</h2>
              <p id="dec-signal-guidance" class="dec-signal-guidance">장 마감 후 하루 1회 5분 확인 · 스윙(5~20거래일)</p>
            </div>
          </div>
          <div id="dec-signal-meta" class="dec-signal-meta"></div>
        </section>

        <!-- Optional Walk-Forward Verification Panel -->
        <section id="dec-wf-panel" class="glass-card dec-section" style="display:none;"></section>

        <!-- Block 2: Open Positions & Prioritized Alerts (shown before new buys) -->
        <section class="glass-card dec-section">
          <div class="dec-section-head">
            <h3>🛡️ 내 보유 종목 관리 &amp; 경고판</h3>
            <div class="dec-section-actions">
              <span id="dec-open-summary" class="dec-muted">보유 0종목</span>
              <button type="button" id="dec-toggle-manual-buy" class="btn btn-secondary dec-btn-sm">+ 수동 매수 기록</button>
            </div>
          </div>
          <form id="dec-manual-buy-form" class="dec-manual-form" style="display:none;">
            <input type="text" id="mb-ticker" class="form-control" placeholder="종목코드 (예: 005930)" required>
            <input type="number" id="mb-qty" class="form-control" placeholder="수량" min="1" required>
            <input type="number" id="mb-price" class="form-control" placeholder="매수가" min="1" step="any" required>
            <input type="number" id="mb-stop" class="form-control" placeholder="손절가" min="1" step="any" required>
            <button type="submit" class="btn dec-btn-sm">등록</button>
          </form>
          <div id="dec-alerts-box"></div>
          <div id="dec-positions-box"></div>
        </section>

        <!-- Block 3: Today's Top 3-5 Action Cards -->
        <section class="glass-card dec-section">
          <div class="dec-section-head">
            <h3>🎯 오늘의 추천 TOP 액션</h3>
            <span id="dec-funnel-badge" class="dec-muted">필터 집계 대기</span>
          </div>
          <div id="dec-cards-grid" class="dec-cards-grid"></div>
        </section>
      </div>
    `;

    const reloadBtn = document.getElementById("dec-reload-btn");
    if (reloadBtn) reloadBtn.addEventListener("click", () => loadToday(true));

    const wfBtn = document.getElementById("dec-wf-btn");
    if (wfBtn) wfBtn.addEventListener("click", () => runWalkForward());

    const refFeatBtn = document.getElementById("dec-refresh-feat-btn");
    if (refFeatBtn) refFeatBtn.addEventListener("click", () => refreshFeatures());

    const capInput = document.getElementById("dec-capital-input");
    if (capInput) {
      capInput.addEventListener("change", () => {
        const v = Number(capInput.value);
        if (Number.isFinite(v) && v >= 1000000) saveCapital(v);
      });
    }

    const toggleBuyBtn = document.getElementById("dec-toggle-manual-buy");
    const manualForm = document.getElementById("dec-manual-buy-form");
    if (toggleBuyBtn && manualForm) {
      toggleBuyBtn.addEventListener("click", () => {
        manualForm.style.display = manualForm.style.display === "none" ? "grid" : "none";
      });
      manualForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await apiJson(`${API_BASE}/api/decision/positions`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              ticker: document.getElementById("mb-ticker").value.trim(),
              quantity: Number(document.getElementById("mb-qty").value),
              entry_price: Number(document.getElementById("mb-price").value),
              stop_loss: Number(document.getElementById("mb-stop").value),
              capital: getCapital(),
            }),
          });
          manualForm.reset();
          manualForm.style.display = "none";
          showStatus("매수 포지션이 기록되었습니다.", false);
          loadToday(false);
        } catch (err) {
          showStatus(`매수 기록 실패: ${err.message}`, true);
        }
      });
    }
  }

  function getCapital() {
    const inp = document.getElementById("dec-capital-input");
    const v = Number(inp ? inp.value : loadCapital());
    return Number.isFinite(v) && v >= 1000000 ? v : 100000000;
  }

  function showStatus(msg, isErr) {
    const el = document.getElementById("dec-status-msg");
    if (!el) return;
    el.style.display = msg ? "block" : "none";
    el.className = `dec-status-msg ${isErr ? "dec-status-err" : "dec-status-ok"}`;
    el.textContent = msg || "";
  }

  function renderSignal(data) {
    const sig = data.market_signal || {};
    const f = data.freshness || {};
    const freshBadge = document.getElementById("dec-freshness-badge");
    const refBtn = document.getElementById("dec-refresh-feat-btn");
    if (freshBadge) {
      if (f.is_feature_stale) {
        freshBadge.textContent = `데이터 지연 (시세 ${f.ohlcv_latest_date} / 분석 ${f.feature_latest_date})`;
        freshBadge.className = "dec-pill dec-pill-warn";
        if (refBtn) refBtn.style.display = "inline-flex";
      } else {
        freshBadge.textContent = `기준일 ${data.effective_date} (최신)`;
        freshBadge.className = "dec-pill dec-pill-ok";
        if (refBtn) refBtn.style.display = "none";
      }
    }

    const brakeBadge = document.getElementById("dec-brake-badge");
    if (brakeBadge) {
      const m = sig.brake_mode || "normal";
      const label = m === "defensive" ? "방어 모드" : m === "caution" ? "주의 모드" : "정상 모드";
      brakeBadge.textContent = `리스크: ${label} (${sig.effective_risk_pct ?? 1.5}%)`;
      brakeBadge.className = `dec-pill ${m === "defensive" ? "dec-pill-red" : m === "caution" ? "dec-pill-warn" : "dec-pill-blue"}`;
    }

    const light = document.getElementById("dec-signal-badge");
    if (light) {
      const tl = sig.traffic_light || "yellow";
      light.className = `dec-light dec-light-${tl}`;
      light.textContent = `${sig.label || "분석"}`;
    }

    const hl = document.getElementById("dec-signal-headline");
    if (hl) hl.textContent = sig.headline || "";

    const gd = document.getElementById("dec-signal-guidance");
    if (gd) {
      let extra = "";
      const idx = sig.index_trend || {};
      if (idx.available) {
        const parts = [];
        if (idx.kospi) parts.push(`KOSPI MA200 ${idx.kospi.dist_ma200_pct > 0 ? "+" : ""}${idx.kospi.dist_ma200_pct}%`);
        if (idx.kosdaq) parts.push(`KOSDAQ MA200 ${idx.kosdaq.dist_ma200_pct > 0 ? "+" : ""}${idx.kosdaq.dist_ma200_pct}%`);
        if (parts.length) extra += ` · ${parts.join(" · ")}`;
      }
      if (sig.regime_capped && sig.regime_cap_reason) {
        extra += ` | ${sig.regime_cap_reason}`;
      }
      gd.textContent = (sig.guidance || "") + extra;
    }

    const metaEl = document.getElementById("dec-signal-meta");
    if (metaEl) {
      const b = sig.market_breadth || {};
      metaEl.innerHTML = `
        <div class="dec-meta-item"><span>건강 점수</span><strong>${esc(sig.health_score ?? "--")}점</strong></div>
        <div class="dec-meta-item"><span>국면</span><strong>${esc(sig.regime || "--")}</strong></div>
        <div class="dec-meta-item"><span>남은 슬롯</span><strong>${esc(sig.open_slots_remaining ?? 0)} / ${esc(sig.max_slots ?? 0)}</strong></div>
        <div class="dec-meta-item"><span>200일선 상회</span><strong>${esc(b.above_ma200_pct ?? "--")}%</strong></div>
      `;
    }
  }

  function renderPortfolio(portfolio) {
    const sumEl = document.getElementById("dec-open-summary");
    const alertsBox = document.getElementById("dec-alerts-box");
    const posBox = document.getElementById("dec-positions-box");
    if (!portfolio) return;

    const js = portfolio.journal_stats || {};
    if (sumEl) {
      sumEl.textContent = `보유 ${portfolio.open_count}종목 · 오픈 리스크 ${portfolio.total_open_risk_pct}% · 청산 승률 ${js.win_rate || 0}% (${js.total_closed || 0}건)`;
    }

    if (alertsBox) {
      const alerts = portfolio.alerts || [];
      if (alerts.length === 0) {
        alertsBox.innerHTML = "";
      } else {
        alertsBox.innerHTML = alerts
          .map(
            (a) => `
            <div class="dec-alert-row dec-alert-${esc(a.severity)}">
              <span class="dec-alert-tag">${esc(a.severity)}</span>
              <strong>${esc(a.company_name)} (${esc(a.ticker)})</strong>
              <span>${esc(a.message)}</span>
            </div>`
          )
          .join("");
      }
    }

    if (posBox) {
      const positions = portfolio.positions || [];
      if (positions.length === 0) {
        posBox.innerHTML = `<div class="dec-empty">현재 기록된 보유 종목이 없습니다. 아래 추천 카드에서 <strong>✅ 매수 기록</strong>을 누르면 손절·절반익절·수급이탈 알림을 자동으로 추적합니다.</div>`;
        return;
      }

      posBox.innerHTML = `
        <div class="table-responsive">
          <table class="dec-pos-table">
            <thead>
              <tr>
                <th>종목</th>
                <th>보유</th>
                <th>평단 / 현재가</th>
                <th>수익률</th>
                <th>손절가 / 1차목표</th>
                <th>상태</th>
                <th>관리</th>
              </tr>
            </thead>
            <tbody>
              ${positions
                .map(
                  (p) => `
                <tr>
                  <td><strong>${esc(p.company_name)}</strong><div class="dec-sub">${esc(p.ticker)} · ${esc(p.sector)}</div></td>
                  <td>${fmtNum(p.quantity)}주<div class="dec-sub">${p.holding_days}일째</div></td>
                  <td>${fmtNum(p.average_price)} → ${fmtNum(p.current_price)}</td>
                  <td class="${p.pnl_pct >= 0 ? "dec-pos" : "dec-neg"}"><strong>${p.pnl_pct >= 0 ? "+" : ""}${p.pnl_pct.toFixed(2)}%</strong></td>
                  <td>${fmtNum(p.stop_loss)} / ${fmtNum(p.first_target)}${p.ma10 ? `<div class="dec-sub">MA10 ${fmtNum(p.ma10)}</div>` : ""}</td>
                  <td>${p.partial_taken ? `<span class="dec-pill dec-pill-ok">절반익절 완료(리스크 0%)</span>` : `<span class="dec-pill">오픈 리스크 ${p.open_risk_pct}%</span>`}</td>
                  <td class="dec-row-actions">
                    ${!p.partial_taken ? `<button type="button" class="btn btn-secondary dec-btn-xs" data-act="partial" data-ticker="${esc(p.ticker)}" data-price="${esc(p.current_price)}">절반익절</button>` : ""}
                    <button type="button" class="btn btn-secondary dec-btn-xs" data-act="close" data-ticker="${esc(p.ticker)}" data-price="${esc(p.current_price)}">전량청산</button>
                    <button type="button" class="btn btn-secondary dec-btn-xs" data-act="chart" data-ticker="${esc(p.ticker)}" data-stop="${esc(p.stop_loss)}" data-target="${esc(p.first_target)}">차트</button>
                  </td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `;

      posBox.querySelectorAll("button[data-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const act = btn.dataset.act;
          const ticker = btn.dataset.ticker;
          const defPrice = Number(btn.dataset.price || 0);
          if (act === "chart") {
            if (typeof global.openInChartStudio === "function") {
              global.openInChartStudio(ticker, {
                stopLoss: Number(btn.dataset.stop || 0) || null,
                targetPrice: Number(btn.dataset.target || 0) || null,
              });
            }
            return;
          }
          const promptLabel = act === "partial" ? `${ticker} 절반 익절 체결가를 입력하세요:` : `${ticker} 전량 청산 체결가를 입력하세요:`;
          const raw = global.prompt(promptLabel, String(Math.round(defPrice)));
          if (!raw) return;
          const price = Number(raw);
          if (!Number.isFinite(price) || price <= 0) {
            showStatus("유효한 체결가를 입력하세요.", true);
            return;
          }
          try {
            const path = act === "partial" ? "partial-exit" : "close";
            await apiJson(`${API_BASE}/api/decision/positions/${encodeURIComponent(ticker)}/${path}`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ exit_price: price, capital: getCapital() }),
            });
            showStatus(`${ticker} ${act === "partial" ? "절반 익절" : "전량 청산"}이 기록되었습니다.`, false);
            loadToday(false);
          } catch (err) {
            showStatus(`처리 실패: ${err.message}`, true);
          }
        });
      });
    }
  }

  function renderCards(data) {
    const funnelEl = document.getElementById("dec-funnel-badge");
    const grid = document.getElementById("dec-cards-grid");
    if (!grid) return;

    const fs = data.funnel_summary || {};
    if (funnelEl) {
      const v = fs.vetoed || {};
      const vetoTotal = (v.low_liquidity || 0) + (v.weak_trend || 0) + (v.overheat_disparity || 0) + (v.overheat_5d_spike || 0) + (v.excluded_type || 0);
      funnelEl.textContent = `전 종목 ${fs.universe_count || 0} → 안전 필터 ${vetoTotal}개 제외 → 정밀 평가 ${fs.stage2_evaluated || 0} → 최종 ${fs.recommended_count || 0}개`;
    }

    const recs = data.recommendations || [];
    if (recs.length === 0) {
      const regime = (data.market_signal && data.market_signal.regime) || "";
      grid.innerHTML = `<div class="dec-empty dec-empty-wide">
        <strong>오늘은 신규 진입 추천이 없습니다 (${esc(regime)}).</strong>
        <p>기준을 억지로 낮춰 매수하지 않고 현금을 보존하는 것도 중요한 전략입니다. 필요하면 상단 <em>상세 분석 도구</em>에서 후보군을 직접 확인하세요.</p>
      </div>`;
      return;
    }

    grid.innerHTML = recs
      .map(
        (c) => `
      <article class="dec-card">
        <div class="dec-card-head">
          <div>
            <span class="dec-grade dec-grade-${esc(c.grade)}">${esc(c.grade)}등급</span>
            ${c.is_scout ? `<span class="dec-pill dec-pill-red">스카우트</span>` : ""}
            ${c.retail_crowding ? `<span class="dec-pill dec-pill-warn">개인쏠림</span>` : ""}
            ${c.flow_unverified ? `<span class="dec-pill">수급미확인</span>` : ""}
            <h4 class="dec-card-title">${esc(c.company_name)} <span class="dec-card-ticker">${esc(c.ticker)}</span></h4>
            <div class="dec-sub">${esc(c.sector)} · 종가 ${fmtNum(c.close)}원 · 종합 ${esc(c.scores.total)}점</div>
          </div>
          <div class="dec-score-ring">${esc(Math.round(c.scores.total))}</div>
        </div>

        <ul class="dec-reasons">
          ${(c.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}
        </ul>
        <div class="dec-caution">${esc(c.caution || "")}</div>

        <div class="dec-exec-grid">
          <div class="dec-exec-cell"><span>매수 상한 (+5%)</span><strong>${fmtNum(c.max_entry_price)}원</strong></div>
          <div class="dec-exec-cell"><span>손절가 (-${esc(c.stop_loss_pct)}%)</span><strong class="dec-neg">${fmtNum(c.stop_loss)}원</strong></div>
          <div class="dec-exec-cell"><span>1차 절반익절 (+10%)</span><strong class="dec-pos">${fmtNum(c.first_target)}원</strong></div>
          <div class="dec-exec-cell"><span>추천 주수 · 금액</span><strong>${fmtNum(c.shares)}주 (${fmtWon(c.position_value)})</strong></div>
        </div>

        <div class="dec-card-actions">
          <button type="button" class="btn btn-secondary dec-btn-sm" data-card-act="chart" data-ticker="${esc(c.ticker)}" data-stop="${esc(c.stop_loss)}" data-target="${esc(c.first_target)}">📈 차트 근거 보기</button>
          <button type="button" class="btn dec-btn-sm" data-card-act="buy" data-ticker="${esc(c.ticker)}" data-price="${esc(c.entry_price)}" data-qty="${esc(c.shares)}" data-stop="${esc(c.stop_loss)}" data-target="${esc(c.first_target)}" data-sector="${esc(c.sector)}">✅ 매수 기록</button>
        </div>
      </article>`
      )
      .join("");

    grid.querySelectorAll("button[data-card-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const act = btn.dataset.cardAct;
        const ticker = btn.dataset.ticker;
        if (act === "chart") {
          if (typeof global.openInChartStudio === "function") {
            global.openInChartStudio(ticker, {
              stopLoss: Number(btn.dataset.stop || 0) || null,
              targetPrice: Number(btn.dataset.target || 0) || null,
            });
          }
          return;
        }
        try {
          await apiJson(`${API_BASE}/api/decision/positions`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              ticker,
              quantity: Number(btn.dataset.qty),
              entry_price: Number(btn.dataset.price),
              stop_loss: Number(btn.dataset.stop),
              first_target: Number(btn.dataset.target),
              sector: btn.dataset.sector,
              entry_date: lastBrief && lastBrief.effective_date ? lastBrief.effective_date : null,
              capital: getCapital(),
            }),
          });
          showStatus(`${ticker} 포지션이 보유 목록에 등록되었습니다.`, false);
          loadToday(false);
        } catch (err) {
          showStatus(`매수 기록 실패: ${err.message}`, true);
        }
      });
    });
  }

  async function loadToday(syncFlow = true) {
    const cap = getCapital();
    const reloadBtn = document.getElementById("dec-reload-btn");
    if (reloadBtn) reloadBtn.disabled = true;
    showStatus("백엔드 5단계 평가 및 실수급 동기화 중...", false);
    try {
      const data = await apiJson(`${API_BASE}/api/decision/today?capital=${encodeURIComponent(cap)}&sync_flow=${syncFlow ? "true" : "false"}`);
      lastBrief = data;
      renderSignal(data);
      renderPortfolio(data.portfolio);
      renderCards(data);
      showStatus("", false);
    } catch (err) {
      showStatus(`오늘의 분석을 불러오지 못했습니다: ${err.message}`, true);
    } finally {
      if (reloadBtn) reloadBtn.disabled = false;
    }
  }

  async function refreshFeatures() {
    const btn = document.getElementById("dec-refresh-feat-btn");
    if (btn) btn.disabled = true;
    showStatus("OHLCV 기준 누락 피처 증분 계산 중 (약 10~30초)...", false);
    try {
      const res = await apiJson(`${API_BASE}/api/decision/refresh-features`, { method: "POST" });
      showStatus(`피처 최신화 완료: ${res.updated_days || 0}거래일 반영`, false);
      loadToday(false);
    } catch (err) {
      showStatus(`피처 최신화 실패: ${err.message}`, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function runWalkForward() {
    const panel = document.getElementById("dec-wf-panel");
    const btn = document.getElementById("dec-wf-btn");
    if (!panel) return;
    if (btn) btn.disabled = true;
    panel.style.display = "block";
    panel.innerHTML = `<div class="dec-muted">Rust v2 엔진으로 학습/검증(Walk-Forward) 구간 시뮬레이션 실행 중 (t+1 시가 · 왕복 0.30% 비용)...</div>`;
    try {
      const wf = await apiJson(`${API_BASE}/api/decision/validate-walkforward`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ capital: getCapital() }),
      });
      const renderRows = (label, blk) => {
        const b = (blk && blk.baseline) || {};
        const v = (blk && blk.v13_decision) || {};
        return `
          <tr>
            <td><strong>${esc(label)}</strong><div class="dec-sub">${esc(blk.period || "")}</div></td>
            <td>기존 Stage2 (-7%/+21%/10D)</td>
            <td>${esc(b.strategy_return_pct ?? 0)}%</td>
            <td>${esc(b.max_drawdown_pct ?? 0)}%</td>
            <td>${esc(b.profit_factor ?? 0)}</td>
            <td>${esc(b.sharpe_ratio ?? 0)}</td>
            <td>${esc(b.win_rate ?? 0)}% (${esc(b.total_trades ?? 0)}회)</td>
          </tr>
          <tr class="dec-wf-highlight">
            <td><strong>${esc(label)}</strong><div class="dec-sub">신규 v1.3</div></td>
            <td>v1.3 (+10%반익절/MA10/갭스킵/브레이크)</td>
            <td><strong>${esc(v.strategy_return_pct ?? 0)}%</strong></td>
            <td><strong>${esc(v.max_drawdown_pct ?? 0)}%</strong></td>
            <td><strong>${esc(v.profit_factor ?? 0)}</strong></td>
            <td><strong>${esc(v.sharpe_ratio ?? 0)}</strong></td>
            <td>${esc(v.win_rate ?? 0)}% (${esc(v.total_trades ?? 0)}회 · 갭스킵 ${esc(v.skipped_gap_entries ?? 0)})</td>
          </tr>`;
      };
      const rd = wf.regime_distribution || {};
      panel.innerHTML = `
        <div class="dec-section-head">
          <h3>🧪 Walk-Forward 전후 검증 (t+1 시가 · 왕복 비용 0.30%)</h3>
          <button type="button" class="btn btn-secondary dec-btn-xs" id="dec-wf-close">닫기</button>
        </div>
        <div class="dec-sub" style="margin-bottom:0.75rem;">
          보정 레짐 분포: Bull ${esc(rd.Bull || 0)}일 · Constructive ${esc(rd.Constructive || 0)}일 · Neutral ${esc(rd.Neutral || 0)}일 · Weakening ${esc(rd.Weakening || 0)}일 · Risk Off ${esc(rd["Risk Off"] || 0)}일
        </div>
        <div class="table-responsive">
          <table class="dec-pos-table">
            <thead>
              <tr><th>구간</th><th>전략</th><th>수익률</th><th>MDD</th><th>PF</th><th>Sharpe</th><th>승률(거래수)</th></tr>
            </thead>
            <tbody>
              ${renderRows("학습 (IS)", wf.in_sample || {})}
              ${renderRows("검증 (OOS)", wf.out_of_sample || {})}
            </tbody>
          </table>
        </div>
      `;
      const closeBtn = document.getElementById("dec-wf-close");
      if (closeBtn) closeBtn.addEventListener("click", () => { panel.style.display = "none"; });
    } catch (err) {
      panel.innerHTML = `<div class="dec-status-msg dec-status-err">검증 실패: ${esc(err.message)}</div>`;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function init() {
    const root = document.getElementById("decision-root");
    if (!root) return;
    if (!initialized) {
      buildShell(root);
      initialized = true;
      loadToday(true);
    }
  }

  global.DecisionUI = {
    init,
    loadToday,
    runWalkForward,
  };
})(window);
