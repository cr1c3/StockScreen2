/**
 * StockScreen Dashboard API Handler
 */
window.API = {
    version: "2.0",

    async getStatus() {
        const res = await fetch('/api/status');
        return await res.json();
    },

    async getRegime() {
        const res = await fetch('/api/regime');
        return await res.json();
    },

    async getBreadthHistory() {
        const res = await fetch('/api/breadth-history');
        return await res.json();
    },

    async getStockDetail(ticker) {
        const res = await fetch(`/api/stock/${ticker}`);
        return await res.json();
    },

    async getCandles(ticker) {
        const res = await fetch(`/api/candles/${ticker}`);
        return await res.json();
    },

    async getBacktestResults() {
        const res = await fetch('/api/backtest-results');
        return await res.json();
    },

    async getStrategyResults(name) {
        const res = await fetch(`/api/strategy/${name}`);
        return await res.json();
    }
};

console.log("🚀 StockScreen API Handler Loaded: v" + window.API.version);
