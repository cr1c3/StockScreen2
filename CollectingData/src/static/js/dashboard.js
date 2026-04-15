/**
 * StockScreen Dashboard UI Manager
 */

document.addEventListener('DOMContentLoaded', () => {
    // Initialize Dashboard
    console.log("🚀 StockScreen Dashboard Initializing...");
    
    // Check if we are on a page that needs charts
    const chartContainer = document.getElementById('chart-container');
    if (chartContainer) {
        // We'll initialize charts when a stock is selected
    }

    // Tab Management handled entirely in index.html now
});

function setupTabs() {
    const tabs = document.querySelectorAll('.nav-link');
    tabs.forEach(tab => {
        tab.addEventListener('click', (e) => {
            if (tab.getAttribute('href').startsWith('#')) {
                e.preventDefault();
                const targetId = tab.getAttribute('href').substring(1);
                showTab(targetId);
                
                // Update active state
                tabs.forEach(t => t.classList.remove('active'));
                tab.classList.add('active');
            }
        });
    });
}

function showTab(tabId) {
    const screens = document.querySelectorAll('.dashboard-screen');
    screens.forEach(screen => {
        screen.style.display = 'none';
        screen.classList.remove('fade-in');
    });

    const target = document.getElementById(tabId);
    if (target) {
        target.style.display = 'block';
        target.classList.add('fade-in');
        
        // Custom logic per tab
        if (tabId === 'backtest-screen') {
            loadBacktestData();
        } else if (tabId === 'screener-screen') {
            // 스크리너 탭 진입 시 현재 선택된 전략으로 자동 로드
            const selector = document.getElementById('strategy-select');
            if (selector) {
                loadStrategyData(selector.value);
            }
        }
    }
}

async function loadBacktestData() {
    const container = document.getElementById('backtest-list');
    if (!container) return;
    
    container.innerHTML = '<div class="col-span-12 text-center p-5"><i class="fas fa-spinner fa-spin fa-2x"></i><p class="mt-3">백테스트 결과 불러오는 중...</p></div>';
    
    try {
        const results = await window.API.getBacktestResults();
        if (results.error) {
            container.innerHTML = '<div class="col-span-12 text-center p-5" style="color:var(--text-secondary);"><i class="fas fa-chart-bar fa-3x mb-3" style="opacity:0.4"></i><p style="font-size:1.1rem">백테스트 데이터가 없습니다</p><p style="font-size:0.85rem">"백테스트 실행" 버튼을 눌러 과거 1년치 전략 성과를 분석하세요.</p></div>';
            return;
        }
        if (!Array.isArray(results) || results.length === 0) {
            container.innerHTML = '<div class="col-span-12 text-center p-5" style="color:var(--text-secondary);"><i class="fas fa-chart-bar fa-3x mb-3" style="opacity:0.4"></i><p style="font-size:1.1rem">백테스트 데이터가 없습니다</p><p style="font-size:0.85rem">"백테스트 실행" 버튼을 눌러 과거 1년치 전략 성과를 분석하세요.</p></div>';
            return;
        }
        renderBacktestResults(results);
    } catch (e) {
        container.innerHTML = `<div class="col-span-12 text-center p-5 text-red">백테스트 로드 실패: ${e.message}</div>`;
    }
}

async function runBacktest() {
    const btn = document.getElementById('run-backtest-btn');
    const container = document.getElementById('backtest-list');
    if (!btn || !container) return;

    btn.disabled = true;
    btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> 분석 실행 중...';
    container.innerHTML = '<div class="col-span-12 text-center p-5"><i class="fas fa-spinner fa-spin fa-2x"></i><p class="mt-3">과거 1년치 데이터 분석 중...<br><span style="font-size:0.8rem;opacity:0.7">요청되는 데이터양에 따라 2~5분 소요됩니다.</span></p></div>';

    try {
        const res = await fetch('/api/run-backtest', { method: 'POST' });
        const data = await res.json();
        if (data.status === 'done') {
            btn.innerHTML = '<i class="fas fa-check"></i> 분석 완료';
            btn.style.background = 'linear-gradient(135deg, #10b981, #059669)';
            await loadBacktestData();
        }
    } catch (e) {
        container.innerHTML = `<div class="col-span-12 text-center p-5 text-red">실행 실패: ${e.message}</div>`;
        btn.disabled = false;
        btn.innerHTML = '<i class="fas fa-play"></i> 백테스트 실행';
    }
}

function renderBacktestResults(results) {
    const container = document.getElementById('backtest-list');
    if (!results || results.length === 0) {
        container.innerHTML = '<div class="empty">가용한 백테스트 리포트가 없습니다.</div>';
        return;
    }

    let html = '';
    results.forEach(res => {
        // Handle variations in JSON field names (BacktestEngine uses avg_roi, hit_rate, etc.)
        const strategy = res.strategy || 'Minervini VCP';
        const date = res.date || res.test_date || 'Unknown Date';
        const totalReturn = res.total_return !== undefined ? res.total_return : (res.avg_roi || 0);
        const winRate = res.win_rate !== undefined ? res.win_rate : (res.hit_rate || 0);
        const maxDrawdown = res.max_drawdown !== undefined ? res.max_drawdown : (res.avg_mdd || 0);
        const sampleCount = res.sample_count || 0;

        html += `
            <div class="glass-card mb-4" style="border-left: 4px solid var(--accent-blue);">
                <div class="d-flex justify-content-between align-items-center mb-3">
                    <div>
                        <h3 class="text-accent-blue" style="margin:0">${strategy}</h3>
                        <div style="font-size: 0.8rem; color: var(--text-secondary);">Sample Count: ${sampleCount} stocks</div>
                    </div>
                    <span class="badge-date">${date}</span>
                </div>
                <div class="stats-grid">
                    <div class="stat-item">
                        <label>Avg. Return</label>
                        <value class="${totalReturn >= 0 ? 'text-green' : 'text-red'}">${totalReturn > 0 ? '+' : ''}${totalReturn}%</value>
                    </div>
                    <div class="stat-item">
                        <label>Hit Rate</label>
                        <value>${winRate}%</value>
                    </div>
                    <div class="stat-item">
                        <label>Avg. MDD</label>
                        <value class="text-red">${maxDrawdown}%</value>
                    </div>
                </div>
            </div>
        `;
    });
    container.innerHTML = html;
}

// Charting with TradingView Lightweight Charts
let currentChart = null;
let candleSeries = null;
let volumeSeries = null;

async function initStockChart(ticker, containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    // Clear previous and set loading
    container.innerHTML = '<div class="text-center p-5 text-secondary"><i class="fas fa-spinner fa-spin"></i> 차트 데이터 로딩 중...</div>';
    
    try {
        const data = await window.API.getCandles(ticker);
        if (!data || data.length === 0) {
            container.innerHTML = '<div class="text-center p-5 text-secondary">차트 데이터가 없습니다.</div>';
            return;
        }

        container.innerHTML = '';
        
        const width = container.clientWidth || 800;
        const height = 400;

        // 라이브러리 객체 확인 (v3.8.0 기준)
        const LWC = window.LightweightCharts || LightweightCharts;
        if (!LWC) {
            throw new Error("차트 라이브러리가 로드되지 않았습니다.");
        }

        const chart = LWC.createChart(container, {
            width: width,
            height: height,
            layout: {
                background: { type: 'solid', color: '#0f172a' },
                textColor: '#94a3b8',
            },
            grid: {
                vertLines: { color: 'rgba(255, 255, 255, 0.03)' },
                horzLines: { color: 'rgba(255, 255, 255, 0.03)' },
            },
            timeScale: {
                borderColor: 'rgba(255, 255, 255, 0.1)',
                timeVisible: true,
            },
        });

        // 메서드 존재 여부 재확인
        if (typeof chart.addCandlestickSeries !== 'function') {
            throw new Error("차트 인스턴스에 addCandlestickSeries 메서드가 없습니다.");
        }

        const candleSeries = chart.addCandlestickSeries({
            upColor: '#10b981',
            downColor: '#ef4444',
            borderDownColor: '#ef4444',
            borderUpColor: '#10b981',
            wickDownColor: '#ef4444',
            wickUpColor: '#10b981',
        });

        const volumeSeries = chart.addHistogramSeries({
            color: '#3b82f6',
            priceFormat: { type: 'volume' },
            priceScaleId: 'volume', 
        });

        chart.priceScale('volume').applyOptions({
            scaleMargins: { top: 0.8, bottom: 0 },
        });

        // 데이터 적용
        candleSeries.setData(data);
        
        const volumeData = data.map(d => ({
            time: d.time,
            value: d.value || 0,
            color: d.close >= d.open ? 'rgba(16, 185, 129, 0.3)' : 'rgba(239, 68, 68, 0.3)'
        }));
        volumeSeries.setData(volumeData);
        
        chart.timeScale().fitContent();
        
        // 반응형 리사이즈
        const resizeObserver = new ResizeObserver(entries => {
            if (entries.length > 0 && entries[0].contentRect) {
                const { width, height } = entries[0].contentRect;
                if (width > 0 && height > 0) {
                    chart.applyOptions({ width, height });
                }
            }
        });
        resizeObserver.observe(container);

    } catch (e) {
        console.error("Chart Render Error:", e);
        container.innerHTML = `<div class="text-center p-5 text-red">차트 생성 실패: ${e.message}</div>`;
    }
}

function window_initStockChart(ticker, containerId) {
    return initStockChart(ticker, containerId);
}
window.initStockChart = initStockChart;

// Screener Management
function setupScreener() {
    const selector = document.getElementById('strategy-select');
    if (!selector) return;

    selector.addEventListener('change', (e) => {
        loadStrategyData(e.target.value);
    });
}

async function loadStrategyData(strategyName) {
    const tbody = document.getElementById('screener-tbody');
    if (!tbody) return;

    // Show loading state
    tbody.innerHTML = '<tr><td colspan="6" class="text-center p-5"><div class="loading">항목을 불러오는 중...</div></td></tr>';

    try {
        const data = await window.API.getStrategyResults(strategyName);
        renderScreenerTable(data.stocks);
    } catch (e) {
        console.error("Strategy load error:", e);
        tbody.innerHTML = `<tr><td colspan="6" class="text-center p-5 text-red">데이터 로드 실패: ${e.message}</td></tr>`;
    }
}

function renderScreenerTable(stocks) {
    const tbody = document.getElementById('screener-tbody');
    if (!tbody || !stocks) return;

    if (stocks.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="text-center p-5">해당 전략에 검색된 종목이 없습니다.</td></tr>';
        return;
    }

    let html = '';
    stocks.forEach(stock => {
        const rank = stock.Rank || '-';
        const name = stock.Name || 'Unknown';
        const ticker = stock.Ticker || '';
        const sector = stock.Sector || '-';
        
        // 가격 처리: Close_Num(숫자) -> Close(문자열/숫자) -> Value1(백업)
        let rawPrice = stock.Close_Num !== undefined ? stock.Close_Num : (stock.Close || 0);
        if (typeof rawPrice === 'string') {
            // "16,120 원" 같은 문자열에서 숫자만 추출
            rawPrice = parseFloat(rawPrice.replace(/[^0-9.-]+/g, "")) || 0;
        }
        const price = rawPrice > 0 ? `${Math.round(rawPrice).toLocaleString()} 원` : (stock.Value1 || '-');

        // 등락률 처리: ROC_20_Str -> ROC_20 -> Value2
        let roc = stock.ROC_20_Str || stock.ROC_20 || (stock.Value2 && stock.Value2.includes('%') ? stock.Value2 : '0.0%');
        if (typeof roc === 'number') {
            roc = `${roc.toFixed(1)}%`;
        } else if (!roc.includes('%') && !isNaN(parseFloat(roc))) {
            roc = `${parseFloat(roc).toFixed(1)}%`;
        }
        
        // 점수 처리: Score -> Momentum_Score -> swing_score -> Value3
        let score = stock.Score !== undefined ? stock.Score : 
                    (stock.Momentum_Score !== undefined ? stock.Momentum_Score : 
                    (stock.swing_score !== undefined ? stock.swing_score : 
                    (stock.Value3 || '0')));
        
        // 점수가 문자열("85.5점")인 경우 숫자만 추출
        if (typeof score === 'string' && score.includes('점')) {
            score = parseFloat(score.replace(/[^0-9.-]+/g, "")) || 0;
        }

        const isNegative = typeof roc === 'string' && roc.includes('-');

        html += `
            <tr onclick="showStockDetail('${ticker}')" class="fade-in">
                <td class="text-center">#${rank}</td>
                <td>
                    <div class="fw-bold">${name}</div>
                    <div class="text-xs text-secondary">${ticker}</div>
                </td>
                <td><span class="badge-sector">${sector}</span></td>
                <td class="font-mono">${price}</td>
                <td class="font-mono ${isNegative ? 'text-red' : 'text-green'}">${roc}</td>
                <td><div class="score-badge">${score}</div></td>
            </tr>
        `;
    });
    tbody.innerHTML = html;
}
