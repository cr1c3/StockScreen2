/**
 * AIOS API Client & Safe HTML Helpers
 */
(function (global) {
  const API_BASE = global.location ? global.location.origin : "";

  function escapeHtml(text) {
    if (text === null || text === undefined) return "";
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  /**
   * Safely render untrusted text/HTML into an element using native Element.setHTML
   * when available, falling back to strict plain-text + newline formatting.
   */
  function safeSetHTML(el, rawText) {
    if (!el) return;
    const text = rawText === null || rawText === undefined ? "" : String(rawText);
    if ("setHTML" in Element.prototype) {
      el.setHTML(escapeHtml(text).replace(/\n/g, "<br>"), {
        sanitizer: {
          elements: ["br", "p", "b", "strong", "em", "span"],
          attributes: ["class"],
        },
      });
    } else {
      el.textContent = text;
    }
  }

  async function fetchJson(url, options) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        if (err && err.detail) detail = err.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return res.json();
  }

  async function fetchChartData(ticker, { targetDate = null, days = 360, syncFlow = true } = {}) {
    const params = new URLSearchParams();
    if (targetDate) params.set("target_date", targetDate);
    if (days) params.set("days", String(days));
    params.set("sync_flow", syncFlow ? "true" : "false");
    return fetchJson(`${API_BASE}/api/screener/chart/${encodeURIComponent(ticker)}?${params.toString()}`);
  }

  async function syncChartData(ticker) {
    return fetchJson(`${API_BASE}/api/screener/chart/${encodeURIComponent(ticker)}/sync`, {
      method: "POST",
    });
  }

  async function searchStocks(query = "", limit = 15) {
    const params = new URLSearchParams({ q: query || "", limit: String(limit) });
    return fetchJson(`${API_BASE}/api/screener/stocks/search?${params.toString()}`);
  }

  global.AIOSApi = {
    API_BASE,
    escapeHtml,
    safeSetHTML,
    fetchJson,
    fetchChartData,
    syncChartData,
    searchStocks,
  };

  // Safe registry storing candidate report payloads by key instead of embedding in HTML attributes
  global.AIOSReportRegistry = new Map();
})(window);
