/**
 * AIOS Technical Analysis Chart Studio (Apache ECharts Multi-Pane)
 * - Customizable Moving Averages (SMA / EMA / WMA / VWAP, period, color, width, lineStyle, presets)
 * - Multi-View Supply & Demand Analysis (Daily, Cumulative, Rolling Trend, Foreign Hold Ratio + Price Overlay)
 * - Synced Crosshair HUD, Timeframes (D/W/M), Overlays (BB, VCP, Pivot, Stop/Target, GC/DC), Sub-Indicators
 */
(function (global) {
  "use strict";

  const STORAGE_KEY = "aios_chart_studio_prefs_v1";

  const MA_PRESETS = {
    kr_swing: {
      label: "한국 스윙 (5/10/20/60/120/240)",
      lines: [
        { id: "ma1", enabled: true, type: "SMA", period: 5, color: "#f59e0b", width: 1.5, lineStyle: "solid" },
        { id: "ma2", enabled: true, type: "SMA", period: 10, color: "#ec4899", width: 1.3, lineStyle: "solid" },
        { id: "ma3", enabled: true, type: "SMA", period: 20, color: "#ef4444", width: 2.0, lineStyle: "solid" },
        { id: "ma4", enabled: true, type: "SMA", period: 60, color: "#10b981", width: 2.0, lineStyle: "solid" },
        { id: "ma5", enabled: true, type: "SMA", period: 120, color: "#8b5cf6", width: 1.5, lineStyle: "solid" },
        { id: "ma6", enabled: true, type: "SMA", period: 240, color: "#94a3b8", width: 1.4, lineStyle: "dashed" },
      ],
    },
    minervini: {
      label: "미너비니 (EMA10/21 + 50/150/200)",
      lines: [
        { id: "ma1", enabled: true, type: "EMA", period: 10, color: "#38bdf8", width: 1.4, lineStyle: "solid" },
        { id: "ma2", enabled: true, type: "EMA", period: 21, color: "#f59e0b", width: 1.6, lineStyle: "solid" },
        { id: "ma3", enabled: true, type: "SMA", period: 50, color: "#10b981", width: 2.2, lineStyle: "solid" },
        { id: "ma4", enabled: true, type: "SMA", period: 150, color: "#a855f7", width: 1.6, lineStyle: "solid" },
        { id: "ma5", enabled: true, type: "SMA", period: 200, color: "#ef4444", width: 2.2, lineStyle: "solid" },
      ],
    },
    momentum: {
      label: "단기 모멘텀 (EMA5/10/20 + VWAP20)",
      lines: [
        { id: "ma1", enabled: true, type: "EMA", period: 5, color: "#fbbf24", width: 1.5, lineStyle: "solid" },
        { id: "ma2", enabled: true, type: "EMA", period: 10, color: "#f472b6", width: 1.5, lineStyle: "solid" },
        { id: "ma3", enabled: true, type: "EMA", period: 20, color: "#ef4444", width: 2.0, lineStyle: "solid" },
        { id: "ma4", enabled: true, type: "VWAP", period: 20, color: "#06b6d4", width: 2.0, lineStyle: "dashed" },
        { id: "ma5", enabled: true, type: "SMA", period: 60, color: "#22c55e", width: 1.5, lineStyle: "solid" },
      ],
    },
  };

  function defaultPrefs() {
    return {
      timeframe: "D",
      range: "6M",
      priceStyle: "candle_kr",
      logScale: false,
      maPanelOpen: false,
      maLines: JSON.parse(JSON.stringify(MA_PRESETS.kr_swing.lines)),
      overlays: {
        bollinger: false,
        vcp: true,
        pivot: true,
        stopTarget: true,
        crosses: false,
        flowOverlay: "none",
      },
      volumeMode: "volume",
      showVolMA: true,
      flowConfig: {
        mode: "daily",
        unit: "value_eok",
        cumWindow: "visible",
        rollingWindow: 20,
        aggType: "sum",
        actors: { foreign: true, institution: true, individual: false, major: false },
        highlightDualBuy: true,
      },
      subIndicator: "none",
    };
  }

  function loadPrefs() {
    const base = defaultPrefs();
    try {
      const raw = global.localStorage ? global.localStorage.getItem(STORAGE_KEY) : null;
      if (!raw) return base;
      const parsed = JSON.parse(raw);
      return {
        ...base,
        ...parsed,
        overlays: { ...base.overlays, ...(parsed.overlays || {}) },
        flowConfig: {
          ...base.flowConfig,
          ...(parsed.flowConfig || {}),
          actors: { ...base.flowConfig.actors, ...((parsed.flowConfig && parsed.flowConfig.actors) || {}) },
        },
        maLines: Array.isArray(parsed.maLines) && parsed.maLines.length > 0 ? parsed.maLines : base.maLines,
      };
    } catch (_) {
      return base;
    }
  }

  function savePrefs(prefs) {
    try {
      if (global.localStorage) {
        global.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
      }
    } catch (_) {}
  }

  function fmtSignedNum(num, digits = 0) {
    if (num === null || num === undefined || Number.isNaN(num)) return "-";
    const sign = num > 0 ? "+" : "";
    return `${sign}${Number(num).toLocaleString(undefined, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    })}`;
  }

  function fmtStreak(val) {
    if (!val) return "0일";
    return val > 0 ? `+${val}일 순매수` : `${val}일 순매도`;
  }

  class StockChartStudio {
    constructor(containerEl, options = {}) {
      this.container = typeof containerEl === "string" ? document.getElementById(containerEl) : containerEl;
      this.compact = Boolean(options.compact);
      this.showSearch = options.showSearch !== undefined ? Boolean(options.showSearch) : !this.compact;
      this.prefs = loadPrefs();
      this.rawData = null;
      this.resampledPoints = [];
      this.computedMAs = [];
      this.chart = null;
      this.resizeObserver = null;
      this.ticker = options.ticker || "005930";
      this.targetDate = options.targetDate || null;
      this.stopLoss = options.stopLoss || null;
      this.targetPrice = options.targetPrice || null;
      this.zoomRange = null; // { startIndex, endIndex }
      this.uid = `cs-${Math.random().toString(36).slice(2, 8)}`;

      this._buildSkeleton();
      this._bindControls();
    }

    _el(suffix) {
      return this.container.querySelector(`[data-cs="${suffix}"]`);
    }

    _buildSkeleton() {
      const quickStocks = [
        ["005930", "삼성전자"],
        ["000660", "SK하이닉스"],
        ["042700", "한미반도체"],
        ["089030", "테크윙"],
        ["267260", "HD현대일렉트릭"],
        ["012450", "한화에어로스페이스"],
      ];

      this.container.innerHTML = `
        <div class="chart-studio-shell ${this.compact ? "compact" : ""}">
          <div class="cs-header-row">
            <div class="cs-stock-title-group">
              <span class="cs-stock-name" data-cs="stock-name">종목 로딩 중...</span>
              <span class="cs-stock-code" data-cs="stock-code">------</span>
              <span class="cs-price-readout cs-price-flat" data-cs="stock-price">-</span>
              <span class="badge badge-info" data-cs="flow-status-badge">수급 확인 중</span>
              <span class="badge" style="background:rgba(255,255,255,0.06); color:#cbd5e1;" data-cs="date-badge">기준일 -</span>
            </div>

            <div class="cs-search-wrap">
              ${
                this.showSearch
                  ? `
                <div style="position:relative;">
                  <input type="search" class="cs-search-input" data-cs="search-input" placeholder="종목명/티커 검색 (예: 삼성전자, 042700)" aria-label="차트 종목 검색">
                  <div class="cs-search-dropdown" data-cs="search-dropdown"></div>
                </div>
                <div class="cs-quick-chips" data-cs="quick-chips">
                  ${quickStocks
                    .map(([t, n]) => `<button type="button" class="cs-chip-btn" data-ticker="${t}">${n}</button>`)
                    .join("")}
                </div>
              `
                  : ""
              }
              <button type="button" class="btn btn-sm btn-secondary" data-cs="btn-sync" title="최신 OHLCV와 Naver 일별 수급을 오늘까지 동기화">
                🔄 최신 시세·수급 동기화
              </button>
            </div>
          </div>

          <!-- Toolbar Row 1: Timeframe / Range / Price / Overlays / Sub-indicator -->
          <div class="cs-toolbar" role="toolbar" focusgroup="toolbar wrap" aria-label="차트 시간축 및 가격 이동평균선 설정" aria-controls="${this.uid}-canvas">
            <div class="cs-toolbar-group" role="group" aria-label="봉 주기">
              <span class="cs-toolbar-label">주기</span>
              <button type="button" class="cs-tb-btn" data-tf="D" aria-pressed="${this.prefs.timeframe === "D"}">일봉</button>
              <button type="button" class="cs-tb-btn" data-tf="W" aria-pressed="${this.prefs.timeframe === "W"}">주봉</button>
              <button type="button" class="cs-tb-btn" data-tf="M" aria-pressed="${this.prefs.timeframe === "M"}">월봉</button>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="표시 기간">
              <span class="cs-toolbar-label">기간</span>
              ${["3M", "6M", "1Y", "2Y", "ALL"]
                .map((r) => `<button type="button" class="cs-tb-btn" data-range="${r}" aria-pressed="${this.prefs.range === r}">${r}</button>`)
                .join("")}
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="차트 유형 및 스케일">
              <select class="cs-select" data-cs="price-style" aria-label="가격 차트 스타일">
                <option value="candle_kr" ${this.prefs.priceStyle === "candle_kr" ? "selected" : ""}>캔들 (한국식 적/청)</option>
                <option value="candle_us" ${this.prefs.priceStyle === "candle_us" ? "selected" : ""}>캔들 (글로벌 녹/적)</option>
                <option value="line" ${this.prefs.priceStyle === "line" ? "selected" : ""}>종가 라인</option>
              </select>
              <button type="button" class="cs-tb-btn" data-cs="btn-log" aria-pressed="${this.prefs.logScale}">로그</button>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="차트 오버레이">
              <button type="button" class="cs-tb-btn" data-ov="bollinger" aria-pressed="${this.prefs.overlays.bollinger}">볼린저밴드</button>
              <button type="button" class="cs-tb-btn" data-ov="vcp" aria-pressed="${this.prefs.overlays.vcp}">VCP 수축</button>
              <button type="button" class="cs-tb-btn" data-ov="pivot" aria-pressed="${this.prefs.overlays.pivot}">피봇선</button>
              <button type="button" class="cs-tb-btn" data-ov="stopTarget" aria-pressed="${this.prefs.overlays.stopTarget}">손절·목표선</button>
              <button type="button" class="cs-tb-btn" data-ov="crosses" aria-pressed="${this.prefs.overlays.crosses}">GC/DC 교차</button>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="이동평균선 설정 및 가격수급 오버레이">
              <button type="button" class="cs-tb-btn" data-cs="btn-ma-panel" aria-pressed="${this.prefs.maPanelOpen}">📐 이평선 설정</button>
              <select class="cs-select" data-cs="flow-overlay-select" aria-label="가격 차트 누적수급 오버레이">
                <option value="none" ${this.prefs.overlays.flowOverlay === "none" ? "selected" : ""}>가격+수급 오버레이: 없음</option>
                <option value="foreign" ${this.prefs.overlays.flowOverlay === "foreign" ? "selected" : ""}>가격+외국인 누적수급</option>
                <option value="institution" ${this.prefs.overlays.flowOverlay === "institution" ? "selected" : ""}>가격+기관 누적수급</option>
                <option value="major" ${this.prefs.overlays.flowOverlay === "major" ? "selected" : ""}>가격+외인·기관 합산</option>
              </select>
              <select class="cs-select" data-cs="sub-indicator-select" aria-label="추가 보조지표 패널">
                <option value="none" ${this.prefs.subIndicator === "none" ? "selected" : ""}>보조지표: 없음</option>
                <option value="rsi" ${this.prefs.subIndicator === "rsi" ? "selected" : ""}>보조지표: RSI (14)</option>
                <option value="macd" ${this.prefs.subIndicator === "macd" ? "selected" : ""}>보조지표: MACD (12,26,9)</option>
                <option value="obv" ${this.prefs.subIndicator === "obv" ? "selected" : ""}>보조지표: OBV</option>
                <option value="rs" ${this.prefs.subIndicator === "rs" ? "selected" : ""}>보조지표: RS 상대강도</option>
              </select>
            </div>
          </div>

          <!-- Collapsible MA Customizer Panel -->
          <div class="cs-ma-panel ${this.prefs.maPanelOpen ? "open" : ""}" data-cs="ma-panel">
            <div class="cs-ma-panel-head">
              <div style="display:flex; align-items:center; gap:0.5rem; flex-wrap:wrap;">
                <strong style="font-size:0.82rem; color:#fff;">📐 이동평균선(MA) 정밀 설정</strong>
                <button type="button" class="cs-chip-btn" data-ma-preset="kr_swing">한국 스윙 기본</button>
                <button type="button" class="cs-chip-btn" data-ma-preset="minervini">미너비니 Stage 2</button>
                <button type="button" class="cs-chip-btn" data-ma-preset="momentum">단기 모멘텀 (EMA+VWAP)</button>
              </div>
              <div style="display:flex; align-items:center; gap:0.4rem;">
                <button type="button" class="cs-tb-btn" data-cs="btn-ma-add">+ 이평선 추가</button>
                <button type="button" class="cs-tb-btn" data-cs="btn-ma-reset">기본값 복원</button>
              </div>
            </div>
            <div class="cs-ma-rows" data-cs="ma-rows"></div>
          </div>

          <!-- Toolbar Row 2: Supply & Demand + Volume Multi-View Controls -->
          <div class="cs-toolbar" role="toolbar" focusgroup="toolbar wrap" aria-label="수급 및 거래량 분석 제어" aria-controls="${this.uid}-canvas">
            <div class="cs-toolbar-group" role="group" aria-label="수급 보기 모드">
              <span class="cs-toolbar-label">수급 뷰</span>
              <button type="button" class="cs-tb-btn" data-fmode="daily" aria-pressed="${this.prefs.flowConfig.mode === "daily"}">일별 순매수</button>
              <button type="button" class="cs-tb-btn" data-fmode="cumulative" aria-pressed="${this.prefs.flowConfig.mode === "cumulative"}">누적 수급곡선</button>
              <button type="button" class="cs-tb-btn" data-fmode="rolling" aria-pressed="${this.prefs.flowConfig.mode === "rolling"}">수급 추세(이동합계)</button>
              <button type="button" class="cs-tb-btn" data-fmode="foreign_ratio" aria-pressed="${this.prefs.flowConfig.mode === "foreign_ratio"}">외인 지분율(%)</button>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="수급 단위">
              <select class="cs-select" data-cs="flow-unit" aria-label="수급 단위">
                <option value="value_eok" ${this.prefs.flowConfig.unit === "value_eok" ? "selected" : ""}>단위: 추정금액(억원)</option>
                <option value="shares" ${this.prefs.flowConfig.unit === "shares" ? "selected" : ""}>단위: 순매수량(주)</option>
                <option value="vol_ratio" ${this.prefs.flowConfig.unit === "vol_ratio" ? "selected" : ""}>단위: 거래량 비중(%)</option>
              </select>
              <select class="cs-select" data-cs="flow-window" aria-label="누적 또는 추세 기간">
                <option value="visible" ${this.prefs.flowConfig.cumWindow === "visible" ? "selected" : ""}>누적기준: 현재 화면</option>
                <option value="20" ${String(this.prefs.flowConfig.cumWindow) === "20" ? "selected" : ""}>기간: 20봉</option>
                <option value="60" ${String(this.prefs.flowConfig.cumWindow) === "60" ? "selected" : ""}>기간: 60봉</option>
                <option value="120" ${String(this.prefs.flowConfig.cumWindow) === "120" ? "selected" : ""}>기간: 120봉</option>
                <option value="all" ${this.prefs.flowConfig.cumWindow === "all" ? "selected" : ""}>기간: 전체</option>
              </select>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="주체 선택">
              <label class="cs-actor-check"><input type="checkbox" data-actor="foreign" ${this.prefs.flowConfig.actors.foreign ? "checked" : ""}> <span style="color:#f43f5e;">외국인</span></label>
              <label class="cs-actor-check"><input type="checkbox" data-actor="institution" ${this.prefs.flowConfig.actors.institution ? "checked" : ""}> <span style="color:#fbbf24;">기관</span></label>
              <label class="cs-actor-check"><input type="checkbox" data-actor="individual" ${this.prefs.flowConfig.actors.individual ? "checked" : ""}> <span style="color:#60a5fa;">개인</span></label>
              <label class="cs-actor-check"><input type="checkbox" data-actor="major" ${this.prefs.flowConfig.actors.major ? "checked" : ""}> <span style="color:#c084fc;">외인+기관</span></label>
              <button type="button" class="cs-tb-btn" data-cs="btn-dual-buy" aria-pressed="${this.prefs.flowConfig.highlightDualBuy}">쌍끌이 강조</button>
            </div>
            <span role="separator" aria-orientation="vertical" class="cs-toolbar-sep"></span>
            <div class="cs-toolbar-group" role="group" aria-label="거래량 표시">
              <select class="cs-select" data-cs="volume-mode" aria-label="거래량 또는 거래대금">
                <option value="volume" ${this.prefs.volumeMode === "volume" ? "selected" : ""}>거래량(주)</option>
                <option value="value" ${this.prefs.volumeMode === "value" ? "selected" : ""}>거래대금(억원)</option>
              </select>
              <button type="button" class="cs-tb-btn" data-cs="btn-vol-ma" aria-pressed="${this.prefs.showVolMA}">거래량 이평</button>
            </div>
          </div>

          <!-- Supply & Demand KPI Summary Strip -->
          <div class="cs-flow-strip" data-cs="flow-strip"></div>

          <!-- Live Crosshair HUD -->
          <div class="cs-hud" data-cs="hud">
            <div class="cs-hud-ohlcv" data-cs="hud-ohlcv">차트 데이터 로딩 중...</div>
            <div class="cs-hud-mas" data-cs="hud-mas"></div>
          </div>

          <!-- ECharts Multi-Pane Canvas -->
          <div class="cs-chart-stage">
            <div id="${this.uid}-canvas" class="cs-chart-canvas" data-cs="canvas"></div>
          </div>

          <div class="cs-status-bar">
            <span data-cs="status-msg">마우스 휠로 확대/축소, 드래그로 기간 이동이 가능합니다. 가격·거래량·수급 패널이 실시간 연동됩니다.</span>
            <span data-cs="status-meta"></span>
          </div>
        </div>
      `;

      this._renderMARows();
      this._installToolbarRovingFallback();
    }

    _installToolbarRovingFallback() {
      // Install roving tabindex ONLY when native focusgroup is unsupported
      if ("focusGroup" in HTMLElement.prototype) return;
      const toolbars = this.container.querySelectorAll('[role="toolbar"]');
      toolbars.forEach((bar) => {
        const items = Array.from(bar.querySelectorAll("button, select, input"));
        if (items.length === 0) return;
        items.forEach((el, idx) => {
          el.tabIndex = idx === 0 ? 0 : -1;
        });
        bar.addEventListener("focusin", (e) => {
          if (items.includes(e.target)) {
            items.forEach((el) => {
              el.tabIndex = el === e.target ? 0 : -1;
            });
          }
        });
        bar.addEventListener("keydown", (e) => {
          if (e.target && (e.target.tagName === "SELECT" || e.target.tagName === "INPUT")) return;
          const rtl = global.getComputedStyle(bar).direction === "rtl";
          const stepMap = { ArrowRight: rtl ? -1 : 1, ArrowLeft: rtl ? 1 : -1 };
          if (e.key === "Home") {
            e.preventDefault();
            items[0].focus();
            return;
          }
          if (e.key === "End") {
            e.preventDefault();
            items[items.length - 1].focus();
            return;
          }
          const step = stepMap[e.key];
          if (!step) return;
          const curIdx = items.indexOf(document.activeElement);
          if (curIdx === -1) return;
          e.preventDefault();
          const nextIdx = (curIdx + step + items.length) % items.length;
          items[nextIdx].focus();
        });
      });
    }

    _bindControls() {
      // Quick chips
      const chipsWrap = this._el("quick-chips");
      if (chipsWrap) {
        chipsWrap.addEventListener("click", (e) => {
          const btn = e.target.closest("[data-ticker]");
          if (!btn) return;
          this.load(btn.dataset.ticker, { targetDate: null, stopLoss: null, targetPrice: null });
        });
      }

      // Search input & autocomplete
      const searchInput = this._el("search-input");
      const dropdown = this._el("search-dropdown");
      if (searchInput && dropdown) {
        let timer = null;
        const performSearch = async (q) => {
          try {
            const data = await global.AIOSApi.searchStocks(q, 15);
            const items = data.items || [];
            if (items.length === 0) {
              dropdown.innerHTML = `<div style="padding:0.65rem; color:#94a3b8; font-size:0.8rem;">검색 결과가 없습니다.</div>`;
            } else {
              dropdown.innerHTML = items
                .map(
                  (it) => `
                  <button type="button" class="cs-search-item" data-pick-ticker="${global.AIOSApi.escapeHtml(it.ticker)}">
                    <span><strong>${global.AIOSApi.escapeHtml(it.company_name)}</strong> <span style="color:#94a3b8;">(${global.AIOSApi.escapeHtml(it.ticker)})</span></span>
                    <span class="badge badge-info">${global.AIOSApi.escapeHtml(it.market || "")}</span>
                  </button>`
                )
                .join("");
            }
            dropdown.classList.add("open");
          } catch (err) {
            console.error("Stock search failed:", err);
          }
        };

        searchInput.addEventListener("focus", () => performSearch(searchInput.value.trim()));
        searchInput.addEventListener("input", () => {
          clearTimeout(timer);
          timer = setTimeout(() => performSearch(searchInput.value.trim()), 180);
        });
        searchInput.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            const firstBtn = dropdown.querySelector("[data-pick-ticker]");
            if (firstBtn) {
              e.preventDefault();
              this.load(firstBtn.dataset.pickTicker, { targetDate: null, stopLoss: null, targetPrice: null });
              dropdown.classList.remove("open");
            } else if (/^\d{6}$/.test(searchInput.value.trim())) {
              this.load(searchInput.value.trim(), { targetDate: null, stopLoss: null, targetPrice: null });
              dropdown.classList.remove("open");
            }
          } else if (e.key === "Escape") {
            dropdown.classList.remove("open");
          }
        });
        dropdown.addEventListener("click", (e) => {
          const btn = e.target.closest("[data-pick-ticker]");
          if (!btn) return;
          this.load(btn.dataset.pickTicker, { targetDate: null, stopLoss: null, targetPrice: null });
          dropdown.classList.remove("open");
        });
        document.addEventListener("click", (e) => {
          if (!this.container.contains(e.target)) dropdown.classList.remove("open");
        });
      }

      // Sync button
      const syncBtn = this._el("btn-sync");
      if (syncBtn) {
        syncBtn.addEventListener("click", async () => {
          syncBtn.setAttribute("aria-disabled", "true");
          const prevTxt = syncBtn.textContent;
          syncBtn.textContent = "⏳ 최신화 중...";
          try {
            const payload = await global.AIOSApi.syncChartData(this.ticker);
            this._applyPayload(payload);
            this._el("status-msg").textContent = "✅ 최신 OHLCV 및 Naver 실수급 동기화가 완료되었습니다.";
          } catch (err) {
            this._el("status-msg").textContent = `⚠️ 동기화 실패: ${err.message}`;
          } finally {
            syncBtn.removeAttribute("aria-disabled");
            syncBtn.textContent = prevTxt;
          }
        });
      }

      // Timeframe buttons
      this.container.querySelectorAll("[data-tf]").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.prefs.timeframe = btn.dataset.tf;
          this.container.querySelectorAll("[data-tf]").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
          this.zoomRange = null;
          savePrefs(this.prefs);
          this._recomputeAndRender();
        });
      });

      // Range buttons
      this.container.querySelectorAll("[data-range]").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.prefs.range = btn.dataset.range;
          this.container.querySelectorAll("[data-range]").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
          this.zoomRange = null;
          savePrefs(this.prefs);
          this._renderChart(true);
        });
      });

      // Price style & Log scale
      const styleSel = this._el("price-style");
      if (styleSel) {
        styleSel.addEventListener("change", () => {
          this.prefs.priceStyle = styleSel.value;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      const logBtn = this._el("btn-log");
      if (logBtn) {
        logBtn.addEventListener("click", () => {
          this.prefs.logScale = !this.prefs.logScale;
          logBtn.setAttribute("aria-pressed", String(this.prefs.logScale));
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }

      // Overlays
      this.container.querySelectorAll("[data-ov]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const key = btn.dataset.ov;
          this.prefs.overlays[key] = !this.prefs.overlays[key];
          btn.setAttribute("aria-pressed", String(this.prefs.overlays[key]));
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      });

      // MA Panel toggle & presets
      const maPanelBtn = this._el("btn-ma-panel");
      const maPanel = this._el("ma-panel");
      if (maPanelBtn && maPanel) {
        maPanelBtn.addEventListener("click", () => {
          this.prefs.maPanelOpen = !this.prefs.maPanelOpen;
          maPanelBtn.setAttribute("aria-pressed", String(this.prefs.maPanelOpen));
          maPanel.classList.toggle("open", this.prefs.maPanelOpen);
          savePrefs(this.prefs);
        });
      }
      this.container.querySelectorAll("[data-ma-preset]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = MA_PRESETS[btn.dataset.maPreset];
          if (!preset) return;
          this.prefs.maLines = JSON.parse(JSON.stringify(preset.lines));
          savePrefs(this.prefs);
          this._renderMARows();
          this._recomputeAndRender();
        });
      });
      const addMaBtn = this._el("btn-ma-add");
      if (addMaBtn) {
        addMaBtn.addEventListener("click", () => {
          if (this.prefs.maLines.length >= 8) return;
          const palette = ["#f59e0b", "#ec4899", "#ef4444", "#10b981", "#8b5cf6", "#38bdf8", "#eab308", "#cbd5e1"];
          const idx = this.prefs.maLines.length;
          this.prefs.maLines.push({
            id: `ma_${Date.now()}`,
            enabled: true,
            type: "EMA",
            period: 30,
            color: palette[idx % palette.length],
            width: 1.5,
            lineStyle: "solid",
          });
          savePrefs(this.prefs);
          this._renderMARows();
          this._recomputeAndRender();
        });
      }
      const resetMaBtn = this._el("btn-ma-reset");
      if (resetMaBtn) {
        resetMaBtn.addEventListener("click", () => {
          this.prefs.maLines = JSON.parse(JSON.stringify(MA_PRESETS.kr_swing.lines));
          savePrefs(this.prefs);
          this._renderMARows();
          this._recomputeAndRender();
        });
      }

      // Flow overlay & Sub-indicator
      const flowOvSel = this._el("flow-overlay-select");
      if (flowOvSel) {
        flowOvSel.addEventListener("change", () => {
          this.prefs.overlays.flowOverlay = flowOvSel.value;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      const subSel = this._el("sub-indicator-select");
      if (subSel) {
        subSel.addEventListener("change", () => {
          this.prefs.subIndicator = subSel.value;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }

      // Flow mode / unit / window / actors / volume controls
      this.container.querySelectorAll("[data-fmode]").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.prefs.flowConfig.mode = btn.dataset.fmode;
          this.container.querySelectorAll("[data-fmode]").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      });
      const fUnitSel = this._el("flow-unit");
      if (fUnitSel) {
        fUnitSel.addEventListener("change", () => {
          this.prefs.flowConfig.unit = fUnitSel.value;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      const fWinSel = this._el("flow-window");
      if (fWinSel) {
        fWinSel.addEventListener("change", () => {
          const val = fWinSel.value;
          this.prefs.flowConfig.cumWindow = val === "visible" || val === "all" ? val : Number(val);
          if (val !== "visible" && val !== "all") {
            this.prefs.flowConfig.rollingWindow = Number(val);
          }
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      this.container.querySelectorAll("[data-actor]").forEach((chk) => {
        chk.addEventListener("change", () => {
          this.prefs.flowConfig.actors[chk.dataset.actor] = chk.checked;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      });
      const dualBtn = this._el("btn-dual-buy");
      if (dualBtn) {
        dualBtn.addEventListener("click", () => {
          this.prefs.flowConfig.highlightDualBuy = !this.prefs.flowConfig.highlightDualBuy;
          dualBtn.setAttribute("aria-pressed", String(this.prefs.flowConfig.highlightDualBuy));
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      const volSel = this._el("volume-mode");
      if (volSel) {
        volSel.addEventListener("change", () => {
          this.prefs.volumeMode = volSel.value;
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
      const volMaBtn = this._el("btn-vol-ma");
      if (volMaBtn) {
        volMaBtn.addEventListener("click", () => {
          this.prefs.showVolMA = !this.prefs.showVolMA;
          volMaBtn.setAttribute("aria-pressed", String(this.prefs.showVolMA));
          savePrefs(this.prefs);
          this._renderChart(false);
        });
      }
    }

    _renderMARows() {
      const wrap = this._el("ma-rows");
      if (!wrap) return;
      wrap.innerHTML = "";
      this.prefs.maLines.forEach((ma, idx) => {
        const row = document.createElement("div");
        row.className = "cs-ma-row";
        row.innerHTML = `
          <input type="checkbox" ${ma.enabled ? "checked" : ""} aria-label="이평선 활성화">
          <select class="cs-select" data-field="type" aria-label="이평 종류">
            <option value="SMA" ${ma.type === "SMA" ? "selected" : ""}>SMA</option>
            <option value="EMA" ${ma.type === "EMA" ? "selected" : ""}>EMA</option>
            <option value="WMA" ${ma.type === "WMA" ? "selected" : ""}>WMA</option>
            <option value="VWAP" ${ma.type === "VWAP" ? "selected" : ""}>VWAP</option>
          </select>
          <input type="number" class="cs-ma-period" data-field="period" min="2" max="400" value="${ma.period}" aria-label="기간">
          <input type="color" class="cs-ma-color" data-field="color" value="${ma.color}" aria-label="선 색상">
          <select class="cs-select" data-field="width" aria-label="선 굵기">
            <option value="1" ${Number(ma.width) <= 1.2 ? "selected" : ""}>1px</option>
            <option value="1.5" ${Number(ma.width) > 1.2 && Number(ma.width) < 1.9 ? "selected" : ""}>1.5px</option>
            <option value="2" ${Number(ma.width) >= 1.9 && Number(ma.width) < 2.5 ? "selected" : ""}>2px</option>
            <option value="3" ${Number(ma.width) >= 2.5 ? "selected" : ""}>3px</option>
          </select>
          <select class="cs-select" data-field="lineStyle" aria-label="선 스타일">
            <option value="solid" ${ma.lineStyle === "solid" ? "selected" : ""}>실선</option>
            <option value="dashed" ${ma.lineStyle === "dashed" ? "selected" : ""}>파선</option>
            <option value="dotted" ${ma.lineStyle === "dotted" ? "selected" : ""}>점선</option>
          </select>
          <button type="button" class="cs-ma-del" title="삭제" aria-label="이평선 삭제">&times;</button>
        `;

        const chk = row.querySelector('input[type="checkbox"]');
        chk.addEventListener("change", () => {
          ma.enabled = chk.checked;
          savePrefs(this.prefs);
          this._recomputeAndRender();
        });
        row.querySelectorAll("[data-field]").forEach((ctrl) => {
          ctrl.addEventListener("change", () => {
            const field = ctrl.dataset.field;
            if (field === "period") {
              ma.period = Math.max(2, Math.min(400, Number(ctrl.value) || 20));
              ctrl.value = ma.period;
            } else if (field === "width") {
              ma.width = Number(ctrl.value) || 1.5;
            } else {
              ma[field] = ctrl.value;
            }
            savePrefs(this.prefs);
            this._recomputeAndRender();
          });
        });
        row.querySelector(".cs-ma-del").addEventListener("click", () => {
          if (this.prefs.maLines.length <= 1) return;
          this.prefs.maLines.splice(idx, 1);
          savePrefs(this.prefs);
          this._renderMARows();
          this._recomputeAndRender();
        });
        wrap.appendChild(row);
      });
    }

    async load(ticker, opts = {}) {
      if (ticker) this.ticker = ticker;
      if (opts.targetDate !== undefined) this.targetDate = opts.targetDate;
      if (opts.stopLoss !== undefined) this.stopLoss = opts.stopLoss;
      if (opts.targetPrice !== undefined) this.targetPrice = opts.targetPrice;
      this.zoomRange = null;

      this._el("stock-name").textContent = `${this.ticker} 불러오는 중...`;
      this._el("hud-ohlcv").textContent = "주가 및 투자자 수급 데이터 조회 중...";

      try {
        const payload = await global.AIOSApi.fetchChartData(this.ticker, {
          targetDate: this.targetDate,
          days: 600,
          syncFlow: true,
        });
        this._applyPayload(payload);
      } catch (err) {
        this._el("stock-name").textContent = `${this.ticker} 로드 실패`;
        this._el("hud-ohlcv").textContent = `오류: ${err.message}`;
        console.error("Chart load error:", err);
      }
    }

    _applyPayload(payload) {
      this.rawData = payload;
      const meta = payload.meta || {};
      this._el("stock-name").textContent = meta.company_name || this.ticker;
      this._el("stock-code").textContent = `${this.ticker}${meta.market ? " · " + meta.market : ""}`;

      const priceEl = this._el("stock-price");
      const chg = Number(meta.latest_change_pct || 0);
      priceEl.textContent = `${Math.round(meta.latest_close || 0).toLocaleString()}원 (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)`;
      priceEl.className = `cs-price-readout ${chg > 0 ? "cs-price-up" : chg < 0 ? "cs-price-down" : "cs-price-flat"}`;

      this._el("date-badge").textContent = `기준일 ${meta.latest_date || "-"}`;
      const flowBadge = this._el("flow-status-badge");
      if (meta.flow_status === "synced") {
        flowBadge.className = "badge badge-success";
        flowBadge.textContent = "🔄 실수급 자동복구 완료";
      } else if (meta.flow_status === "cached") {
        flowBadge.className = "badge badge-success";
        flowBadge.textContent = "🟢 실수급 연동";
      } else if (meta.flow_status === "partial") {
        flowBadge.className = "badge badge-info";
        flowBadge.textContent = "🟡 수급 부분연동";
      } else {
        flowBadge.className = "badge badge-danger";
        flowBadge.textContent = "⚠️ 수급 미제공";
      }

      this._el("status-meta").textContent = `총 ${meta.total_bars || 0}봉 로드 (워밍업 포함) · ${meta.sector || "섹터 미분류"}`;
      this._recomputeAndRender();
    }

    _recomputeAndRender() {
      if (!this.rawData || !this.rawData.points) return;
      const TI = global.TechnicalIndicators;
      this.resampledPoints = TI.resampleOHLCV(this.rawData.points, this.prefs.timeframe);
      this.computedMAs = this.prefs.maLines
        .filter((ma) => ma.enabled)
        .map((ma) => ({
          ...ma,
          label: `${ma.type}${ma.period}`,
          values: TI.computeMA(this.resampledPoints, { type: ma.type, period: ma.period }),
        }));
      this._renderChart(true);
    }

    _getInitialZoomIndices(pts) {
      const n = pts.length;
      if (n === 0) return [0, 0];
      let bars = 126; // 6M default daily
      const tf = this.prefs.timeframe;
      const mult = tf === "W" ? 0.22 : tf === "M" ? 0.05 : 1;
      if (this.prefs.range === "3M") bars = Math.max(15, Math.round(63 * mult));
      else if (this.prefs.range === "6M") bars = Math.max(18, Math.round(126 * mult));
      else if (this.prefs.range === "1Y") bars = Math.max(24, Math.round(252 * mult));
      else if (this.prefs.range === "2Y") bars = Math.max(36, Math.round(504 * mult));
      else bars = n;

      // Never show pure warmup-only region if possible
      const firstNonWarmup = pts.findIndex((p) => !p.is_warmup);
      const minStart = firstNonWarmup >= 0 ? Math.max(0, Math.min(firstNonWarmup, n - bars)) : 0;
      const start = this.prefs.range === "ALL" ? 0 : Math.max(minStart, n - bars);
      return [start, n - 1];
    }

    _renderChart(resetZoom = false) {
      const pts = this.resampledPoints;
      if (!pts || pts.length === 0) return;
      const TI = global.TechnicalIndicators;

      if (!this.chart) {
        const canvasEl = this._el("canvas");
        this.chart = global.echarts.init(canvasEl, null, { renderer: "canvas" });
        this.chart.on("updateAxisPointer", (evt) => {
          const axesInfo = evt && evt.axesInfo;
          if (axesInfo && axesInfo.length > 0 && typeof axesInfo[0].value === "number") {
            this._updateHUD(axesInfo[0].value);
          }
        });
        canvasEl.addEventListener("mouseleave", () => {
          this._updateHUD(this.resampledPoints.length - 1);
        });
        this.chart.on("datazoom", () => {
          const opt = this.chart.getOption();
          if (opt && opt.dataZoom && opt.dataZoom[0]) {
            const dz = opt.dataZoom[0];
            const s = Math.max(0, Math.round(((dz.start ?? 0) / 100) * (this.resampledPoints.length - 1)));
            const e = Math.min(this.resampledPoints.length - 1, Math.round(((dz.end ?? 100) / 100) * (this.resampledPoints.length - 1)));
            this.zoomRange = { startIndex: s, endIndex: e };
            this._updateFlowStrip();
            if (this.prefs.flowConfig.mode === "cumulative" && this.prefs.flowConfig.cumWindow === "visible") {
              this._refreshCumulativeInPlace();
            }
          }
        });

        if ("ResizeObserver" in global) {
          this.resizeObserver = new ResizeObserver(() => {
            if (this.chart) this.chart.resize();
          });
          this.resizeObserver.observe(canvasEl);
        }
      }

      if (resetZoom || !this.zoomRange) {
        const [s, e] = this._getInitialZoomIndices(pts);
        this.zoomRange = { startIndex: s, endIndex: e };
      } else {
        this.zoomRange.startIndex = Math.max(0, Math.min(pts.length - 1, this.zoomRange.startIndex));
        this.zoomRange.endIndex = Math.max(this.zoomRange.startIndex, Math.min(pts.length - 1, this.zoomRange.endIndex));
      }

      const startPct = (this.zoomRange.startIndex / Math.max(1, pts.length - 1)) * 100;
      const endPct = (this.zoomRange.endIndex / Math.max(1, pts.length - 1)) * 100;

      const dates = pts.map((p) => p.date);
      const hasSub = this.prefs.subIndicator !== "none";

      // Pane geometry
      const grids = hasSub
        ? [
            { left: 68, right: 64, top: "4%", height: "42%" },
            { left: 68, right: 64, top: "50%", height: "11%" },
            { left: 68, right: 64, top: "65%", height: "18%" },
            { left: 68, right: 64, top: "86%", height: "10%" },
          ]
        : [
            { left: 68, right: 64, top: "4%", height: "50%" },
            { left: 68, right: 64, top: "58%", height: "13%" },
            { left: 68, right: 64, top: "75%", height: "18%" },
          ];

      const xAxes = grids.map((_, idx) => ({
        type: "category",
        gridIndex: idx,
        data: dates,
        boundaryGap: true,
        axisLine: { lineStyle: { color: "rgba(148,163,184,0.22)" } },
        axisLabel: { show: idx === grids.length - 1, color: "#94a3b8", fontSize: 10 },
        axisTick: { show: idx === grids.length - 1 },
        splitLine: { show: false },
      }));

      const yAxes = [
        // 0: Price
        {
          type: this.prefs.logScale ? "log" : "value",
          gridIndex: 0,
          scale: true,
          min: this.prefs.logScale ? "dataMin" : undefined,
          splitArea: { show: false },
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
          axisLabel: {
            color: "#94a3b8",
            fontSize: 10,
            formatter: (v) => (v >= 1000 ? Math.round(v).toLocaleString() : v),
          },
        },
        // 1: Right axis on Price grid for Cumulative Flow Overlay
        {
          type: "value",
          gridIndex: 0,
          position: "right",
          scale: true,
          show: this.prefs.overlays.flowOverlay !== "none",
          splitLine: { show: false },
          axisLabel: {
            color: "#38bdf8",
            fontSize: 10,
            formatter: (v) => `${v.toFixed(0)}억`,
          },
        },
        // 2: Volume
        {
          type: "value",
          gridIndex: 1,
          scale: true,
          splitNumber: 2,
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.04)" } },
          axisLabel: {
            color: "#94a3b8",
            fontSize: 10,
            formatter: (v) => {
              if (this.prefs.volumeMode === "value") return `${Math.round(v)}억`;
              return v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : v;
            },
          },
        },
        // 3: Supply/Demand
        {
          type: "value",
          gridIndex: 2,
          scale: true,
          splitNumber: 3,
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
          axisLabel: {
            color: "#94a3b8",
            fontSize: 10,
            formatter: (v) => {
              const u = this.prefs.flowConfig.unit;
              if (u === "vol_ratio") return `${v.toFixed(1)}%`;
              if (u === "shares") return Math.abs(v) >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : Math.abs(v) >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : v;
              return `${v.toFixed(0)}억`;
            },
          },
        },
      ];

      if (this.prefs.flowConfig.mode === "foreign_ratio") {
        // Extra right axis on Grid 2 for foreign_hold_ratio %
        yAxes.push({
          type: "value",
          gridIndex: 2,
          position: "right",
          scale: true,
          splitLine: { show: false },
          axisLabel: { color: "#22d3ee", fontSize: 10, formatter: (v) => `${v.toFixed(1)}%` },
        });
      }

      const subAxisIdx = yAxes.length;
      if (hasSub) {
        yAxes.push({
          type: "value",
          gridIndex: 3,
          scale: true,
          min: this.prefs.subIndicator === "rsi" ? 0 : undefined,
          max: this.prefs.subIndicator === "rsi" ? 100 : undefined,
          splitNumber: 2,
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.04)" } },
          axisLabel: { color: "#94a3b8", fontSize: 10 },
        });
      }

      const series = [];
      const isKR = this.prefs.priceStyle === "candle_kr";
      const upColor = isKR ? "#ef4444" : "#10b981";
      const downColor = isKR ? "#3b82f6" : "#ef4444";

      // 1. Price Series
      const markLineData = [];
      const markPointData = [];

      if (this.prefs.overlays.pivot) {
        const pivots = pts.filter((p) => p.pivot_price !== null && p.pivot_price !== undefined);
        if (pivots.length > 0) {
          const latestPivot = pivots[pivots.length - 1].pivot_price;
          markLineData.push({
            yAxis: latestPivot,
            name: "피봇 돌파선",
            lineStyle: { color: "#10b981", type: "dashed", width: 1.5 },
            label: { formatter: `피봇 ${Math.round(latestPivot).toLocaleString()}원`, color: "#34d399", fontSize: 10 },
          });
        }
      }

      if (this.prefs.overlays.stopTarget) {
        if (this.stopLoss) {
          markLineData.push({
            yAxis: this.stopLoss,
            name: "손절선",
            lineStyle: { color: "#ef4444", type: "dashed", width: 1.5 },
            label: { formatter: `손절 ${Math.round(this.stopLoss).toLocaleString()}원`, color: "#f87171", fontSize: 10 },
          });
        }
        if (this.targetPrice) {
          markLineData.push({
            yAxis: this.targetPrice,
            name: "목표선",
            lineStyle: { color: "#38bdf8", type: "dashed", width: 1.5 },
            label: { formatter: `목표 ${Math.round(this.targetPrice).toLocaleString()}원`, color: "#38bdf8", fontSize: 10 },
          });
        }
      }

      if (this.prefs.overlays.vcp) {
        pts.forEach((p, i) => {
          if (p.vcp_count > 0) {
            markPointData.push({
              name: "VCP",
              coord: [i, p.high],
              value: `V${p.vcp_count}`,
              symbolSize: 22,
              itemStyle: { color: "#f59e0b" },
              label: { fontSize: 9, color: "#000", fontWeight: "bold" },
            });
          }
        });
      }

      if (this.prefs.overlays.crosses && this.computedMAs.length >= 2) {
        const sorted = [...this.computedMAs].sort((a, b) => a.period - b.period);
        const crosses = TI.detectCrossEvents(pts, sorted[0].values, sorted[1].values);
        crosses.forEach((ev) => {
          markPointData.push({
            name: ev.type,
            coord: [ev.index, ev.price],
            value: ev.type,
            symbol: ev.type === "GC" ? "triangle" : "pin",
            symbolSize: 18,
            itemStyle: { color: ev.type === "GC" ? "#10b981" : "#ef4444" },
            label: { fontSize: 8, color: "#fff" },
          });
        });
      }

      if (this.prefs.priceStyle === "line") {
        series.push({
          name: "종가",
          type: "line",
          xAxisIndex: 0,
          yAxisIndex: 0,
          showSymbol: false,
          lineStyle: { color: "#38bdf8", width: 2 },
          data: pts.map((p) => (this.prefs.logScale && p.close <= 0 ? null : p.close)),
          markLine: markLineData.length ? { symbol: "none", silent: true, data: markLineData } : undefined,
          markPoint: markPointData.length ? { data: markPointData } : undefined,
        });
      } else {
        // ECharts Candlestick strictly uses [open, close, low, high]!
        series.push({
          name: "주가",
          type: "candlestick",
          xAxisIndex: 0,
          yAxisIndex: 0,
          data: pts.map((p) => [p.open, p.close, p.low, p.high]),
          itemStyle: {
            color: upColor,
            color0: downColor,
            borderColor: upColor,
            borderColor0: downColor,
          },
          markLine: markLineData.length ? { symbol: "none", silent: true, data: markLineData } : undefined,
          markPoint: markPointData.length ? { data: markPointData } : undefined,
        });
      }

      // 2. Moving Averages
      for (const ma of this.computedMAs) {
        series.push({
          name: ma.label,
          type: "line",
          xAxisIndex: 0,
          yAxisIndex: 0,
          showSymbol: false,
          smooth: false,
          connectNulls: false,
          lineStyle: { color: ma.color, width: ma.width, type: ma.lineStyle },
          itemStyle: { color: ma.color },
          data: ma.values,
        });
      }

      // 3. Bollinger Bands
      if (this.prefs.overlays.bollinger) {
        const bb = TI.computeBollingerBands(pts, 20, 2);
        series.push(
          {
            name: "BB 상단",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            showSymbol: false,
            lineStyle: { color: "rgba(56,189,248,0.65)", width: 1, type: "dashed" },
            data: bb.upper,
          },
          {
            name: "BB 하단",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            showSymbol: false,
            lineStyle: { color: "rgba(56,189,248,0.65)", width: 1, type: "dashed" },
            data: bb.lower,
          }
        );
      }

      // 4. Optional Cumulative Flow Overlay on Price Pane Right Axis
      if (this.prefs.overlays.flowOverlay !== "none") {
        const ovActor = this.prefs.overlays.flowOverlay;
        const ovLabelMap = {
          foreign: "외국인 누적수급(우)",
          institution: "기관 누적수급(우)",
          major: "외인+기관 누적수급(우)",
        };
        const cumData = TI.computeSupplyDemandSeries(pts, {
          mode: "cumulative",
          unit: "value_eok",
          cumWindow: "visible",
          visibleStartIndex: this.zoomRange.startIndex,
        });
        series.push({
          name: ovLabelMap[ovActor],
          type: "line",
          xAxisIndex: 0,
          yAxisIndex: 1,
          showSymbol: false,
          lineStyle: { color: "#22d3ee", width: 2 },
          areaStyle: { color: "rgba(34,211,238,0.08)" },
          data: cumData[ovActor],
        });
      }

      // 5. Volume / Value Pane
      const isValMode = this.prefs.volumeMode === "value";
      const volVals = pts.map((p) => (isValMode ? Number((Number(p.value || 0) / 1e8).toFixed(1)) : Number(p.volume || 0)));
      series.push({
        name: isValMode ? "거래대금(억)" : "거래량",
        type: "bar",
        xAxisIndex: 1,
        yAxisIndex: 2,
        data: pts.map((p, i) => ({
          value: volVals[i],
          itemStyle: {
            color: p.close >= p.open ? (isKR ? "rgba(239,68,68,0.6)" : "rgba(16,185,129,0.6)") : (isKR ? "rgba(59,130,246,0.6)" : "rgba(239,68,68,0.6)"),
          },
        })),
      });
      if (this.prefs.showVolMA) {
        const vMa5 = TI.computeSMA(volVals, 5);
        const vMa20 = TI.computeSMA(volVals, 20);
        series.push(
          { name: "거래량MA5", type: "line", xAxisIndex: 1, yAxisIndex: 2, showSymbol: false, lineStyle: { color: "#f59e0b", width: 1.2 }, data: vMa5 },
          { name: "거래량MA20", type: "line", xAxisIndex: 1, yAxisIndex: 2, showSymbol: false, lineStyle: { color: "#a855f7", width: 1.2 }, data: vMa20 }
        );
      }

      // 6. Supply & Demand Pane (Multi-View)
      const fc = this.prefs.flowConfig;
      const flowSeriesData = TI.computeSupplyDemandSeries(pts, {
        mode: fc.mode,
        unit: fc.unit,
        cumWindow: fc.cumWindow,
        visibleStartIndex: this.zoomRange.startIndex,
        rollingWindow: fc.rollingWindow,
        aggType: fc.aggType,
      });

      const actorDefs = [
        { key: "foreign", name: "외국인", color: "#f43f5e" },
        { key: "institution", name: "기관", color: "#fbbf24" },
        { key: "individual", name: "개인", color: "#60a5fa" },
        { key: "major", name: "외인+기관", color: "#c084fc" },
      ];

      let dualMarkArea = undefined;
      if (fc.highlightDualBuy) {
        const blocks = TI.detectDualBuyingBlocks(pts);
        if (blocks.length > 0) {
          dualMarkArea = {
            silent: true,
            itemStyle: { color: "rgba(16, 185, 129, 0.12)" },
            data: blocks.map(([sIdx, eIdx]) => [{ xAxis: sIdx }, { xAxis: eIdx }]),
          };
        }
      }

      let attachedMarkArea = false;
      const isLineFlow = fc.mode === "cumulative" || fc.mode === "rolling";
      actorDefs.forEach((ad) => {
        if (!fc.actors[ad.key]) return;
        const sObj = {
          name: ad.name,
          type: isLineFlow ? "line" : "bar",
          xAxisIndex: 2,
          yAxisIndex: 3,
          showSymbol: false,
          lineStyle: isLineFlow ? { color: ad.color, width: 2 } : undefined,
          itemStyle: { color: ad.color },
          data: flowSeriesData[ad.key],
        };
        if (!attachedMarkArea && dualMarkArea) {
          sObj.markArea = dualMarkArea;
          attachedMarkArea = true;
        }
        series.push(sObj);
      });

      if (fc.mode === "foreign_ratio") {
        series.push({
          name: "외국인 지분율(%)",
          type: "line",
          xAxisIndex: 2,
          yAxisIndex: 4,
          showSymbol: false,
          lineStyle: { color: "#22d3ee", width: 2 },
          data: flowSeriesData.foreign_hold_ratio,
        });
      }

      // 7. Optional 4th Sub-Indicator Pane
      if (hasSub) {
        const subX = 3;
        if (this.prefs.subIndicator === "rsi") {
          series.push({
            name: "RSI(14)",
            type: "line",
            xAxisIndex: subX,
            yAxisIndex: subAxisIdx,
            showSymbol: false,
            lineStyle: { color: "#38bdf8", width: 1.5 },
            data: TI.computeRSI(pts, 14),
            markLine: {
              symbol: "none",
              silent: true,
              lineStyle: { color: "rgba(255,255,255,0.22)", type: "dashed" },
              data: [{ yAxis: 70 }, { yAxis: 30 }],
            },
          });
        } else if (this.prefs.subIndicator === "macd") {
          const macd = TI.computeMACD(pts, 12, 26, 9);
          series.push(
            {
              name: "MACD Hist",
              type: "bar",
              xAxisIndex: subX,
              yAxisIndex: subAxisIdx,
              data: macd.histogram.map((v) => ({
                value: v,
                itemStyle: { color: v !== null && v >= 0 ? "rgba(239,68,68,0.65)" : "rgba(59,130,246,0.65)" },
              })),
            },
            { name: "MACD", type: "line", xAxisIndex: subX, yAxisIndex: subAxisIdx, showSymbol: false, lineStyle: { color: "#f59e0b", width: 1.3 }, data: macd.macd },
            { name: "Signal", type: "line", xAxisIndex: subX, yAxisIndex: subAxisIdx, showSymbol: false, lineStyle: { color: "#22d3ee", width: 1.3 }, data: macd.signal }
          );
        } else if (this.prefs.subIndicator === "obv") {
          series.push({
            name: "OBV",
            type: "line",
            xAxisIndex: subX,
            yAxisIndex: subAxisIdx,
            showSymbol: false,
            lineStyle: { color: "#a855f7", width: 1.5 },
            data: TI.computeOBV(pts),
          });
        } else if (this.prefs.subIndicator === "rs") {
          series.push({
            name: "RS 점수",
            type: "line",
            xAxisIndex: subX,
            yAxisIndex: subAxisIdx,
            showSymbol: false,
            lineStyle: { color: "#10b981", width: 1.6 },
            data: pts.map((p) => p.rs_score),
          });
        }
      }

      const xAxisIndices = grids.map((_, idx) => idx);
      const option = {
        animation: false,
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis",
          axisPointer: { type: "cross", link: [{ xAxisIndex: "all" }] },
          backgroundColor: "rgba(15, 23, 42, 0.94)",
          borderColor: "rgba(148,163,184,0.28)",
          textStyle: { color: "#f8fafc", fontSize: 11 },
        },
        axisPointer: {
          link: [{ xAxisIndex: "all" }],
          label: { backgroundColor: "#1e293b" },
        },
        grid: grids,
        xAxis: xAxes,
        yAxis: yAxes,
        dataZoom: [
          { type: "inside", xAxisIndex: xAxisIndices, start: startPct, end: endPct },
          {
            type: "slider",
            xAxisIndex: xAxisIndices,
            bottom: 4,
            height: 18,
            start: startPct,
            end: endPct,
            borderColor: "rgba(255,255,255,0.1)",
            backgroundColor: "rgba(15,23,42,0.8)",
            fillerColor: "rgba(59,130,246,0.22)",
            textStyle: { color: "#94a3b8", fontSize: 10 },
          },
        ],
        series,
      };

      this.chart.setOption(option, true);
      this._updateHUD(pts.length - 1);
      this._updateFlowStrip();
    }

    _refreshCumulativeInPlace() {
      if (!this.chart || !this.resampledPoints.length) return;
      const TI = global.TechnicalIndicators;
      const pts = this.resampledPoints;
      const fc = this.prefs.flowConfig;
      const flowSeriesData = TI.computeSupplyDemandSeries(pts, {
        mode: "cumulative",
        unit: fc.unit,
        cumWindow: "visible",
        visibleStartIndex: this.zoomRange.startIndex,
      });

      const updates = [];
      const opt = this.chart.getOption();
      (opt.series || []).forEach((s) => {
        if (s.name === "외국인") updates.push({ name: "외국인", data: flowSeriesData.foreign });
        else if (s.name === "기관") updates.push({ name: "기관", data: flowSeriesData.institution });
        else if (s.name === "개인") updates.push({ name: "개인", data: flowSeriesData.individual });
        else if (s.name === "외인+기관") updates.push({ name: "외인+기관", data: flowSeriesData.major });
        else if (s.name === "외국인 누적수급(우)") {
          const ov = TI.computeSupplyDemandSeries(pts, {
            mode: "cumulative",
            unit: "value_eok",
            cumWindow: "visible",
            visibleStartIndex: this.zoomRange.startIndex,
          });
          updates.push({ name: "외국인 누적수급(우)", data: ov.foreign });
        } else if (s.name === "기관 누적수급(우)") {
          const ov = TI.computeSupplyDemandSeries(pts, {
            mode: "cumulative",
            unit: "value_eok",
            cumWindow: "visible",
            visibleStartIndex: this.zoomRange.startIndex,
          });
          updates.push({ name: "기관 누적수급(우)", data: ov.institution });
        } else if (s.name === "외인+기관 누적수급(우)") {
          const ov = TI.computeSupplyDemandSeries(pts, {
            mode: "cumulative",
            unit: "value_eok",
            cumWindow: "visible",
            visibleStartIndex: this.zoomRange.startIndex,
          });
          updates.push({ name: "외인+기관 누적수급(우)", data: ov.major });
        }
      });
      if (updates.length > 0) {
        this.chart.setOption({ series: updates }, false);
      }
    }

    _updateHUD(idx) {
      const pts = this.resampledPoints;
      if (!pts || pts.length === 0) return;
      const safeIdx = Math.max(0, Math.min(pts.length - 1, idx));
      const p = pts[safeIdx];
      const TI = global.TechnicalIndicators;

      const chg = Number(p.change_pct || 0);
      const chgCls = chg > 0 ? "cs-price-up" : chg < 0 ? "cs-price-down" : "cs-price-flat";
      const valEok = (Number(p.value || 0) / 1e8).toFixed(1);
      const forEok = (Number(p.foreign_value || 0) / 1e8).toFixed(1);
      const instEok = (Number(p.institution_value || 0) / 1e8).toFixed(1);
      const indEok = (Number(p.individual_value || 0) / 1e8).toFixed(1);

      const ohlcvEl = this._el("hud-ohlcv");
      if (ohlcvEl) {
        ohlcvEl.innerHTML = `
          <strong style="color:#fff;">${p.date}</strong>
          <span>시 <strong>${Math.round(p.open).toLocaleString()}</strong></span>
          <span>고 <strong class="cs-price-up">${Math.round(p.high).toLocaleString()}</strong></span>
          <span>저 <strong class="cs-price-down">${Math.round(p.low).toLocaleString()}</strong></span>
          <span>종 <strong class="${chgCls}">${Math.round(p.close).toLocaleString()} (${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%)</strong></span>
          <span>거래량 <strong>${Number(p.volume || 0).toLocaleString()}</strong> (${valEok}억)</span>
          <span style="border-left:1px solid rgba(255,255,255,0.12); padding-left:0.6rem;">
            외인 <strong style="color:#f43f5e;">${fmtSignedNum(Number(forEok), 1)}억</strong> ·
            기관 <strong style="color:#fbbf24;">${fmtSignedNum(Number(instEok), 1)}억</strong> ·
            개인 <strong style="color:#60a5fa;">${fmtSignedNum(Number(indEok), 1)}억</strong>
            ${p.foreign_hold_ratio !== null && p.foreign_hold_ratio !== undefined ? `· 외인지분 <strong>${p.foreign_hold_ratio}%</strong>` : ""}
          </span>
        `;
      }

      const masEl = this._el("hud-mas");
      if (masEl) {
        const maEntries = this.computedMAs.map((ma) => ({
          period: ma.period,
          label: ma.label,
          color: ma.color,
          value: ma.values[safeIdx],
        }));
        const alignment = TI.detectMATrendAlignment(maEntries);
        const alignColor = alignment === "정배열" ? "#10b981" : alignment === "역배열" ? "#ef4444" : "#f59e0b";

        const pills = maEntries
          .map((m) => {
            const disp = TI.computeDisparity(p.close, m.value);
            const dispStr = disp !== null ? ` (${disp >= 0 ? "+" : ""}${disp.toFixed(1)}%)` : "";
            const valStr = m.value !== null ? Math.round(m.value).toLocaleString() : "-";
            return `
              <span class="cs-ma-pill">
                <span class="cs-ma-dot" style="background:${m.color};"></span>
                <span>${m.label}:</span>
                <strong>${valStr}</strong>
                <span style="color:${disp >= 0 ? "#f87171" : "#60a5fa"};">${dispStr}</span>
              </span>`;
          })
          .join("");

        masEl.innerHTML = `
          <span class="badge" style="background:rgba(255,255,255,0.06); color:${alignColor}; border:1px solid ${alignColor}44;">이평 ${alignment}</span>
          ${pills}
        `;
      }
    }

    _updateFlowStrip() {
      const stripEl = this._el("flow-strip");
      if (!stripEl || !this.resampledPoints.length) return;
      const TI = global.TechnicalIndicators;
      const s = this.zoomRange ? this.zoomRange.startIndex : 0;
      const e = this.zoomRange ? this.zoomRange.endIndex : this.resampledPoints.length - 1;
      const visSum = TI.computeWindowFlowSummary(this.resampledPoints, s, e);
      const apiSummary = this.rawData && this.rawData.flow_summary ? this.rawData.flow_summary : null;
      const r20 = apiSummary && apiSummary.recent_20d ? apiSummary.recent_20d : null;

      stripEl.innerHTML = `
        <div class="cs-flow-kpi">
          <span class="cs-flow-kpi-lbl">선택구간 (${visSum.bars}봉) 외국인</span>
          <span class="cs-flow-kpi-val" style="color:${visSum.foreignEok >= 0 ? "#f87171" : "#60a5fa"};">${fmtSignedNum(visSum.foreignEok, 1)}억 원</span>
          <span class="cs-flow-kpi-sub">${fmtSignedNum(visSum.foreignShares)}주 · ${fmtStreak(visSum.foreignStreak)}</span>
        </div>
        <div class="cs-flow-kpi">
          <span class="cs-flow-kpi-lbl">선택구간 (${visSum.bars}봉) 기관</span>
          <span class="cs-flow-kpi-val" style="color:${visSum.instEok >= 0 ? "#f87171" : "#60a5fa"};">${fmtSignedNum(visSum.instEok, 1)}억 원</span>
          <span class="cs-flow-kpi-sub">${fmtSignedNum(visSum.instShares)}주 · ${fmtStreak(visSum.instStreak)}</span>
        </div>
        <div class="cs-flow-kpi">
          <span class="cs-flow-kpi-lbl">선택구간 (${visSum.bars}봉) 개인</span>
          <span class="cs-flow-kpi-val" style="color:${visSum.indivEok >= 0 ? "#f87171" : "#60a5fa"};">${fmtSignedNum(visSum.indivEok, 1)}억 원</span>
          <span class="cs-flow-kpi-sub">${fmtSignedNum(visSum.indivShares)}주</span>
        </div>
        <div class="cs-flow-kpi">
          <span class="cs-flow-kpi-lbl">외인+기관 쌍끌이 / 지분율</span>
          <span class="cs-flow-kpi-val" style="color:#34d399;">${visSum.dualBuyDays}봉 동반매수</span>
          <span class="cs-flow-kpi-sub">${visSum.latestHoldRatio !== null ? `외인 지분 ${visSum.latestHoldRatio}% (${fmtSignedNum(visSum.holdRatioDelta, 2)}%p)` : "지분율 데이터 없음"}</span>
        </div>
        <div class="cs-flow-kpi">
          <span class="cs-flow-kpi-lbl">최근 20일 누적 (일봉 기준)</span>
          <span class="cs-flow-kpi-val">${r20 ? `외 ${fmtSignedNum(r20.foreign_value / 1e8, 1)}억 / 기 ${fmtSignedNum(r20.institution_value / 1e8, 1)}억` : "-"}</span>
          <span class="cs-flow-kpi-sub">${r20 ? `20일 중 쌍끌이 ${r20.dual_buy_days}일` : ""}</span>
        </div>
      `;
    }

    dispose() {
      if (this.resizeObserver) {
        this.resizeObserver.disconnect();
        this.resizeObserver = null;
      }
      if (this.chart) {
        this.chart.dispose();
        this.chart = null;
      }
    }
  }

  global.StockChartStudio = StockChartStudio;
})(window);
