/**
 * AIOS Main Dashboard Application Controller
 */
(function (global) {
  "use strict";

  const API_BASE = global.AIOSApi.API_BASE;
  const escapeHtml = global.AIOSApi.escapeHtml;
  const safeSetHTML = global.AIOSApi.safeSetHTML;

  let qasData = null;
  let qasScatterChartInstance = null;
  let currentQASTableFilter = "ALL";
  let currentQASChartMode = "2D";
  let currentQASQuadrantFilter = "ALL";
  let hideVetoedStocks = false;
  let selectedQASProfile = null;

  let mainChartStudio = null;
  let modalChartStudio = null;

  const SCREENER_RULES = [
    { id: "market_leaders", name: "주도주 모멘텀 (Market Leaders)", desc: "상대강도(RS) 상위 및 거래량 모멘텀 우수 주도주" },
    { id: "vcp_setup", name: "VCP 수축 수급 유입 (VCP Setup)", desc: "변동성 수축 패턴 완성 및 돌파 직전 종목" },
    { id: "stage2_minervini", name: "미너비니 2단계 상승추세 (Stage 2)", desc: "이평선 정배열 및 52주 고가 인근 상승 추세선 종목" },
    { id: "market_leaders_loose", name: "주도주 완화 조건 (Market Leaders Loose)", desc: "상대 강도가 양호한 관심 후보 종목군" },
    { id: "all_stocks", name: "전 종목 스크리닝 (All Stocks)", desc: "기본 기술적 기준 충족 종목 전체" },
  ];

  // Fallback for browsers without <dialog closedby="any"> support (e.g., Safari)
  function installDialogLightDismissFallback(dialog) {
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;
    let pressedOutside = false;
    const isOutside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dialog.addEventListener("pointerdown", (e) => {
      pressedOutside = isOutside(e);
    });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutside(e)) dialog.close();
      pressedOutside = false;
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const today = new Date();
    const todayStr = today.toISOString().split("T")[0];
    const healthDate = document.getElementById("health-date");
    const screenerDate = document.getElementById("screener-date");
    const backtestEnd = document.getElementById("backtest-end");
    const backtestStart = document.getElementById("backtest-start");

    if (healthDate) healthDate.value = todayStr;
    if (screenerDate) screenerDate.value = todayStr;
    if (backtestEnd) backtestEnd.value = todayStr;
    if (backtestStart) {
      const twoWeeksAgo = new Date(today);
      twoWeeksAgo.setDate(today.getDate() - 14);
      backtestStart.value = twoWeeksAgo.toISOString().split("T")[0];
    }

    const reportDialog = document.getElementById("report-modal");
    if (reportDialog) {
      installDialogLightDismissFallback(reportDialog);
      reportDialog.addEventListener("close", () => {
        reportDialog.returnValue = "";
        if (modalChartStudio) {
          modalChartStudio.dispose();
          modalChartStudio = null;
        }
      });
    }

    loadRules();
    switchTab("decision");
  });

  function showLoading(text) {
    const loadingElem = document.getElementById("loading");
    if (!loadingElem) return;
    if (text === false) {
      hideLoading();
      return;
    }
    loadingElem.style.display = "flex";
    const textChild = loadingElem.querySelector("div:nth-child(2)");
    if (textChild) {
      textChild.innerText = typeof text === "string" ? text : "AI 분석 및 연산 중...";
    }
  }

  function hideLoading() {
    const loadingElem = document.getElementById("loading");
    if (loadingElem) {
      loadingElem.style.display = "none";
      const textChild = loadingElem.querySelector("div:nth-child(2)");
      if (textChild) textChild.innerText = "AI 분석 및 연산 중...";
    }
  }

  function setLoading(isLoading) {
    if (isLoading) showLoading();
    else hideLoading();
    const wp = document.getElementById("welcome-panel");
    if (wp) wp.style.display = "none";
  }

  async function loadRules() {
    try {
      const res = await fetch(`${API_BASE}/api/screener/rules`);
      const data = await res.json();
      const backtestRulesDiv = document.getElementById("backtest-rules");
      if (!backtestRulesDiv) return;
      backtestRulesDiv.innerHTML = "";

      const ruleList = Array.isArray(data.rule_details) && data.rule_details.length > 0
        ? data.rule_details
        : (data.rules || []).map((r) => (typeof r === "string" ? { id: r, name: r, description: "" } : r));

      window.ruleDescriptions = {};
      ruleList.forEach((ruleObj, index) => {
        const rule = ruleObj.id;
        const labelName =
          ruleObj.name && ruleObj.name !== rule
            ? ruleObj.name
            : rule === "stage2_minervini"
              ? "Minervini Stage 2"
              : rule === "vcp_setup"
                ? "VCP Setup"
                : rule;
        window.ruleDescriptions[rule] = ruleObj.description || "";

        const cbWrapper = document.createElement("div");
        cbWrapper.style.display = "flex";
        cbWrapper.style.flexDirection = "column";
        cbWrapper.style.padding = "8px 0";
        cbWrapper.style.borderBottom = index < ruleList.length - 1 ? "1px solid var(--border-color)" : "none";

        const cbContainer = document.createElement("label");
        cbContainer.style.display = "flex";
        cbContainer.style.alignItems = "center";
        cbContainer.style.gap = "8px";
        cbContainer.style.cursor = "pointer";

        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.value = rule;
        cb.className = "backtest-rule-cb";
        if (rule === "vcp_setup") cb.checked = true;

        const span = document.createElement("span");
        span.style.fontWeight = "600";
        span.textContent = labelName;

        cbContainer.appendChild(cb);
        cbContainer.appendChild(span);
        cbWrapper.appendChild(cbContainer);

        const descSpan = document.createElement("span");
        descSpan.style.fontSize = "0.8rem";
        descSpan.style.color = "var(--text-secondary)";
        descSpan.style.marginLeft = "24px";
        descSpan.style.marginTop = "4px";
        descSpan.textContent = ruleObj.description || "";
        cbWrapper.appendChild(descSpan);

        backtestRulesDiv.appendChild(cbWrapper);
      });
    } catch (err) {
      console.error("Failed to load rules:", err);
    }
  }

  function switchTab(tab) {
    document.querySelectorAll(".tab-btn").forEach((btn) => btn.classList.remove("active"));
    const panelIds = [
      "decision-panel",
      "dashboard-panel",
      "chart-studio-panel",
      "qas-panel",
      "health-panel",
      "narrative-panel",
      "screener-panel",
      "backtester-panel",
    ];
    panelIds.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = "none";
    });

    const activeBtn = document.querySelector(`[data-tab="${tab}"]`);
    if (activeBtn) activeBtn.classList.add("active");

    if (tab === "decision") {
      document.getElementById("decision-panel").style.display = "block";
      if (global.DecisionUI && typeof global.DecisionUI.init === "function") {
        global.DecisionUI.init();
      }
    } else if (tab === "dashboard") {
      document.getElementById("dashboard-panel").style.display = "block";
      checkMarketHealthForDashboard();
    } else if (tab === "chart") {
      document.getElementById("chart-studio-panel").style.display = "block";
      if (!mainChartStudio) {
        mainChartStudio = new global.StockChartStudio("chart-studio-root", {
          ticker: "005930",
          showSearch: true,
          compact: false,
        });
        mainChartStudio.load("005930");
      } else if (mainChartStudio.chart) {
        mainChartStudio.chart.resize();
      }
    } else if (tab === "qas") {
      document.getElementById("qas-panel").style.display = "block";
      loadQASMatrix();
    } else if (tab === "health") {
      document.getElementById("health-panel").style.display = "block";
      checkMarketHealth();
    } else if (tab === "narrative") {
      document.getElementById("narrative-panel").style.display = "block";
      loadNarrativePresetsList();
    } else if (tab === "screen") {
      document.getElementById("screener-panel").style.display = "block";
    } else if (tab === "backtest") {
      document.getElementById("backtester-panel").style.display = "block";
    }
  }

  function openInChartStudio(ticker, opts = {}) {
    switchTab("chart");
    if (!mainChartStudio) {
      mainChartStudio = new global.StockChartStudio("chart-studio-root", {
        ticker,
        showSearch: true,
        compact: false,
      });
    }
    mainChartStudio.load(ticker, opts);
  }

  function openSelectedQASInChart() {
    if (!selectedQASProfile) return;
    const guide = selectedQASProfile.sizing_guide || {};
    openInChartStudio(selectedQASProfile.ticker, {
      targetDate: null,
      stopLoss: guide.stop_loss_price || null,
      targetPrice: guide.target_profit_price || guide.target_price || null,
    });
  }

  // ================= QAS / BAE =================
  async function loadQASMatrix() {
    const dateInput = document.getElementById("qas-date");
    if (dateInput && !dateInput.value) {
      const screenDate = document.getElementById("screener-date");
      dateInput.value = screenDate && screenDate.value ? screenDate.value : new Date().toISOString().split("T")[0];
    }
    const targetDate = dateInput ? dateInput.value : "";

    showLoading("QAS 4-Bucket & 8-Layer 매트릭스 연산 중...");
    try {
      const url = targetDate
        ? `${API_BASE}/api/screener/qas-matrix?target_date=${targetDate}`
        : `${API_BASE}/api/screener/qas-matrix`;
      const res = await fetch(url);
      if (!res.ok) throw new Error("QAS 매트릭스 데이터를 불러오지 못했습니다.");
      qasData = await res.json();

      const buckets = qasData.buckets || {};
      document.getElementById("count-emerging-q").innerText = `${(buckets["Emerging Q"] || []).length}개`;
      document.getElementById("count-q-accel").innerText = `${(buckets["Q Acceleration"] || []).length}개`;
      document.getElementById("count-mature-q").innerText = `${(buckets["Mature Q"] || []).length}개`;
      document.getElementById("count-peak-q").innerText = `${(buckets["Peak Q"] || []).length}개`;

      renderQASScatterChart(qasData.profiles);
      renderQASTable(qasData.profiles);
      if (qasData.profiles && qasData.profiles.length > 0) {
        selectQASStock(qasData.profiles[0].ticker);
      }
    } catch (err) {
      console.error("loadQASMatrix error:", err);
      alert("QAS 분석 오류: " + err.message);
    } finally {
      hideLoading();
    }
  }

  function switchQASChartMode(mode) {
    currentQASChartMode = mode;
    const btn2D = document.getElementById("btn-chart-mode-2d");
    const btnCycle = document.getElementById("btn-chart-mode-cycle");
    const title = document.getElementById("qas-chart-title");
    if (mode === "2D") {
      if (btn2D) { btn2D.style.background = "#10b981"; btn2D.style.color = "#fff"; btn2D.style.fontWeight = "700"; }
      if (btnCycle) { btnCycle.style.background = "rgba(255,255,255,0.1)"; btnCycle.style.color = "#9ca3af"; btnCycle.style.fontWeight = "normal"; }
      if (title) title.innerText = "📊 2D 직교 매트릭스: 살 가치(Moat) vs 살 타이밍(Timing)";
    } else {
      if (btn2D) { btn2D.style.background = "rgba(255,255,255,0.1)"; btn2D.style.color = "#9ca3af"; btn2D.style.fontWeight = "normal"; }
      if (btnCycle) { btnCycle.style.background = "#3b82f6"; btnCycle.style.color = "#fff"; btnCycle.style.fontWeight = "700"; }
      if (title) title.innerText = "📊 Cycle Position vs Cycle Acceleration 사분면 매트릭스";
    }
    if (qasData && qasData.profiles) renderQASScatterChart(qasData.profiles);
  }

  function renderQASScatterChart(profiles) {
    const ctx = document.getElementById("qasScatterChart");
    if (!ctx) return;
    if (qasScatterChartInstance) qasScatterChartInstance.destroy();

    let datasets = [];
    let xTitle = "";
    let yTitle = "";

    if (currentQASChartMode === "2D") {
      xTitle = "살 가치 (Worth Buying / Moat & Structural Bottleneck) ➔";
      yTitle = "지금 살 타이밍 (Buy Now / Timing & Price Disconnect) ➔";
      const q1 = [], q2 = [], q3 = [], q4 = [], veto = [];
      profiles.forEach((p) => {
        const pt = { x: p.worth_buying_score ?? 50, y: p.buy_now_score ?? 50, profile: p };
        if (p.is_vetoed) veto.push(pt);
        else if (p.quadrant && p.quadrant.startsWith("Q1")) q1.push(pt);
        else if (p.quadrant && p.quadrant.startsWith("Q2")) q2.push(pt);
        else if (p.quadrant && p.quadrant.startsWith("Q3")) q3.push(pt);
        else q4.push(pt);
      });
      datasets = [
        { label: "💎 Q1: Optimal Entry (적극 매수)", data: q1, backgroundColor: "#10b981", borderColor: "#34d399", borderWidth: 2, pointRadius: 9, pointHoverRadius: 13 },
        { label: "⏳ Q2: High Quality Late (눌림목 대기)", data: q2, backgroundColor: "#f59e0b", borderColor: "#fbbf24", borderWidth: 2, pointRadius: 8, pointHoverRadius: 12 },
        { label: "⚠️ Q3: Momentum Trap (단타 한정)", data: q3, backgroundColor: "#f43f5e", borderColor: "#fda4af", borderWidth: 2, pointRadius: 8, pointHoverRadius: 12 },
        { label: "❌ Q4: Avoid (완전 회피)", data: q4, backgroundColor: "#64748b", borderColor: "#94a3b8", borderWidth: 2, pointRadius: 6, pointHoverRadius: 10 },
        { label: "🚨 VETO 결함 탈락주", data: veto, backgroundColor: "#ef4444", borderColor: "#b91c1c", borderWidth: 3, pointRadius: 10, pointStyle: "crossRot", pointHoverRadius: 14 },
      ];
    } else {
      xTitle = "Cycle Position (← 성숙/피크 | 초기 단계 →)";
      yTitle = "Cycle Acceleration (↑ 수주/EPS 가속도 폭발)";
      const em = [], qa = [], ma = [], pk = [];
      profiles.forEach((p) => {
        const pt = { x: p.cycle_position, y: p.cycle_acceleration, profile: p };
        if (p.bucket === "Emerging Q") em.push(pt);
        else if (p.bucket === "Q Acceleration") qa.push(pt);
        else if (p.bucket === "Mature Q") ma.push(pt);
        else pk.push(pt);
      });
      datasets = [
        { label: "🟢 Emerging Q (A)", data: em, backgroundColor: "#10b981", borderColor: "#34d399", borderWidth: 2, pointRadius: 8, pointHoverRadius: 12 },
        { label: "🔵 Q Acceleration (B)", data: qa, backgroundColor: "#3b82f6", borderColor: "#60a5fa", borderWidth: 2, pointRadius: 8, pointHoverRadius: 12 },
        { label: "🟡 Mature Q (C)", data: ma, backgroundColor: "#f59e0b", borderColor: "#fbbf24", borderWidth: 2, pointRadius: 7, pointHoverRadius: 11 },
        { label: "🔴 Peak Q (D)", data: pk, backgroundColor: "#ef4444", borderColor: "#f87171", borderWidth: 2, pointRadius: 7, pointHoverRadius: 11 },
      ];
    }

    qasScatterChartInstance = new Chart(ctx, {
      type: "scatter",
      data: { datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        onClick: (evt, elements) => {
          if (elements && elements.length > 0) {
            const first = elements[0];
            const item = qasScatterChartInstance.data.datasets[first.datasetIndex].data[first.index];
            if (item && item.profile) selectQASStock(item.profile.ticker);
          }
        },
        plugins: {
          legend: { labels: { color: "#f3f4f6", font: { family: "Inter", size: 11 } } },
          tooltip: {
            callbacks: {
              label: (context) => {
                const p = context.raw.profile;
                if (currentQASChartMode === "2D") {
                  return [
                    `${p.company_name} (${p.ticker}) - [${p.action}]`,
                    `사분면: ${p.quadrant}`,
                    `살 가치(Moat): ${(p.worth_buying_score ?? 50).toFixed(1)} | 살 타이밍: ${(p.buy_now_score ?? 50).toFixed(1)}`,
                    `BAE Alpha: ${(p.bae_alpha_score ?? 50).toFixed(1)} pt`,
                    p.is_vetoed ? `🚨 VETO: ${(p.veto_reasons || []).join(", ")}` : "✅ Veto 검증 통과",
                  ];
                }
                return [
                  `${p.company_name} (${p.ticker}) - [${p.action}]`,
                  `버킷: ${p.bucket} | Q-Type: ${p.q_type}`,
                  `Cycle Pos: ${p.cycle_position} | Accel: ${p.cycle_acceleration}`,
                  `현재가: ${p.close_price.toLocaleString()}원`,
                ];
              },
            },
          },
        },
        scales: {
          x: { min: 0, max: 100, title: { display: true, text: xTitle, color: "#9ca3af", font: { family: "Inter", size: 12, weight: "bold" } }, grid: { color: "rgba(255,255,255,0.06)" }, ticks: { color: "#9ca3af" } },
          y: { min: 0, max: 100, title: { display: true, text: yTitle, color: "#9ca3af", font: { family: "Inter", size: 12, weight: "bold" } }, grid: { color: "rgba(255,255,255,0.06)" }, ticks: { color: "#9ca3af" } },
        },
      },
    });
  }

  function selectQASStock(ticker) {
    if (!qasData || !qasData.profiles) return;
    const p = qasData.profiles.find((item) => item.ticker === ticker);
    if (!p) return;
    selectedQASProfile = p;

    document.getElementById("detail-company-name").innerText = p.company_name;
    document.getElementById("detail-ticker").innerText = p.ticker;
    document.getElementById("detail-close-price").innerText = `${p.close_price.toLocaleString()} 원`;

    const bBadge = document.getElementById("detail-bucket-badge");
    bBadge.className = "badge";
    bBadge.innerText = p.bucket;
    if (p.bucket === "Emerging Q") bBadge.classList.add("badge-emerging");
    else if (p.bucket === "Q Acceleration") bBadge.classList.add("badge-accel");
    else if (p.bucket === "Mature Q") bBadge.classList.add("badge-mature");
    else bBadge.classList.add("badge-peak");

    const lagBadge = document.getElementById("detail-lag-badge");
    if (lagBadge) {
      const stage = p.price_lag_stage || "Diffusion";
      lagBadge.className = "badge";
      lagBadge.innerText = stage;
      if (stage === "Discovery") lagBadge.classList.add("stage-badge-discovery");
      else if (stage === "Diffusion") lagBadge.classList.add("stage-badge-diffusion");
      else lagBadge.classList.add("stage-badge-pricedin");
    }

    const aBadge = document.getElementById("detail-action-badge");
    aBadge.className = "badge";
    aBadge.innerText = p.action;
    if (p.action === "BUYABLE") aBadge.classList.add("action-buyable");
    else if (p.action === "WATCH") aBadge.classList.add("action-watch");
    else if (p.action === "HOLD") aBadge.classList.add("action-hold");
    else if (p.action === "REDUCE") aBadge.classList.add("action-reduce");
    else aBadge.classList.add("action-avoid");

    document.getElementById("detail-reasoning").innerText = p.action_reasoning;
    document.getElementById("val-q-type").innerText = p.q_type;

    const confElem = document.getElementById("val-data-conf");
    if (confElem) {
      confElem.className = "badge";
      confElem.innerText = `Conf ${p.data_confidence}`;
      if (p.data_confidence === "A") confElem.classList.add("badge-conf-a");
      else if (p.data_confidence === "B") confElem.classList.add("badge-conf-b");
      else confElem.classList.add("badge-conf-c");
    }

    const vec = p.bae_vector || {};
    const baeTicker = document.getElementById("bae-target-ticker");
    if (baeTicker) baeTicker.innerText = `${p.company_name} (${p.ticker})`;
    const bScore = document.getElementById("bae-total-alpha-score");
    if (bScore) bScore.innerText = (p.bae_alpha_score || 50).toFixed(1);
    const bMult = document.getElementById("bae-mult-index");
    if (bMult) bMult.innerText = `${(vec.multiplicative_index || 1.0).toFixed(2)}x`;

    const bStage = document.getElementById("bae-price-lag-badge");
    if (bStage) {
      const stage = p.price_lag_stage || "Diffusion";
      bStage.className = "badge";
      if (stage === "Discovery") {
        bStage.classList.add("stage-badge-discovery");
        bStage.innerText = "🟢 Discovery (발견 단계: Max Alpha)";
      } else if (stage === "Diffusion") {
        bStage.classList.add("stage-badge-diffusion");
        bStage.innerText = "🔵 Diffusion (확산 단계: 추세 추종)";
      } else {
        bStage.classList.add("stage-badge-pricedin");
        bStage.innerText = "🟡 Priced-in (선반영/과열 주의)";
      }
    }

    const setVal = (id, val) => {
      const elem = document.getElementById(id);
      if (elem) elem.innerText = (val !== undefined ? val : 50).toFixed(1);
    };
    setVal("bae-axis-intensity", vec.bottleneck_intensity);
    setVal("bae-axis-elasticity", vec.elasticity);
    setVal("bae-axis-capture", vec.economic_capture);
    setVal("bae-axis-conversion", vec.earnings_conversion);
    setVal("bae-axis-disconnect", vec.market_disconnect);

    fetchAndRenderCausalPath(p.ticker);

    const vetoBanner = document.getElementById("bae-veto-banner");
    if (vetoBanner) {
      if (p.is_vetoed) {
        vetoBanner.style.display = "block";
        document.getElementById("bae-veto-banner-desc").innerText = (p.veto_reasons || []).join(" | ");
      } else {
        vetoBanner.style.display = "none";
      }
    }

    const quadBadge = document.getElementById("bae-quadrant-badge");
    if (quadBadge) {
      const q = p.quadrant || "Q1: Optimal Entry";
      quadBadge.innerText = q;
      quadBadge.className = "badge";
      if (q.startsWith("Q1")) quadBadge.classList.add("quadrant-q1");
      else if (q.startsWith("Q2")) quadBadge.classList.add("quadrant-q2");
      else if (q.startsWith("Q3")) quadBadge.classList.add("quadrant-q3");
      else quadBadge.classList.add("quadrant-q4");
    }
    if (document.getElementById("bae-quadrant-action")) {
      document.getElementById("bae-quadrant-action").innerText = p.quadrant_action || "";
    }
    if (document.getElementById("bae-worth-buying-score")) {
      const w = p.worth_buying_score ?? 50;
      document.getElementById("bae-worth-buying-score").innerText = `${w.toFixed(1)} pt`;
      document.getElementById("bar-worth-buying").style.width = `${Math.min(100, Math.max(0, w))}%`;
    }
    if (document.getElementById("bae-buy-now-score")) {
      const b = p.buy_now_score ?? 50;
      document.getElementById("bae-buy-now-score").innerText = `${b.toFixed(1)} pt`;
      document.getElementById("bar-buy-now").style.width = `${Math.min(100, Math.max(0, b))}%`;
    }
    if (document.getElementById("bae-duration-type")) {
      document.getElementById("bae-duration-type").innerText = p.duration_type || "Structural (2~4Y)";
    }
    if (document.getElementById("bae-lead-time")) {
      document.getElementById("bae-lead-time").innerText = (p.lead_time_months || 24).toFixed(0);
    }
    if (document.getElementById("bae-debottleneck-year")) {
      document.getElementById("bae-debottleneck-year").innerText = (p.debottleneck_year || 2027).toFixed(1);
    }
    if (document.getElementById("bae-duration-score")) {
      document.getElementById("bae-duration-score").innerText = (p.duration_score ?? 80).toFixed(1);
    }

    const setLayer = (idNum, val) => {
      const valElem = document.getElementById(`val-layer-${idNum}`);
      const barElem = document.getElementById(`bar-layer-${idNum}`);
      if (valElem) valElem.innerText = val.toFixed(1);
      if (barElem) barElem.style.width = `${Math.min(100, Math.max(0, val))}%`;
    };
    setLayer(1, p.industry_q_cycle);
    setLayer(2, p.q_quality_score);
    setLayer(3, p.structural_alpha);
    setLayer(4, p.earnings_acceleration);
    setLayer(5, p.cycle_position);
    setLayer(6, p.cycle_acceleration);
    setLayer(7, p.normalized_valuation);
    setLayer(8, p.technical_state);

    const guide = p.sizing_guide || {};
    const allocBadge = document.getElementById("guide-allocation-badge");
    if (allocBadge) {
      if (p.is_vetoed) {
        allocBadge.innerText = "진입 보류 (VETO)";
        allocBadge.style.background = "#ef4444";
      } else {
        allocBadge.innerText = `권장 비중 ${(guide.allocation_pct || 15).toFixed(1)}%`;
        allocBadge.style.background = "#10b981";
      }
    }
    const stopPriceElem = document.getElementById("guide-stop-price");
    if (stopPriceElem) {
      const slPrice = guide.stop_loss_price || Math.round(p.close_price * 0.925);
      const slPct = guide.stop_loss_pct || 7.5;
      stopPriceElem.innerText = `${slPrice.toLocaleString()} 원 (-${slPct}%)`;
    }
    const targetPriceElem = document.getElementById("guide-target-price");
    if (targetPriceElem) {
      const tpPrice = guide.target_profit_price || guide.target_price || Math.round(p.close_price * 1.1875);
      const tpPct = guide.target_return_pct || Math.round(((tpPrice - p.close_price) / p.close_price) * 1000) / 10;
      const rr = guide.risk_reward_ratio || guide.reward_risk_ratio || 2.5;
      targetPriceElem.innerText = `${tpPrice.toLocaleString()} 원 (+${tpPct}%, R:R 1:${rr})`;
    }
    const sharesElem = document.getElementById("guide-shares");
    if (sharesElem) {
      const sh = guide.recommended_shares !== undefined ? guide.recommended_shares : guide.shares || 0;
      sharesElem.innerText = `${sh.toLocaleString()} 주`;
    }
    const investedElem = document.getElementById("guide-invested");
    if (investedElem) {
      const inv = guide.invested_cash !== undefined ? guide.invested_cash : guide.invested_capital || 0;
      investedElem.innerText = `${inv.toLocaleString()} 원`;
    }

    const chipsContainer = document.getElementById("detail-evidence-chips");
    if (chipsContainer) {
      const ev = p.evidence_details || {};
      const list = [
        { label: "신규 글로벌 고객", active: ev.new_global_customer },
        { label: "기존 고객 내 공급 확대", active: ev.increased_customer_share },
        { label: "신규 공정 독점 공급", active: ev.monopoly_exclusive_process },
        { label: "반복 수주 확인", active: ev.repeat_orders },
        { label: "고객 CAPEX 대비 수주 급증", active: ev.faster_order_growth_than_capex },
      ];
      chipsContainer.innerHTML = list
        .map(
          (item) => `<span class="evidence-chip ${item.active ? "active" : ""}">${item.active ? "✓" : "•"} ${item.label}</span>`
        )
        .join("");
    }
  }

  async function fetchAndRenderCausalPath(ticker) {
    const container = document.getElementById("causal-path-container");
    if (!container) return;
    try {
      const res = await fetch(`${API_BASE}/api/vnext/bae/path/${ticker}`);
      if (!res.ok) throw new Error("Path not found");
      const data = await res.json();
      if (!data.paths || data.paths.length === 0) {
        container.innerHTML = `<span style="color:#64748b; font-size:0.8rem;">* 이 종목에 연결된 인과 경로가 아직 Knowledge Graph에 등록되지 않았습니다 (일반 종목)</span>`;
        return;
      }
      const path = data.paths[0];
      container.innerHTML = path
        .map((node, idx) => {
          const typeClass = escapeHtml((node.node_type || "").toLowerCase());
          const isLast = idx === path.length - 1;
          const descHtml =
            node.metrics && Object.keys(node.metrics).length > 0
              ? `<div class="causal-node-desc">${escapeHtml(Object.entries(node.metrics).map(([k, v]) => `${k}: ${v}`).join(" | "))}</div>`
              : node.description
                ? `<div class="causal-node-desc">${escapeHtml(node.description)}</div>`
                : "";
          return `
            <div class="causal-node ${typeClass}">
              <div class="causal-node-type">${escapeHtml(node.node_type)}</div>
              <div class="causal-node-name">${escapeHtml(node.name)}</div>
              ${descHtml}
            </div>
            ${!isLast ? `<span class="causal-arrow">➔</span>` : ""}
          `;
        })
        .join("");
    } catch (_) {
      container.innerHTML = `<span style="color:#64748b; font-size:0.8rem;">* Knowledge Graph 탐색 대기 중</span>`;
    }
  }

  async function runBAEScenario(scenarioKey) {
    showLoading("BAE 병목 알파 시뮬레이션 연산 중...");
    try {
      const res = await fetch(`${API_BASE}/api/vnext/bae/simulate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenario: scenarioKey }),
      });
      if (!res.ok) throw new Error("시뮬레이션 실행 실패");
      const data = await res.json();

      document.getElementById("bae-target-ticker").innerText = `${data.company_name} (${data.ticker})`;
      document.getElementById("bae-total-alpha-score").innerText = data.normalized_score.toFixed(1);
      document.getElementById("bae-mult-index").innerText = `${data.raw_multiplier.toFixed(2)}x`;

      const p = data.params || {};
      if (data.domain === "Hardware/Semiconductor") {
        document.getElementById("bae-axis-intensity").innerText = ((p.delta_intensity || 0.25) * 100 + 70).toFixed(1);
        document.getElementById("bae-axis-elasticity").innerText = ((p.time_multiplier || 2.0) * 35).toFixed(1);
        document.getElementById("bae-axis-capture").innerText = ((p.asp_capture || 0.4) * 100 + 55).toFixed(1);
        document.getElementById("bae-axis-conversion").innerText = ((p.earnings_conversion || 0.85) * 100).toFixed(1);
        document.getElementById("bae-axis-disconnect").innerText = ((p.price_lag || 1.3) * 60).toFixed(1);
        document.getElementById("bae-price-lag-badge").className = "badge stage-badge-discovery";
        document.getElementById("bae-price-lag-badge").innerText = "🟢 Discovery (발견 단계: Max Alpha)";
      } else {
        document.getElementById("bae-axis-intensity").innerText = ((p.fleet_utilization || 0.95) * 95).toFixed(1);
        document.getElementById("bae-axis-elasticity").innerText = ((p.rate_elasticity || 2.5) * 35).toFixed(1);
        document.getElementById("bae-axis-capture").innerText = ((p.ton_mile || 1.3) * 65).toFixed(1);
        document.getElementById("bae-axis-conversion").innerText = ((p.operating_leverage || 1.8) * 45).toFixed(1);
        document.getElementById("bae-axis-disconnect").innerText = ((p.price_lag || 1.3) * 62).toFixed(1);
        document.getElementById("bae-price-lag-badge").className = "badge stage-badge-discovery";
        document.getElementById("bae-price-lag-badge").innerText = "🟢 Discovery (발견 단계: 톤마일 급증)";
      }

      const dual = data.dual_axis || {};
      const veto = data.veto_result || {};
      const time = data.timeline || {};
      const vetoBanner = document.getElementById("bae-veto-banner");
      if (vetoBanner) {
        if (veto.is_vetoed) {
          vetoBanner.style.display = "block";
          document.getElementById("bae-veto-banner-desc").innerText = (veto.veto_reasons || []).join(" | ");
        } else {
          vetoBanner.style.display = "none";
        }
      }
      const quadBadge = document.getElementById("bae-quadrant-badge");
      if (quadBadge) {
        const q = dual.quadrant || "Q1: Optimal Entry";
        quadBadge.innerText = q;
        quadBadge.className = "badge";
        if (q.startsWith("Q1")) quadBadge.classList.add("quadrant-q1");
        else if (q.startsWith("Q2")) quadBadge.classList.add("quadrant-q2");
        else if (q.startsWith("Q3")) quadBadge.classList.add("quadrant-q3");
        else quadBadge.classList.add("quadrant-q4");
      }
      if (document.getElementById("bae-quadrant-action")) document.getElementById("bae-quadrant-action").innerText = dual.quadrant_action || "";
      if (document.getElementById("bae-worth-buying-score")) {
        const w = dual.worth_buying_score ?? 85;
        document.getElementById("bae-worth-buying-score").innerText = `${w.toFixed(1)} pt`;
        document.getElementById("bar-worth-buying").style.width = `${Math.min(100, Math.max(0, w))}%`;
      }
      if (document.getElementById("bae-buy-now-score")) {
        const b = dual.buy_now_score ?? 80;
        document.getElementById("bae-buy-now-score").innerText = `${b.toFixed(1)} pt`;
        document.getElementById("bar-buy-now").style.width = `${Math.min(100, Math.max(0, b))}%`;
      }
      if (document.getElementById("bae-duration-type")) document.getElementById("bae-duration-type").innerText = time.duration_type || "Structural (2~4Y)";
      if (document.getElementById("bae-lead-time")) document.getElementById("bae-lead-time").innerText = (time.lead_time_months || 24).toFixed(0);
      if (document.getElementById("bae-debottleneck-year")) document.getElementById("bae-debottleneck-year").innerText = (time.debottleneck_year || 2027).toFixed(1);
      if (document.getElementById("bae-duration-score")) document.getElementById("bae-duration-score").innerText = (time.duration_score ?? 80).toFixed(1);

      const container = document.getElementById("causal-path-container");
      if (container && data.paths && data.paths.length > 0) {
        const path = data.paths[0];
        container.innerHTML = path
          .map((node, idx) => {
            const typeClass = escapeHtml((node.node_type || "").toLowerCase());
            const isLast = idx === path.length - 1;
            return `
              <div class="causal-node ${typeClass}">
                <div class="causal-node-type">${escapeHtml(node.node_type)}</div>
                <div class="causal-node-name">${escapeHtml(node.name)}</div>
                <div class="causal-node-desc">${escapeHtml(node.description || "")}</div>
              </div>
              ${!isLast ? `<span class="causal-arrow">➔</span>` : ""}
            `;
          })
          .join("");
      }
      document.getElementById("active-scenario-indicator").innerText = `✓ [${data.scenario_title}] 시뮬레이션 적용 완료`;
    } catch (err) {
      console.error("runBAEScenario error:", err);
      alert("시뮬레이션 오류: " + err.message);
    } finally {
      hideLoading();
    }
  }

  function toggleHideVeto(isChecked) {
    hideVetoedStocks = !!isChecked;
    if (qasData && qasData.profiles) renderQASTable(qasData.profiles);
  }

  function filterQASTableByQuadrant(quadrant) {
    currentQASQuadrantFilter = quadrant;
    const container = document.getElementById("qas-quadrant-filters");
    if (container) {
      container.querySelectorAll("button").forEach((b) => {
        if ((quadrant === "ALL" && b.id === "filter-btn-all") || (quadrant !== "ALL" && b.innerText.includes(quadrant.split(":")[0]))) {
          b.style.boxShadow = "0 0 0 2px #fff";
        } else {
          b.style.boxShadow = "none";
        }
      });
    }
    if (qasData && qasData.profiles) renderQASTable(qasData.profiles);
  }

  function renderQASTable(profiles) {
    const tbody = document.getElementById("qas-table-body");
    if (!tbody) return;
    tbody.innerHTML = "";

    const filtered = profiles.filter((p) => {
      if (hideVetoedStocks && p.is_vetoed) return false;
      if (currentQASQuadrantFilter !== "ALL" && (!p.quadrant || !p.quadrant.startsWith(currentQASQuadrantFilter.split(":")[0]))) return false;
      if (currentQASTableFilter !== "ALL" && p.bucket !== currentQASTableFilter) return false;
      return true;
    });

    filtered.forEach((p) => {
      const tr = document.createElement("tr");
      tr.style.cursor = "pointer";
      tr.addEventListener("click", () => selectQASStock(p.ticker));

      let bClass = "badge-emerging";
      if (p.bucket === "Q Acceleration") bClass = "badge-accel";
      else if (p.bucket === "Mature Q") bClass = "badge-mature";
      else if (p.bucket === "Peak Q") bClass = "badge-peak";

      let aClass = "action-buyable";
      if (p.action === "WATCH") aClass = "action-watch";
      else if (p.action === "HOLD") aClass = "action-hold";
      else if (p.action === "REDUCE") aClass = "action-reduce";
      else if (p.action === "AVOID") aClass = "action-avoid";

      const stage = p.price_lag_stage || "Diffusion";
      let stageClass = "stage-badge-diffusion";
      if (stage === "Discovery") stageClass = "stage-badge-discovery";
      else if (stage === "Priced-in") stageClass = "stage-badge-pricedin";

      const q = p.quadrant || "Q1: Optimal Entry";
      let qClass = "quadrant-q1";
      if (q.startsWith("Q2")) qClass = "quadrant-q2";
      if (q.startsWith("Q3")) qClass = "quadrant-q3";
      if (q.startsWith("Q4")) qClass = "quadrant-q4";

      const vetoBadge = p.is_vetoed
        ? `<span class="badge badge-veto" title="${escapeHtml((p.veto_reasons || []).join(" | "))}">🚨 VETO</span>`
        : `<span class="badge badge-pass">✅ PASS</span>`;

      const alphaScoreColor = p.is_vetoed ? "#f87171" : "#34d399";
      const slPrice = (p.sizing_guide && p.sizing_guide.stop_loss_price) || "null";
      const tpPrice = (p.sizing_guide && (p.sizing_guide.target_profit_price || p.sizing_guide.target_price)) || "null";

      tr.innerHTML = `
        <td style="font-weight:700; color:#fff;">${escapeHtml(p.company_name)} <span style="font-size:0.75rem; color:var(--text-secondary);">(${escapeHtml(p.ticker)})</span></td>
        <td style="font-weight:600;">${p.close_price.toLocaleString()}원</td>
        <td style="font-weight:800; color:${alphaScoreColor};">${(p.bae_alpha_score || 50).toFixed(1)} pt</td>
        <td><span class="badge ${qClass}" style="font-size:0.72rem;">${escapeHtml(q)}</span></td>
        <td style="font-weight:700; color:#60a5fa;">${(p.worth_buying_score ?? 50).toFixed(1)}</td>
        <td style="font-weight:700; color:#34d399;">${(p.buy_now_score ?? 50).toFixed(1)}</td>
        <td>${vetoBadge}</td>
        <td style="font-size:0.75rem; color:#c084fc;">${escapeHtml(p.duration_type || "Structural")}</td>
        <td><span class="badge ${stageClass}">${escapeHtml(stage)}</span></td>
        <td><span class="badge ${bClass}">${escapeHtml(p.bucket)}</span></td>
        <td><span class="badge ${aClass}">${escapeHtml(p.action)}</span></td>
        <td style="white-space:nowrap;">
          <button type="button" class="btn btn-sm btn-secondary" onclick="event.stopPropagation(); openInChartStudio('${escapeHtml(p.ticker)}', {stopLoss: ${slPrice}, targetPrice: ${tpPrice}})">📈 차트</button>
        </td>
      `;
      tbody.appendChild(tr);
    });
  }

  // ================= Market Health =================
  async function checkMarketHealthForDashboard() {
    try {
      const targetDate = document.getElementById("health-date").value;
      const res = await fetch(`${API_BASE}/api/screener/market-health?target_date=${targetDate}`);
      if (!res.ok) return;
      const data = await res.json();
      const regime = data.market_regime;
      const score = data.health_score || (data.details_json && data.details_json.health_score) || 50;
      document.getElementById("dash-health-score").innerText = parseFloat(score).toFixed(1);
      const regEl = document.getElementById("dash-health-regime");
      regEl.innerText = regime;
      if (regime === "Bull" || regime === "Constructive") regEl.style.color = "var(--accent-color)";
      else if (regime === "Risk Off") regEl.style.color = "var(--accent-red)";
    } catch (_) {}
  }

  async function checkMarketHealth() {
    setLoading(true);
    const targetDate = document.getElementById("health-date").value;
    document.getElementById("screener-results").style.display = "none";
    document.getElementById("backtest-results").style.display = "none";
    document.getElementById("health-results").style.display = "none";

    try {
      const res = await fetch(`${API_BASE}/api/screener/market-health?target_date=${targetDate}`);
      if (!res.ok) throw new Error("HTTP error " + res.status);
      const data = await res.json();

      const regime = data.market_regime;
      const badge = document.getElementById("health-regime-badge");
      badge.innerText = regime;
      if (regime === "Bull") badge.style.backgroundColor = "var(--accent-color)";
      else if (regime === "Constructive") badge.style.backgroundColor = "var(--accent-blue)";
      else if (regime === "Neutral") badge.style.backgroundColor = "#eab308";
      else if (regime === "Weakening") badge.style.backgroundColor = "#f97316";
      else badge.style.backgroundColor = "var(--accent-red)";

      if (regime === "Risk Off") {
        document.getElementById("health-halt-banner").style.display = "flex";
        document.getElementById("health-ok-banner").style.display = "none";
      } else {
        document.getElementById("health-halt-banner").style.display = "none";
        document.getElementById("health-ok-banner").style.display = "flex";
      }

      document.getElementById("health-max-pos").innerText = parseFloat(data.max_position_size).toFixed(1) + "%";
      document.getElementById("health-max-entries").innerText = data.max_new_entries + "회";
      document.getElementById("health-cash-ratio").innerText = parseFloat(data.cash_ratio).toFixed(1) + "%";
      document.getElementById("health-risk-budget").innerText = parseFloat(data.risk_budget).toFixed(2) + "%";

      document.getElementById("score-setup-density").innerText = parseFloat(data.setup_density_score).toFixed(0);
      document.getElementById("score-breakout-quality").innerText = parseFloat(data.breakout_quality_score).toFixed(0);
      document.getElementById("score-strategy-stress").innerText = parseFloat(data.strategy_stress_score).toFixed(0);
      document.getElementById("score-edge-confidence").innerText = parseFloat(data.edge_confidence_score).toFixed(0);
      document.getElementById("score-leadership-breadth").innerText = parseFloat(data.leadership_breadth_score).toFixed(0);

      const details = data.details_json || {};
      const healthScore = data.health_score !== undefined && data.health_score !== null ? data.health_score : details.health_score || 50.0;
      document.getElementById("health-briefing-text").innerText =
        details.ai_briefing || `현재 시장은 ${regime} 국면이며, 종합 건강 점수는 ${parseFloat(healthScore).toFixed(1)}점입니다.`;

      if (details.market_breadth) {
        const mb = details.market_breadth;
        document.getElementById("breadth-ma200").innerText = mb.above_ma200_pct + "%";
        document.getElementById("breadth-ma50").innerText = mb.above_ma50_pct + "%";
        document.getElementById("breadth-ad-ratio").innerText = mb.ad_ratio_pct + "%";
      }

      const sectorTable = document.getElementById("health-sector-table-body");
      sectorTable.innerHTML = "";
      const grp = details.group_action || {};
      const sector_rs = grp.sector_relative_strength || {};
      const sector_conc = grp.leader_concentration || {};
      const sortedSectors = Object.keys(sector_rs).sort((a, b) => sector_rs[b] - sector_rs[a]).slice(0, 5);
      sortedSectors.forEach((sec, idx) => {
        const tr = document.createElement("tr");
        const rankBadge =
          idx === 0
            ? `<span class="badge badge-success" style="margin-right: 6px;">1위</span>`
            : idx < 3
              ? `<span class="badge badge-info" style="margin-right: 6px;">${idx + 1}위</span>`
              : `<span style="color: var(--text-secondary); margin-right: 8px; font-size: 0.8rem;">${idx + 1}위</span>`;
        tr.innerHTML = `
          <td style="padding: 0.6rem 0.5rem;">${rankBadge}<strong>${escapeHtml(sec)}</strong></td>
          <td style="padding: 0.6rem 0.5rem; font-weight: 600; color: var(--accent-color);">${parseFloat(sector_rs[sec]).toFixed(1)}점</td>
          <td style="padding: 0.6rem 0.5rem; font-weight: 600; color: var(--accent-blue);">${parseInt(sector_conc[sec] || 0, 10)}개 종목</td>
        `;
        sectorTable.appendChild(tr);
      });

      document.getElementById("health-weight-guide").innerText = `업종(Sector) ${parseFloat(data.sector_weight).toFixed(0)}% / 개별(Individual) ${parseFloat(data.individual_weight).toFixed(0)}%`;

      const sl = details.self_learning || {};
      setLearningAnswer("learn-q1", sl.setups_increasing);
      setLearningAnswer("learn-q2", sl.breakouts_improving);
      setLearningAnswer("learn-q3", sl.stops_increasing);
      setLearningAnswer("learn-q4", sl.leaders_expanding);
      setLearningAnswer("learn-q5", sl.edge_improving);

      document.getElementById("health-results").style.display = "block";
    } catch (err) {
      console.error(err);
      alert("시장 건전성 데이터를 불러오는데 실패했습니다: " + err.message);
    } finally {
      setLoading(false);
    }
  }

  function setLearningAnswer(elementId, val) {
    const el = document.getElementById(elementId);
    if (!el) return;
    if (val) {
      el.innerText = "예 (Yes)";
      el.className = "learning-answer yes";
    } else {
      el.innerText = "아니오 (No)";
      el.className = "learning-answer no";
    }
  }

  async function validateMacro() {
    const targetDate = document.getElementById("health-date").value;
    const hypothesis = document.getElementById("macro-hypothesis").value;
    if (!hypothesis || hypothesis.trim() === "") {
      alert("검증할 거시 가설을 입력해주세요.");
      return;
    }
    const displayDiv = document.getElementById("macro-validation-display");
    displayDiv.style.display = "none";

    try {
      const res = await fetch(`${API_BASE}/api/screener/market-health/validate-macro`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_date: targetDate, hypothesis }),
      });
      if (!res.ok) throw new Error("HTTP error " + res.status);
      const data = await res.json();
      document.getElementById("macro-result-conclusion").innerText = data.conclusion;
      const scoreSpan = document.getElementById("macro-result-score");
      scoreSpan.innerText = data.truth_score + "/100";
      scoreSpan.style.color = data.is_valid ? "var(--accent-color)" : "var(--accent-red)";

      const evContainer = document.getElementById("macro-evidence-container");
      if (evContainer) {
        evContainer.innerHTML = "";
        (data.bullish_evidences || []).forEach((ev) => {
          const item = document.createElement("div");
          item.style.cssText = "font-size:0.8rem; padding:5px 10px; border-radius:6px; background:rgba(16,185,129,0.15); color:var(--accent-color); border:1px solid rgba(16,185,129,0.3);";
          item.innerText = `🟢 [상승 증거] ${ev}`;
          evContainer.appendChild(item);
        });
        (data.bearish_evidences || []).forEach((ev) => {
          const item = document.createElement("div");
          item.style.cssText = "font-size:0.8rem; padding:5px 10px; border-radius:6px; background:rgba(239,68,68,0.15); color:var(--accent-red); border:1px solid rgba(239,68,68,0.3);";
          item.innerText = `🔴 [리스크 경고] ${ev}`;
          evContainer.appendChild(item);
        });
      }
      displayDiv.style.display = "block";
    } catch (err) {
      alert("거시 가설 검증 실패: " + err.message);
    }
  }

  // ================= Narrative =================
  window.narrativePresets = [];

  async function loadNarrativePresetsList() {
    try {
      const res = await fetch(`${API_BASE}/api/narrative/presets`);
      if (!res.ok) return;
      const data = await res.json();
      window.narrativePresets = data;
      const select = document.getElementById("narrative-preset-select");
      if (select && data.length > 0) {
        select.innerHTML = '<option value="">-- 직접 입력 / 프리셋 선택 --</option>';
        data.forEach((p, idx) => {
          const opt = document.createElement("option");
          opt.value = p.id;
          opt.innerText = `${idx + 1}. ${p.name || p.title}`;
          select.appendChild(opt);
        });
      }
    } catch (err) {
      console.error("Failed to load narrative presets:", err);
    }
  }

  function loadNarrativePreset() {
    const selectVal = document.getElementById("narrative-preset-select").value;
    if (!selectVal) return;
    const preset = window.narrativePresets.find((p) => p.id === selectVal);
    if (preset) {
      document.getElementById("narrative-url").value = "";
      document.getElementById("narrative-title").value = preset.title;
      document.getElementById("narrative-source").value = preset.source;
      document.getElementById("narrative-ticker").value = preset.ticker;
      document.getElementById("narrative-content").value = preset.content;
    }
  }

  function isURL(str) {
    if (!str) return false;
    const s = str.trim();
    if (s.startsWith("http://") || s.startsWith("https://") || s.startsWith("www.")) return true;
    return s.length < 300 && (s.includes("news.") || s.includes("article") || s.includes(".co.kr") || s.includes(".com") || s.includes(".net")) && s.includes("/");
  }

  async function fetchArticleFromURL(explicitUrl) {
    let urlInput = typeof explicitUrl === "string" ? explicitUrl.trim() : document.getElementById("narrative-url").value.trim();
    if (!urlInput) {
      const c = document.getElementById("narrative-content").value.trim();
      const t = document.getElementById("narrative-title").value.trim();
      urlInput = isURL(c) ? c : isURL(t) ? t : "";
    }
    if (!urlInput) {
      alert("기사 URL 링크를 먼저 입력해주세요.");
      return false;
    }
    showLoading("기사 링크에서 제목, 매체명, 본문 내용을 자동 추출하는 중...");
    try {
      const res = await fetch(`${API_BASE}/api/narrative/fetch-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: urlInput }),
      });
      if (!res.ok) {
        const errData = await res.json();
        throw new Error(errData.detail || "기사 추출에 실패했습니다.");
      }
      const data = await res.json();
      if (data.title) document.getElementById("narrative-title").value = data.title;
      if (data.source) document.getElementById("narrative-source").value = data.source;
      if (data.content) document.getElementById("narrative-content").value = data.content;
      if (document.getElementById("narrative-url")) document.getElementById("narrative-url").value = data.url || urlInput;
      document.getElementById("narrative-preset-select").value = "";
      return true;
    } catch (err) {
      alert("기사 URL 추출 실패: " + err.message);
      return false;
    } finally {
      hideLoading();
    }
  }

  function autoFetchArticleFromURL() {
    const urlInput = document.getElementById("narrative-url").value.trim();
    if (isURL(urlInput)) fetchArticleFromURL(urlInput);
  }

  function autoCheckPastedURL() {
    const content = document.getElementById("narrative-content").value.trim();
    const title = document.getElementById("narrative-title").value.trim();
    const url = document.getElementById("narrative-url").value.trim();
    if (isURL(url)) fetchArticleFromURL(url);
    else if (isURL(content)) fetchArticleFromURL(content);
    else if (isURL(title)) fetchArticleFromURL(title);
  }

  async function runNarrativeAnalysis() {
    let title = document.getElementById("narrative-title").value.trim();
    let source = document.getElementById("narrative-source").value.trim() || "뉴스 기사";
    const ticker = document.getElementById("narrative-ticker").value.trim() || "";
    let content = document.getElementById("narrative-content").value.trim();
    const urlInput = document.getElementById("narrative-url").value.trim();

    let detectedUrl = isURL(urlInput) ? urlInput : isURL(content) ? content : isURL(title) ? title : "";
    if (detectedUrl || (!title && !content)) {
      const fetched = await fetchArticleFromURL(detectedUrl || urlInput);
      if (fetched) {
        title = document.getElementById("narrative-title").value.trim();
        source = document.getElementById("narrative-source").value.trim() || "뉴스 기사";
        content = document.getElementById("narrative-content").value.trim();
      }
    }
    if (!title && !content) {
      alert("기사 URL 링크 또는 제목/본문 내용을 입력해 주세요.");
      return;
    }

    setLoading(true);
    try {
      const analyzeRes = await fetch(`${API_BASE}/api/narrative/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, content, source, ticker }),
      });
      if (!analyzeRes.ok) throw new Error("17단계 서사 분석 실패");
      const aData = await analyzeRes.json();

      const weakData = await (await fetch(`${API_BASE}/api/narrative/weak-signals`)).json();
      const isPowerCluster = (title + content).toLowerCase().includes("nvlink") || (title + content).toLowerCase().includes("transformer") || (title + content).toLowerCase().includes("power");
      const clusterId = isPowerCluster ? "TRANSFORMER_POWER_CRISIS" : "AI_SEARCH_REVOLT";
      const graphData = await (await fetch(`${API_BASE}/api/narrative/graph?cluster_id=${clusterId}`)).json();

      const sigScore = aData.signal_score_detail ? aData.signal_score_detail.total_signal_score : 50.0;
      const activeCluster = weakData.clusters.find((c) => c.narrative_cluster_id === clusterId) || weakData.clusters[0];
      const weakStrength = activeCluster ? activeCluster.evaluation.strength_score : 50.0;
      const targetDate = document.getElementById("health-date").value || "2026-07-22";

      const fusionData = await (
        await fetch(`${API_BASE}/api/narrative/fusion-eval`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ signal_score: sigScore, weak_signal_strength: weakStrength, target_date: targetDate, ticker }),
        })
      ).json();

      renderNarrativeResults(aData, activeCluster, graphData, fusionData);
      document.getElementById("narrative-results").style.display = "block";
    } catch (err) {
      alert("서사 분석 중 오류가 발생했습니다: " + err.message);
    } finally {
      setLoading(false);
    }
  }

  function renderNarrativeResults(analysis, weakCluster, graph, fusion) {
    document.getElementById("narrative-header-summary").innerText = analysis.article_summary || "서사적 분석이 완료되었습니다.";
    document.getElementById("narrative-status-tag").innerText = analysis.narrative_reinforcement || "Reinforcing Narrative";

    const sigDetail = analysis.signal_score_detail || {};
    const sigScore = sigDetail.total_signal_score || 50.0;
    document.getElementById("val-signal-score").innerText = sigScore.toFixed(1);
    document.getElementById("val-noise-score").innerText = (analysis.noise_score || 20.0).toFixed(1);

    const starElem = document.getElementById("narrative-stars");
    starElem.innerText = sigScore >= 85 ? "★★★★★" : sigScore >= 70 ? "★★★★☆" : sigScore >= 50 ? "★★★☆☆" : "★☆☆☆☆";

    document.getElementById("m-novelty").innerText = (sigDetail.novelty || 0).toFixed(1);
    document.getElementById("m-structural").innerText = (sigDetail.structural_impact || 0).toFixed(1);
    document.getElementById("m-second-order").innerText = (sigDetail.second_order_effect || 0).toFixed(1);
    document.getElementById("m-lead-time").innerText = (sigDetail.lead_time || 0).toFixed(1);
    document.getElementById("m-consensus").innerText = (sigDetail.consensus || 0).toFixed(1);

    document.getElementById("fusion-total-score").innerText = fusion.fusion_score + "점";
    document.getElementById("fusion-pos-size").innerText = fusion.recommended_position_size_pct + "%";
    document.getElementById("fusion-rec-action").innerText = fusion.recommended_action;

    const fBadge = document.getElementById("fusion-confidence-badge");
    fBadge.innerText = fusion.confidence;
    fBadge.className = `badge badge-${fusion.confidence_badge || "info"}`;

    const overrideBox = document.getElementById("fusion-override-box");
    if (fusion.special_override) {
      overrideBox.innerText = fusion.override_message;
      overrideBox.style.display = "block";
    } else {
      overrideBox.style.display = "none";
    }

    if (weakCluster) {
      const evalData = weakCluster.evaluation;
      document.getElementById("weak-signal-status").innerText = `${evalData.status} (${evalData.strength_score}점)`;
      document.getElementById("weak-signal-desc").innerText = evalData.status_desc;

      const srcContainer = document.getElementById("weak-signal-sources");
      srcContainer.innerHTML = "";
      weakCluster.sources.forEach((s) => {
        const badge = document.createElement("span");
        badge.className = "badge badge-info";
        badge.style.fontSize = "0.75rem";
        badge.innerText = `📰 ${s.name} (${s.date})`;
        srcContainer.appendChild(badge);
      });

      const tlContainer = document.getElementById("weak-signal-timeline");
      tlContainer.innerHTML = "";
      weakCluster.timeline.forEach((t) => {
        const item = document.createElement("div");
        item.style.cssText = "border-left:2px solid var(--accent-blue); padding-left:8px;";
        item.innerHTML = `<strong style="color: var(--accent-blue);">${escapeHtml(t.date)}</strong>: <span style="color: #fff;">${escapeHtml(t.event)}</span>`;
        tlContainer.appendChild(item);
      });
      document.getElementById("graph-supply-link").innerText = `* 파급 밸류체인 경로: ${weakCluster.supply_chain_link}`;
    }

    const graphVis = document.getElementById("narrative-graph-visualizer");
    graphVis.innerHTML = "";
    if (graph && graph.nodes) {
      const chainRow = document.createElement("div");
      chainRow.style.cssText = "display:flex; align-items:center; gap:8px; flex-wrap:wrap;";
      graph.nodes.forEach((node, idx) => {
        const nBox = document.createElement("div");
        nBox.style.cssText = `background:${node.color || "rgba(59,130,246,0.2)"}; color:#fff; padding:6px 12px; border-radius:8px; font-size:0.8rem; font-weight:600;`;
        nBox.innerHTML = `<div style="font-size:0.65rem; opacity:0.8;">[${escapeHtml(node.type)}]</div>${escapeHtml(node.label)}`;
        chainRow.appendChild(nBox);
        if (idx < graph.nodes.length - 1) {
          const arrow = document.createElement("div");
          arrow.style.color = "var(--text-secondary)";
          arrow.innerText = "➔";
          chainRow.appendChild(arrow);
        }
      });
      graphVis.appendChild(chainRow);
    }

    document.getElementById("step-market-view").innerText = analysis.market_view || "분석 중";
    document.getElementById("step-missed-meaning").innerText = analysis.missed_meaning || "분석 중";
    document.getElementById("step-impact-6m").innerText = analysis.impact_6m || "분석 중";
    document.getElementById("step-impact-12m").innerText = analysis.impact_12m || "분석 중";

    const wBox = document.getElementById("step-winners");
    wBox.innerHTML = "";
    (analysis.winners || []).forEach((w) => {
      const tag = document.createElement("span");
      tag.className = "badge badge-success";
      tag.innerText = `🏆 ${w}`;
      wBox.appendChild(tag);
    });
    const lBox = document.getElementById("step-losers");
    lBox.innerHTML = "";
    (analysis.losers || []).forEach((l) => {
      const tag = document.createElement("span");
      tag.className = "badge badge-danger";
      tag.innerText = `📉 ${l}`;
      lBox.appendChild(tag);
    });

    document.getElementById("step-power-impact").innerText = analysis.power_impact || "영향 미미";
    document.getElementById("step-hbm-impact").innerText = analysis.hbm_impact || "영향 미미";
    document.getElementById("step-cloud-impact").innerText = analysis.cloud_impact || "영향 미미";
    document.getElementById("step-semi-impact").innerText = analysis.semiconductor_impact || "영향 미미";
  }

  // ================= Screener & Native <dialog> Modal =================
  async function runScreener() {
    setLoading(true);
    document.getElementById("screener-results").style.display = "none";
    const date = document.getElementById("screener-date").value;
    const capital = parseFloat(document.getElementById("screener-capital").value);
    const risk = parseFloat(document.getElementById("screener-risk").value);
    const runAi = document.getElementById("screener-ai").checked;

    try {
      const promises = SCREENER_RULES.map((ruleObj) =>
        fetch(`${API_BASE}/api/screener/run`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ rule_name: ruleObj.id, target_date: date, run_ai_analysis: runAi, capital, risk_pct: risk }),
        })
          .then((res) => {
            if (!res.ok) throw new Error(`${ruleObj.name} 실행 실패`);
            return res.json();
          })
          .catch((err) => ({ rule_name: ruleObj.id, candidate_count: 0, candidates: [], error: err.message }))
      );
      const results = await Promise.all(promises);
      renderScreenerResults(results, date);
    } catch (err) {
      alert("스크리너 실행 중 오류가 발생했습니다: " + err.message);
    } finally {
      setLoading(false);
    }
  }

  function renderScreenerResults(resultsArray, targetDate) {
    const container = document.getElementById("screener-cards-container");
    container.innerHTML = "";
    global.AIOSReportRegistry.clear();

    const uniqueStrictTickers = new Set();
    let allStocksCount = 0;
    resultsArray.forEach((r) => {
      if (r.rule_name === "all_stocks") allStocksCount = r.candidate_count || 0;
      else if (r.candidates) r.candidates.forEach((c) => uniqueStrictTickers.add(c.ticker));
    });

    SCREENER_RULES.forEach((ruleInfo) => {
      const ruleResult = resultsArray.find((r) => r.rule_name === ruleInfo.id) || { candidate_count: 0, candidates: [] };
      const count = ruleResult.candidate_count || 0;
      const card = document.createElement("div");
      card.className = "panel";
      card.style.cssText = "background:var(--bg-secondary); border:1px solid var(--border-color); border-radius:14px; padding:1.5rem;";

      let rowsHtml = "";
      if (count === 0) {
        rowsHtml = `<tr><td colspan="10" style="text-align:center; color:var(--text-secondary); padding:2rem;">해당 기준에 부합하는 종목이 없습니다.</td></tr>`;
      } else {
        ruleResult.candidates.forEach((c) => {
          const pos = c.position_sizing;
          const regKey = `${ruleInfo.id}:${c.ticker}`;
          global.AIOSReportRegistry.set(regKey, {
            ticker: c.ticker,
            companyName: c.company_name || c.ticker,
            reportText: c.ai_report || "",
            closePrice: c.close,
            stopLoss: pos.stop_loss,
            targetPrice: pos.target,
          });
          rowsHtml += `
            <tr>
              <td style="font-weight:700; color:var(--accent-blue);">${escapeHtml(c.company_name ? `${c.company_name} (${c.ticker})` : c.ticker)}</td>
              <td>${c.close.toLocaleString()}원</td>
              <td>${c.atr.toLocaleString(undefined, { maximumFractionDigits: 1 })}원</td>
              <td style="font-weight:600;">${c.rs_score.toFixed(1)}</td>
              <td>${c.vcp_score > 0 ? `<span class="badge badge-success">VCP ${c.vcp_score}점</span>` : "대기"}</td>
              <td style="font-weight:700; color:#fff;">${pos.shares.toLocaleString()}주</td>
              <td style="font-weight:600;">${pos.allocation_pct.toFixed(1)}% ${pos.is_capped ? "⚠️" : ""}</td>
              <td style="color:var(--accent-red); font-weight:500;">${pos.stop_loss.toLocaleString()}원</td>
              <td style="color:var(--accent-color); font-weight:500;">${pos.target.toLocaleString()}원</td>
              <td style="white-space:nowrap;">
                <button type="button" class="btn-table-action" onclick="showReportByKey('${escapeHtml(regKey)}')">차트 · 리포트</button>
              </td>
            </tr>
          `;
        });
      }

      card.innerHTML = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:1rem; border-bottom:1px solid var(--border-color); padding-bottom:0.75rem;">
          <div>
            <h4 style="color:#fff; font-size:1.05rem; font-weight:700;">${escapeHtml(ruleInfo.name)}</h4>
            <p style="font-size:0.8rem; color:var(--text-secondary); margin-top:4px;">${escapeHtml(ruleInfo.desc)}</p>
          </div>
          <span class="badge ${count > 0 ? "badge-success" : "badge-info"}" style="font-size:0.85rem; padding:0.35rem 0.75rem;">${count}개 종목 발굴</span>
        </div>
        <div class="table-responsive">
          <table>
            <thead>
              <tr>
                <th>종목코드</th><th>현재 종가</th><th>ATR(14)</th><th>RS 점수</th><th>VCP 정보</th>
                <th>매수 수량</th><th>투입 비중 (%)</th><th>손절가</th><th>목표가</th><th>상세 분석</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      `;
      container.appendChild(card);
    });

    document.getElementById("screener-summary-meta").innerText = `수집 기준일: ${targetDate} | 핵심 전략 엄선 종목: ${uniqueStrictTickers.size}개 (중복제거) | 전체 모니터링 유니버스: ${allStocksCount}개`;
    document.getElementById("screener-results").style.display = "block";
  }

  function showReportByKey(regKey) {
    const entry = global.AIOSReportRegistry.get(regKey);
    if (!entry) return;
    showReport(entry.ticker, entry.companyName, entry.reportText, entry.closePrice, entry.stopLoss, entry.targetPrice);
  }

  async function showReport(ticker, companyName, reportText, closePrice, stopLoss, targetPrice) {
    const dialog = document.getElementById("report-modal");
    const titleEl = document.getElementById("modal-ticker-title");
    const bodyEl = document.getElementById("modal-body-content");
    if (!dialog || !bodyEl) return;

    titleEl.textContent = `${companyName} (${ticker}) 정밀 기술적 차트 & AI 분석`;
    bodyEl.innerHTML = `
      <div class="modal-grid">
        <div id="modal-chart-studio-root"></div>
        <div class="report-container" style="display:flex; flex-direction:column; gap:1rem;">
          <div class="report-section">
            <div class="report-section-title">CIO 최종 포트폴리오 가이드 및 AI 분석</div>
            <div class="report-text" id="modal-report-text"></div>
          </div>
          <button type="button" class="btn btn-secondary" onclick="closeModal(); openInChartStudio('${escapeHtml(ticker)}', {stopLoss: ${stopLoss || "null"}, targetPrice: ${targetPrice || "null"}})">
            📈 전체 화면 차트 스튜디오에서 열기
          </button>
        </div>
      </div>
    `;

    const reportTextEl = document.getElementById("modal-report-text");
    if (reportText && reportText.trim()) {
      safeSetHTML(reportTextEl, reportText);
    } else {
      reportTextEl.innerHTML = `<span style="color:var(--text-secondary); font-style:italic;">실시간 AI 정성분석 보고서가 없습니다.<br>스크리너 실행 시 'DART/News 멀티 에이전트 분석' 옵션을 체크하면 공시·뉴스 리포트가 함께 생성됩니다.</span>`;
    }

    if (!dialog.open) dialog.showModal();

    if (modalChartStudio) {
      modalChartStudio.dispose();
      modalChartStudio = null;
    }
    const targetDate = document.getElementById("screener-date") ? document.getElementById("screener-date").value : null;
    modalChartStudio = new global.StockChartStudio("modal-chart-studio-root", {
      ticker,
      targetDate,
      stopLoss,
      targetPrice,
      compact: true,
      showSearch: false,
    });
    await modalChartStudio.load(ticker, { targetDate, stopLoss, targetPrice });
  }

  function closeModal() {
    const dialog = document.getElementById("report-modal");
    if (dialog && dialog.open) dialog.close();
  }

  // ================= Backtester =================
  async function runBacktest() {
    setLoading(true);
    document.getElementById("screener-results").style.display = "none";
    document.getElementById("backtest-results").style.display = "none";
    document.getElementById("health-results").style.display = "none";

    const checkboxes = document.querySelectorAll(".backtest-rule-cb:checked");
    if (checkboxes.length === 0) {
      alert("테스트할 규칙을 최소 1개 이상 선택해주세요.");
      setLoading(false);
      return;
    }
    const selectedRules = Array.from(checkboxes).map((cb) => cb.value);
    const start = document.getElementById("backtest-start").value;
    const end = document.getElementById("backtest-end").value;
    const holding = parseInt(document.getElementById("backtest-holding").value, 10);
    const capital = parseFloat(document.getElementById("backtest-capital").value);

    try {
      const res = await fetch(`${API_BASE}/api/backtest/compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rule_names: selectedRules, start_date: start, end_date: end, holding_days: holding, capital }),
      });
      if (!res.ok) throw new Error("Backtester failed");
      const data = await res.json();
      renderBacktestResults(data);
    } catch (err) {
      alert("백테스트 실행 실패: " + err.message);
    } finally {
      setLoading(false);
    }
  }

  function renderBacktestResults(data) {
    const container = document.getElementById("compare-table-container");
    container.innerHTML = "";
    const validRules = Object.keys(data).filter((rule) => data[rule].summary && Object.keys(data[rule].summary).length > 0);
    if (validRules.length === 0) {
      const firstRule = Object.keys(data)[0];
      const errorMsg = firstRule && data[firstRule].error ? data[firstRule].error : "해당 기간에 백테스트를 수행할 수 없습니다.";
      container.innerHTML = `<div style="padding:20px; text-align:center; color:var(--accent-red); background:rgba(239,68,68,0.1); border-radius:8px;"><h3>⚠️ 백테스트 데이터를 불러올 수 없습니다</h3><p>${escapeHtml(errorMsg)}</p></div>`;
      document.getElementById("backtest-results").style.display = "block";
      return;
    }

    const sortedRules = validRules.sort((a, b) => (data[b].summary.strategy_return_pct || -999) - (data[a].summary.strategy_return_pct || -999));
    const kospiRet = data[sortedRules[0]].summary.kospi_return_pct || 0;
    const kosdaqRet = data[sortedRules[0]].summary.kosdaq_return_pct || 0;

    const benchmarkDiv = document.createElement("div");
    benchmarkDiv.style.cssText = "margin-bottom:15px; padding:10px; background:var(--bg-secondary); border-radius:8px;";
    benchmarkDiv.innerHTML = `
      <span style="font-weight:600; margin-right:15px;">📊 해당 기간 벤치마크 수익률:</span>
      <span style="margin-right:15px;">KOSPI <strong>${kospiRet >= 0 ? "+" : ""}${kospiRet.toFixed(2)}%</strong></span>
      <span>KOSDAQ <strong>${kosdaqRet >= 0 ? "+" : ""}${kosdaqRet.toFixed(2)}%</strong></span>
    `;
    container.appendChild(benchmarkDiv);

    const table = document.createElement("table");
    table.innerHTML = `
      <thead><tr><th>전략 이름</th><th>총 누적 수익률</th><th>알파 (vs 코스피)</th><th>순이익금</th><th>승률</th><th>총 거래횟수</th><th>Profit Factor</th></tr></thead>
      <tbody></tbody>
    `;
    const tbody = table.querySelector("tbody");
    sortedRules.forEach((rule, idx) => {
      const summary = data[rule].summary;
      const stratRet = summary.strategy_return_pct || 0;
      const alpha = summary.outperformance_pct || 0;
      const tr = document.createElement("tr");
      if (idx === 0 && sortedRules.length > 1) tr.style.borderLeft = "4px solid var(--accent-color)";
      tr.innerHTML = `
        <td style="font-weight:bold; color:var(--accent-blue);">${idx === 0 && sortedRules.length > 1 ? "🏆 " : ""}${escapeHtml(rule)}</td>
        <td style="font-weight:700; color:${stratRet >= 0 ? "var(--accent-color)" : "var(--accent-red)"};">${stratRet >= 0 ? "+" : ""}${stratRet.toFixed(2)}%</td>
        <td style="font-weight:600; color:${alpha >= 0 ? "var(--accent-color)" : "var(--accent-red)"};">${alpha >= 0 ? "+" : ""}${alpha.toFixed(2)}%p</td>
        <td>${summary.net_profit.toLocaleString()}원</td>
        <td>${summary.win_rate.toFixed(1)}%</td>
        <td>${summary.total_trades}건</td>
        <td>${summary.profit_factor.toFixed(2)}</td>
      `;
      tbody.appendChild(tr);
    });
    container.appendChild(table);

    const chartCanvas = document.createElement("canvas");
    chartCanvas.id = "equity-chart";
    chartCanvas.style.cssText = "margin-top:24px; margin-bottom:20px;";
    chartCanvas.height = 110;
    container.appendChild(chartCanvas);

    const colors = ["#10b981", "#3b82f6", "#f59e0b", "#8b5cf6", "#ec4899"];
    const datasets = [];
    let labels = [];
    if (data[sortedRules[0]].kospi_daily && data[sortedRules[0]].kospi_daily.length > 0) {
      const kospi = data[sortedRules[0]].kospi_daily;
      labels = kospi.map((d) => d.date);
      datasets.push({ label: "KOSPI (벤치마크)", data: kospi.map((d) => d.equity), borderColor: "#6b7280", borderDash: [5, 5], borderWidth: 2, fill: false, pointRadius: 0 });
    }
    sortedRules.forEach((rule, idx) => {
      const daily_eq = data[rule].daily_equity;
      if (daily_eq && daily_eq.length > 0) {
        if (labels.length === 0) labels = daily_eq.map((d) => d.date);
        datasets.push({ label: rule, data: daily_eq.map((d) => d.equity), borderColor: colors[idx % colors.length], borderWidth: idx === 0 ? 3 : 2, fill: false, pointRadius: 0, tension: 0.1 });
      }
    });
    if (window.equityChart instanceof Chart) window.equityChart.destroy();
    window.equityChart = new Chart(document.getElementById("equity-chart").getContext("2d"), {
      type: "line",
      data: { labels, datasets },
      options: {
        responsive: true,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { color: "#f3f4f6" } } },
        scales: {
          x: { ticks: { color: "#9ca3af", maxTicksLimit: 10 }, grid: { color: "rgba(255,255,255,0.05)" } },
          y: { ticks: { color: "#9ca3af" }, grid: { color: "rgba(255,255,255,0.05)" } },
        },
      },
    });

    const bestTrades = data[sortedRules[0]].trades || [];
    const tableBody = document.getElementById("backtest-table-body");
    tableBody.innerHTML = "";
    if (bestTrades.length === 0) {
      tableBody.innerHTML = `<tr><td colspan="9" style="text-align:center; color:var(--text-secondary); padding:2.5rem;">기간 내 발생한 거래가 없습니다.</td></tr>`;
    } else {
      bestTrades.forEach((t) => {
        const row = document.createElement("tr");
        const pnlClass = t.pnl > 0 ? "color:var(--accent-color);" : t.pnl < 0 ? "color:var(--accent-red);" : "";
        row.innerHTML = `
          <td style="font-weight:700; color:var(--accent-blue);">${escapeHtml(t.ticker)}</td>
          <td>${escapeHtml(t.entry_date)}</td>
          <td>${t.entry_price.toLocaleString()}원</td>
          <td>${escapeHtml(t.exit_date)}</td>
          <td>${t.exit_price.toLocaleString()}원</td>
          <td style="${pnlClass} font-weight:600;">${t.return_pct > 0 ? "+" : ""}${t.return_pct.toFixed(2)}%</td>
          <td style="${pnlClass} font-weight:600;">${t.pnl > 0 ? "+" : ""}${t.pnl.toLocaleString(undefined, { maximumFractionDigits: 0 })}원</td>
          <td><span class="badge ${t.exit_reason === "Stop Loss" ? "badge-danger" : t.exit_reason === "Target Limit" ? "badge-success" : "badge-info"}">${t.exit_reason === "Stop Loss" ? "손절청산" : t.exit_reason === "Target Limit" ? "익절청산" : "만기청산"}</span></td>
          <td><button type="button" class="btn btn-sm btn-secondary" onclick="openInChartStudio('${escapeHtml(t.ticker)}', {targetDate: '${escapeHtml(t.exit_date)}'})">📈 차트</button></td>
        `;
        tableBody.appendChild(row);
      });
    }
    document.getElementById("backtest-results").style.display = "block";
  }

  async function downloadReportPDF() {
    const dateInput = document.getElementById("health-date").value;
    if (!dateInput) {
      alert("기준일을 먼저 선택해주세요.");
      return;
    }
    showLoading("애널리스트 리포트 생성 중... (약 10~20초 소요)");
    try {
      const healthRes = await fetch(`${API_BASE}/api/screener/market-health?target_date=${dateInput}`);
      if (!healthRes.ok) throw new Error("건전성 데이터를 가져오지 못했습니다.");
      const healthData = await healthRes.json();

      const screenRes = await fetch(`${API_BASE}/api/screener/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rule_name: "stage2_minervini", target_date: dateInput, run_ai_analysis: false }),
      });
      if (!screenRes.ok) throw new Error("스크리닝 데이터를 가져오지 못했습니다.");
      const screenData = await screenRes.json();

      const reportRes = await fetch(`${API_BASE}/api/narrative/report`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ market_health: healthData, candidates: screenData.candidates || [] }),
      });
      if (!reportRes.ok) throw new Error("리포트 생성에 실패했습니다.");
      const reportData = await reportRes.json();

      const reportContent = `
        <div style="padding:40px; font-family:'Inter',sans-serif; color:#111; background:#fff; width:800px;">
          <div style="text-align:center; border-bottom:2px solid #3b82f6; padding-bottom:20px; margin-bottom:30px;">
            <h1 style="color:#1e3a8a; margin-bottom:10px;">Investment OS Analyst Report</h1>
            <p style="color:#64748b; font-size:14px;">Date: ${escapeHtml(dateInput)}</p>
          </div>
          <div style="line-height:1.6; font-size:14px;">${reportData.report_html}</div>
        </div>
      `;
      html2pdf()
        .set({ margin: 10, filename: `Analyst_Report_${dateInput}.pdf`, image: { type: "jpeg", quality: 0.98 }, html2canvas: { scale: 2, useCORS: true }, jsPDF: { unit: "mm", format: "a4", orientation: "portrait" } })
        .from(reportContent)
        .save();
    } catch (err) {
      alert("오류 발생: " + err.message);
    } finally {
      hideLoading();
    }
  }

  // Expose inline handlers cleanly on window
  Object.assign(global, {
    switchTab,
    openInChartStudio,
    openSelectedQASInChart,
    loadQASMatrix,
    switchQASChartMode,
    selectQASStock,
    runBAEScenario,
    toggleHideVeto,
    filterQASTableByQuadrant,
    checkMarketHealth,
    validateMacro,
    loadNarrativePreset,
    fetchArticleFromURL,
    autoFetchArticleFromURL,
    autoCheckPastedURL,
    runNarrativeAnalysis,
    runScreener,
    showReportByKey,
    showReport,
    closeModal,
    runBacktest,
    downloadReportPDF,
  });
})(window);
