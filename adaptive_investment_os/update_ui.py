import re

with open('backend/app/static/index.html', 'r', encoding='utf-8') as f:
    content = f.read()

script_match = re.search(r'(<script>.*?</script>)', content, flags=re.DOTALL)
if script_match:
    script_content = script_match.group(1)
else:
    print("Script not found")
    exit(1)

# Modify script to handle dashboard and update tab logic
script_content = script_content.replace("switchTab('health');", "switchTab('dashboard');")
script_content = script_content.replace(
    'document.getElementById("welcome-panel").style.display = "none";',
    'document.getElementById("welcome-panel").style.display = "none";\n            const dp = document.getElementById("dashboard-panel"); if(dp) dp.style.display = "none";'
)
# rewrite switchTab function body safely
new_switch_tab = """
        function switchTab(tab) {
            document.querySelectorAll(".tab-btn").forEach(btn => btn.classList.remove("active"));
            
            document.getElementById("screener-panel").style.display = "none";
            document.getElementById("backtester-panel").style.display = "none";
            document.getElementById("health-panel").style.display = "none";
            document.getElementById("narrative-panel").style.display = "none";
            const dp = document.getElementById("dashboard-panel");
            if(dp) dp.style.display = "none";
            
            document.getElementById("screener-results").style.display = "none";
            document.getElementById("backtest-results").style.display = "none";
            document.getElementById("health-results").style.display = "none";
            document.getElementById("narrative-results").style.display = "none";
            document.getElementById("welcome-panel").style.display = "none";
            
            if (tab === 'dashboard') {
                document.querySelector("[onclick=\\"switchTab('dashboard')\\"]").classList.add("active");
                if(dp) dp.style.display = "block";
                // auto fetch health if not fetched
                checkMarketHealthForDashboard();
            } else if (tab === 'health') {
                document.querySelector("[onclick=\\"switchTab('health')\\"]").classList.add("active");
                document.getElementById("health-panel").style.display = "block";
                checkMarketHealth();
            } else if (tab === 'narrative') {
                document.querySelector("[onclick=\\"switchTab('narrative')\\"]").classList.add("active");
                document.getElementById("narrative-panel").style.display = "block";
                loadNarrativePresetsList();
            } else if (tab === 'screen') {
                document.querySelector("[onclick=\\"switchTab('screen')\\"]").classList.add("active");
                document.getElementById("screener-panel").style.display = "block";
            } else if (tab === 'backtest') {
                document.querySelector("[onclick=\\"switchTab('backtest')\\"]").classList.add("active");
                document.getElementById("backtester-panel").style.display = "block";
            }
        }
        
        async function checkMarketHealthForDashboard() {
            try {
                const targetDate = document.getElementById("health-date").value;
                const res = await fetch(`${API_BASE}/api/screener/market-health?target_date=${targetDate}`);
                if (!res.ok) return;
                const data = await res.json();
                const regime = data.market_regime;
                const score = data.health_score || (data.details_json && data.details_json.health_score) || 50;
                
                document.getElementById("dash-health-score").innerText = parseFloat(score).toFixed(1);
                document.getElementById("dash-health-regime").innerText = regime;
                
                if (regime === 'Bull' || regime === 'Constructive') {
                    document.getElementById("dash-health-regime").style.color = "var(--accent-color)";
                } else if (regime === 'Risk Off') {
                    document.getElementById("dash-health-regime").style.color = "var(--accent-red)";
                }
            } catch(e) {}
        }
"""
# Replace the original switchTab function
script_content = re.sub(r'function switchTab\(tab\) \{.*?\n        \}', new_switch_tab.strip(), script_content, flags=re.DOTALL)

# Add missing DOM elements extraction logic from original HTML
original_body_match = re.search(r'<body>(.*?)<script>', content, flags=re.DOTALL)
original_body = original_body_match.group(1) if original_body_match else ""

# Extract the inner contents of the result containers to reuse them
def extract_div(div_id):
    m = re.search(rf'<div id="{div_id}"[^>]*>(.*?)</div>\s*<!-- \w+ Results Panel -->', original_body, flags=re.DOTALL)
    if not m:
        # fallback regex
        m = re.search(rf'<div id="{div_id}"[^>]*>(.*?)</div>\s*</div>\s*</main>', original_body, flags=re.DOTALL)
    if not m:
        m = re.search(rf'<div id="{div_id}"[^>]*>(.*?)</div>\s*<!--', original_body, flags=re.DOTALL)
    if not m:
        # just extract using simple matching, assuming it ends before the next result-container
        m = re.search(rf'<div id="{div_id}"[^>]*>(.*?)<div id="\w+-results"', original_body, flags=re.DOTALL)
    return m.group(1).strip() if m else ""

# Let's extract the forms
# We will just rewrite the forms entirely to fit the new top-bar layout.
# It's cleaner to rewrite the CSS and HTML structure from scratch in python.

new_html = """<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Adaptive Investment OS v6.0</title>
    <!-- Google Fonts: Inter -->
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap" rel="stylesheet">
    <!-- Chart.js CDN -->
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg-primary: #0a0c10;
            --bg-secondary: rgba(17, 22, 32, 0.6);
            --bg-panel: rgba(20, 25, 35, 0.4);
            --border-color: rgba(255, 255, 255, 0.08);
            --text-primary: #f3f4f6;
            --text-secondary: #9ca3af;
            --accent-color: #10b981; /* Emerald green */
            --accent-blue: #3b82f6; /* Electric blue */
            --accent-red: #ef4444; /* Alert red */
            --accent-purple: #8b5cf6;
            --card-glow: rgba(255, 255, 255, 0.03);
            --transition-speed: 0.3s;
        }

        * { box-sizing: border-box; margin: 0; padding: 0; }

        body {
            font-family: 'Inter', -apple-system, sans-serif;
            background-color: var(--bg-primary);
            color: var(--text-primary);
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            overflow-x: hidden;
            background-image: 
                radial-gradient(circle at 15% 50%, rgba(59, 130, 246, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 85% 30%, rgba(16, 185, 129, 0.08) 0%, transparent 40%),
                radial-gradient(circle at 50% 80%, rgba(139, 92, 246, 0.05) 0%, transparent 50%);
            background-attachment: fixed;
        }

        /* Glassmorphism Header */
        header {
            padding: 0 2rem;
            height: 70px;
            border-bottom: 1px solid var(--border-color);
            background-color: rgba(10, 12, 16, 0.7);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            display: flex;
            justify-content: space-between;
            align-items: center;
            position: sticky;
            top: 0;
            z-index: 100;
            box-shadow: 0 4px 30px rgba(0, 0, 0, 0.3);
        }

        .logo-container { display: flex; align-items: center; gap: 0.75rem; }
        .logo-icon {
            width: 34px; height: 34px; border-radius: 10px;
            background: linear-gradient(135deg, var(--accent-blue), var(--accent-color));
            display: flex; align-items: center; justify-content: center;
            font-weight: 800; color: #000; font-size: 1.2rem;
            box-shadow: 0 0 15px rgba(59, 130, 246, 0.4);
        }
        .logo-title { font-size: 1.2rem; font-weight: 700; letter-spacing: -0.02em; }
        .logo-version { font-size: 0.7rem; background: rgba(59, 130, 246, 0.15); color: var(--accent-blue); padding: 0.2rem 0.5rem; border-radius: 12px; font-weight: 600; }

        .nav-links { display: flex; gap: 0.5rem; height: 100%; align-items: center; }
        .tab-btn {
            background: none; border: none; color: var(--text-secondary);
            padding: 0.5rem 1rem; font-size: 0.9rem; font-weight: 600; cursor: pointer;
            border-radius: 8px; transition: all var(--transition-speed);
            position: relative; height: 40px;
        }
        .tab-btn:hover { color: #fff; background: rgba(255,255,255,0.05); }
        .tab-btn.active { color: #fff; background: rgba(59, 130, 246, 0.15); }
        .tab-btn.active::after {
            content: ''; position: absolute; bottom: -15px; left: 0; width: 100%; height: 3px;
            background: var(--accent-blue); border-radius: 3px 3px 0 0;
            box-shadow: 0 -2px 10px rgba(59, 130, 246, 0.5);
        }

        /* Main Workspace */
        main {
            flex: 1; padding: 2rem; max-width: 1600px; width: 100%; margin: 0 auto;
            display: flex; flex-direction: column; gap: 2rem;
        }

        .workspace-panel {
            display: none;
            animation: fadeIn 0.4s cubic-bezier(0.16, 1, 0.3, 1) forwards;
        }

        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(15px); }
            to { opacity: 1; transform: translateY(0); }
        }

        /* Glass Cards */
        .glass-card {
            background: var(--bg-panel);
            border: 1px solid var(--border-color);
            border-radius: 16px;
            padding: 1.5rem;
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.2);
            transition: transform var(--transition-speed), box-shadow var(--transition-speed);
        }
        .glass-card:hover { border-color: rgba(255,255,255,0.15); box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3); }

        /* Form Controls */
        .top-controls {
            display: flex; flex-wrap: wrap; gap: 1rem; align-items: flex-end;
            margin-bottom: 2rem; background: var(--bg-panel); padding: 1.25rem;
            border-radius: 12px; border: 1px solid var(--border-color);
        }
        .form-group { display: flex; flex-direction: column; gap: 0.5rem; flex: 1; min-width: 200px; }
        .form-group label { font-size: 0.8rem; font-weight: 500; color: var(--text-secondary); }
        .form-control {
            background: rgba(0, 0, 0, 0.3); border: 1px solid var(--border-color);
            border-radius: 8px; padding: 0.75rem; color: #fff; font-size: 0.9rem;
            transition: all var(--transition-speed); outline: none;
        }
        .form-control:focus { border-color: var(--accent-blue); box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.2); }
        
        .btn {
            background: linear-gradient(135deg, var(--accent-blue), #2563eb);
            color: white; border: none; border-radius: 8px; padding: 0.75rem 1.5rem;
            font-weight: 600; font-size: 0.9rem; cursor: pointer;
            transition: all var(--transition-speed); height: 42px;
            display: flex; align-items: center; justify-content: center; gap: 0.5rem;
            box-shadow: 0 4px 15px rgba(59, 130, 246, 0.3);
        }
        .btn:hover { transform: translateY(-2px); box-shadow: 0 6px 20px rgba(59, 130, 246, 0.4); }
        .btn:active { transform: translateY(0); }
        .btn-secondary { background: linear-gradient(135deg, var(--accent-color), #059669); box-shadow: 0 4px 15px rgba(16, 185, 129, 0.3); }
        .btn-secondary:hover { box-shadow: 0 6px 20px rgba(16, 185, 129, 0.4); }

        /* Dashboard Grid */
        .dash-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 1.5rem; margin-bottom: 2rem; }
        .dash-widget { display: flex; flex-direction: column; gap: 1rem; }
        .dash-value { font-size: 2.5rem; font-weight: 800; line-height: 1.2; }

        /* Generic Stats Grid */
        .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }
        .stat-card { background: rgba(0,0,0,0.2); border: 1px solid var(--border-color); border-radius: 12px; padding: 1.25rem; text-align: center; }
        .stat-label { font-size: 0.75rem; color: var(--text-secondary); margin-bottom: 0.5rem; font-weight: 500; }
        .stat-value { font-size: 1.5rem; font-weight: 700; color: #fff; }

        /* Tables */
        .table-responsive { width: 100%; overflow-x: auto; border: 1px solid var(--border-color); border-radius: 12px; background: rgba(0,0,0,0.2); }
        table { width: 100%; border-collapse: collapse; text-align: left; font-size: 0.85rem; }
        th { background: rgba(255,255,255,0.03); color: var(--text-secondary); font-weight: 600; padding: 1rem; border-bottom: 1px solid var(--border-color); }
        td { padding: 1rem; border-bottom: 1px solid var(--border-color); }
        tr:last-child td { border-bottom: none; }
        tr:hover td { background: rgba(255, 255, 255, 0.04); }

        /* Badges */
        .badge { display: inline-block; padding: 0.25rem 0.6rem; font-size: 0.75rem; font-weight: 600; border-radius: 6px; }
        .badge-success { background: rgba(16, 185, 129, 0.15); color: var(--accent-color); border: 1px solid rgba(16, 185, 129, 0.3); }
        .badge-danger { background: rgba(239, 68, 68, 0.15); color: var(--accent-red); border: 1px solid rgba(239, 68, 68, 0.3); }
        .badge-info { background: rgba(59, 130, 246, 0.15); color: var(--accent-blue); border: 1px solid rgba(59, 130, 246, 0.3); }
        .regime-badge { background: var(--accent-blue); color: #fff; font-weight: 700; font-size: 1rem; padding: 0.4rem 1rem; border-radius: 20px; text-transform: uppercase; }

        /* Loading */
        .loading-overlay { display: none; flex-direction: column; align-items: center; justify-content: center; gap: 1rem; padding: 5rem 0; }
        .spinner { border: 3px solid rgba(255, 255, 255, 0.05); border-top: 3px solid var(--accent-blue); border-radius: 50%; width: 32px; height: 32px; animation: spin 0.8s linear infinite; }
        @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }

        /* Modals and others preserved from original CSS */
        .modal { display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0, 0, 0, 0.8); backdrop-filter: blur(8px); z-index: 1000; align-items: center; justify-content: center; padding: 1.5rem; }
        .modal-content { background: #111827; border: 1px solid var(--border-color); border-radius: 20px; max-width: 1250px; width: 100%; max-height: 90vh; overflow-y: auto; padding: 2rem; box-shadow: 0 10px 40px rgba(0,0,0,0.8); animation: modalSlide 0.3s ease-out forwards; }
        .modal-grid { display: grid; grid-template-columns: 1.2fr 0.8fr; gap: 2rem; margin-top: 1rem; }
        @media (max-width: 1000px) { .modal-grid { grid-template-columns: 1fr; } }
        .chart-card { background: rgba(255,255,255,0.01); border: 1px solid var(--border-color); border-radius: 12px; padding: 1rem; display: flex; flex-direction: column; gap: 0.5rem; position: relative; }
        .chart-legend-custom { display: flex; flex-wrap: wrap; gap: 1rem; font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.5rem; justify-content: center; }
        .legend-item { display: flex; align-items: center; gap: 0.25rem; }
        .legend-color { width: 12px; height: 12px; border-radius: 3px; }
        @keyframes modalSlide { from { transform: translateY(20px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }
        .modal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.5rem; border-bottom: 1px solid var(--border-color); padding-bottom: 1rem; }
        .modal-title { font-size: 1.25rem; font-weight: 700; }
        .modal-close { background: none; border: none; color: var(--text-secondary); font-size: 1.5rem; cursor: pointer; }
        .report-section { margin-bottom: 1.5rem; background: rgba(255,255,255,0.02); padding: 1rem; border-radius: 8px; border-left: 3px solid var(--accent-blue); }
        .report-section-title { font-weight: 600; font-size: 0.85rem; color: var(--text-secondary); margin-bottom: 0.5rem; text-transform: uppercase; }
        .report-text { font-size: 0.95rem; line-height: 1.6; white-space: pre-wrap; color: var(--text-primary); }
        
        .halt-banner, .ok-banner { display: flex; align-items: center; gap: 1rem; border-radius: 12px; padding: 1.25rem; margin-bottom: 1.5rem; }
        .halt-banner { background: rgba(239, 68, 68, 0.15); border: 1px solid var(--accent-red); animation: pulse-glow-red 2s infinite ease-in-out; }
        .ok-banner { background: rgba(16, 185, 129, 0.15); border: 1px solid var(--accent-color); }
        @keyframes pulse-glow-red { 0% { box-shadow: 0 0 5px rgba(239, 68, 68, 0.2); } 50% { box-shadow: 0 0 20px rgba(239, 68, 68, 0.6); } 100% { box-shadow: 0 0 5px rgba(239, 68, 68, 0.2); } }
        .halt-icon, .ok-icon { font-size: 2.2rem; }
        .halt-title, .ok-title { font-weight: 700; color: #fff; font-size: 1.05rem; }
        .halt-desc, .ok-desc { font-size: 0.85rem; color: var(--text-secondary); }
        .health-header-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem; }
        .learning-question { background: rgba(255,255,255,0.02); border: 1px solid var(--border-color); border-radius: 8px; padding: 0.75rem 1rem; margin-bottom: 0.5rem; display: flex; justify-content: space-between; align-items: center; }
        .learning-answer { font-weight: bold; font-size: 0.85rem; padding: 0.2rem 0.6rem; border-radius: 4px; }
        .learning-answer.yes { background: rgba(16, 185, 129, 0.2); color: var(--accent-color); }
        .learning-answer.no { background: rgba(239, 68, 68, 0.2); color: var(--accent-red); }
        .checkbox-container { display: flex; align-items: center; gap: 0.5rem; cursor: pointer; user-select: none; }
        
        .empty-state { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 8rem 2rem; border: 1px dashed var(--border-color); border-radius: 16px; background: rgba(17, 22, 32, 0.2); color: var(--text-secondary); text-align: center; }
        .empty-state-icon { font-size: 3rem; margin-bottom: 1rem; opacity: 0.5; }
    </style>
</head>
<body>
    <header>
        <div class="logo-container">
            <div class="logo-icon">A</div>
            <div class="logo-title">Adaptive Investment OS</div>
            <div class="logo-version">v6.0</div>
        </div>
        <div class="nav-links">
            <button class="tab-btn active" onclick="switchTab('dashboard')">대시보드 (Home)</button>
            <button class="tab-btn" onclick="switchTab('health')">시장 건전성</button>
            <button class="tab-btn" onclick="switchTab('narrative')">내러티브 엔진</button>
            <button class="tab-btn" onclick="switchTab('screen')">실시간 스크리너</button>
            <button class="tab-btn" onclick="switchTab('backtest')">백테스트 스튜디오</button>
        </div>
    </header>

    <main>
        <!-- Loading Indicator -->
        <div id="loading" class="loading-overlay">
            <div class="spinner"></div>
            <div style="font-size: 0.9rem; color: var(--text-secondary);">AI 분석 및 연산 중...</div>
        </div>

        <!-- Dashboard Panel -->
        <div id="dashboard-panel" class="workspace-panel glass-card" style="display: block;">
            <div style="display:flex; justify-content:space-between; align-items:flex-end; margin-bottom:1.5rem;">
                <div>
                    <h2 style="font-size:1.8rem; font-weight:800; margin-bottom:0.5rem; color:#fff;">환영합니다! 오늘의 시장 요약입니다.</h2>
                    <p style="color:var(--text-secondary);">Adaptive Investment OS v6.0 - 모멘텀 & 변동성 포지션 조율기</p>
                </div>
                <button class="btn btn-secondary" onclick="switchTab('health')">상세 분석 시작하기 →</button>
            </div>
            
            <div class="dash-grid">
                <!-- Health Widget -->
                <div class="glass-card dash-widget" style="background: rgba(59, 130, 246, 0.05); border-left: 4px solid var(--accent-blue);">
                    <div style="color:var(--text-secondary); font-weight:600; font-size:0.9rem;">📈 종합 시장 건전성</div>
                    <div>
                        <span id="dash-health-score" class="dash-value" style="color:#fff;">--</span>
                        <span style="font-size:1rem; color:var(--text-secondary);">/ 100점</span>
                    </div>
                    <div id="dash-health-regime" style="font-weight:700; font-size:1.1rem;">상태 확인 중...</div>
                </div>
                
                <!-- Narrative Widget -->
                <div class="glass-card dash-widget" style="background: rgba(139, 92, 246, 0.05); border-left: 4px solid var(--accent-purple);">
                    <div style="color:var(--text-secondary); font-weight:600; font-size:0.9rem;">🧠 탑 내러티브 시그널</div>
                    <div>
                        <span class="dash-value" style="color:#fff;">Weak Signals</span>
                    </div>
                    <div style="font-size:0.9rem; color:var(--text-secondary); line-height:1.5;">
                        실적을 예고하는 독립 매체의 미세 신호를 상시 추적합니다. '내러티브 엔진'에서 새로운 이벤트를 분석해보세요.
                    </div>
                </div>
                
                <!-- Screener Widget -->
                <div class="glass-card dash-widget" style="background: rgba(16, 185, 129, 0.05); border-left: 4px solid var(--accent-color);">
                    <div style="color:var(--text-secondary); font-weight:600; font-size:0.9rem;">🎯 실시간 주도주 스크리닝</div>
                    <div>
                        <span class="dash-value" style="color:#fff;">VCP & RS</span>
                    </div>
                    <div style="font-size:0.9rem; color:var(--text-secondary); line-height:1.5;">
                        미너비니 8단계 및 상대강도(RS) 기반 주도주를 발굴하고 최적의 포지션 비중을 계산합니다.
                    </div>
                </div>
            </div>
        </div>

        <!-- Health Panel Workspace -->
        <div id="health-panel" class="workspace-panel">
            <div class="top-controls">
                <div class="form-group" style="flex:0.5;">
                    <label for="health-date">분석 기준일</label>
                    <input type="date" id="health-date" class="form-control" value="2026-07-03">
                </div>
                <div class="form-group" style="flex:2;">
                    <label for="macro-hypothesis">거시 가설 검증기 (Truth Detector)</label>
                    <input type="text" id="macro-hypothesis" class="form-control" placeholder="예: 금리 인하 기대감으로 바이오 섹터가 상승세이다.">
                </div>
                <button class="btn" onclick="checkMarketHealth()" style="flex:0.5;">건전성 분석</button>
                <button class="btn btn-secondary" onclick="validateMacro()" style="flex:0.5;">가설 검증</button>
            </div>
            
            <div id="health-results" class="result-container" style="display: none;">
                <!-- health contents from old html will be injected by JS or we just place them here -->
                <div id="health-halt-banner" class="halt-banner" style="display: none;"><span class="halt-icon">⚠️</span><div class="halt-text"><div class="halt-title">시스템 경고: 매매 중단 권장 (Risk Off)</div><div class="halt-desc">현재 시스템 내부 지표가 극도로 악화되어 Risk Off 단계에 진입했습니다. 모든 신규 매매 진입을 중단하십시오.</div></div></div>
                <div id="health-ok-banner" class="ok-banner" style="display: none;"><span class="ok-icon">✅</span><div class="ok-text"><div class="ok-title">시스템 상태: 매매 정상 진행 가능</div><div class="ok-desc">시스템 내부 지표가 양호한 상태를 유지하고 있습니다. 정의된 규칙에 따라 매매를 집행하십시오.</div></div></div>
                
                <div id="health-briefing-card" class="glass-card" style="background: rgba(59, 130, 246, 0.08); border-left: 4px solid var(--accent-blue); padding: 1.25rem; margin-bottom: 1.5rem;">
                    <h4 style="color: #fff; font-size: 1rem; font-weight: 700; margin-bottom: 0.5rem; display: flex; align-items: center; gap: 0.5rem;">🤖 AI Market Snapshot Briefing (Mira Engine)</h4>
                    <p id="health-briefing-text" style="font-size: 0.95rem; color: var(--text-primary); line-height: 1.6;">데이터 분석 중...</p>
                </div>
                
                <div class="health-header-row">
                    <h3 style="color: #fff; font-size:1.3rem;">시장 상태 (Regime) 분석 결과</h3>
                    <div class="regime-badge" id="health-regime-badge">Neutral</div>
                </div>

                <div class="stats-grid">
                    <div class="stat-card"><div class="stat-label">최대 포지션 비중</div><div id="health-max-pos" class="stat-value">10%</div></div>
                    <div class="stat-card"><div class="stat-label">신규 진입 제한 횟수</div><div id="health-max-entries" class="stat-value">2회</div></div>
                    <div class="stat-card"><div class="stat-label">현금 비중 가이드</div><div id="health-cash-ratio" class="stat-value">50%</div></div>
                    <div class="stat-card"><div class="stat-label">단일 리스크 버짓</div><div id="health-risk-budget" class="stat-value">0.6%</div></div>
                </div>

                <h3 style="margin-top: 1.5rem; margin-bottom: 1rem; color: #fff; font-size:1.2rem;">📊 Market Breadth (시장 빵뜨 & 유니버스 온기)</h3>
                <div class="stats-grid" style="grid-template-columns: repeat(3, 1fr);">
                    <div class="stat-card"><div class="stat-label">200일 이평선 상회 종목 비율</div><div id="breadth-ma200" class="stat-value" style="color: var(--accent-blue);">0%</div></div>
                    <div class="stat-card"><div class="stat-label">50일 이평선 상회 종목 비율</div><div id="breadth-ma50" class="stat-value" style="color: var(--accent-color);">0%</div></div>
                    <div class="stat-card"><div class="stat-label">당일 상승/하락 종목 비율 (A/D)</div><div id="breadth-ad-ratio" class="stat-value">50%</div></div>
                </div>

                <h3 style="margin-top: 2rem; margin-bottom: 1rem; color: #fff; font-size:1.2rem;">5대 내부 시장 건전성 지표</h3>
                <div class="stats-grid" style="grid-template-columns: repeat(5, 1fr);">
                    <div class="stat-card"><div class="stat-label">① Setup Density</div><div id="score-setup-density" class="stat-value" style="font-size: 1.8rem;">50</div><div class="stat-desc" id="desc-setup-density" style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">Minervini / VCP 활성 밀도</div></div>
                    <div class="stat-card"><div class="stat-label">② Breakout Quality</div><div id="score-breakout-quality" class="stat-value" style="font-size: 1.8rem;">50</div><div class="stat-desc" id="desc-breakout-quality" style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">돌파 성공률 및 실패율</div></div>
                    <div class="stat-card"><div class="stat-label">③ Strategy Stress</div><div id="score-strategy-stress" class="stat-value" style="font-size: 1.8rem;">50</div><div class="stat-desc" id="desc-strategy-stress" style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">손절 횟수 및 연속 손절</div></div>
                    <div class="stat-card"><div class="stat-label">④ Edge Confidence</div><div id="score-edge-confidence" class="stat-value" style="font-size: 1.8rem;">50</div><div class="stat-desc" id="desc-edge-confidence" style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">Win Rate, PF, Expectancy</div></div>
                    <div class="stat-card"><div class="stat-label">⑤ Leadership Breadth</div><div id="score-leadership-breadth" class="stat-value" style="font-size: 1.8rem;">50</div><div class="stat-desc" id="desc-leadership-breadth" style="font-size: 0.75rem; color: var(--text-secondary); margin-top: 0.25rem;">신고가 종목수 및 확장성</div></div>
                </div>

                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-top: 2rem;">
                    <div class="glass-card">
                        <h4 style="color: #fff; margin-bottom: 1rem; font-size:1.1rem;">Stan Weinstein Group Action (주도 업종 TOP 5)</h4>
                        <div class="table-responsive">
                            <table style="width: 100%;">
                                <thead>
                                    <tr><th style="padding: 0.5rem;">업종 섹터명</th><th style="padding: 0.5rem;">평균 RS 점수</th><th style="padding: 0.5rem;">주도 종목 수(RS 80+)</th></tr>
                                </thead>
                                <tbody id="health-sector-table-body"></tbody>
                            </table>
                        </div>
                        <div style="margin-top: 1rem; font-size: 0.8rem; color: var(--text-secondary);" id="health-weight-guide">가중치 정보 불러오는 중...</div>
                    </div>
                    <div class="glass-card">
                        <h4 style="color: #fff; margin-bottom: 1rem; font-size:1.1rem;">Self-Learning Engine (5대 자문 진단)</h4>
                        <div style="display: flex; flex-direction: column; gap: 0.5rem;">
                            <div class="learning-question">Q1. 셋업 패턴 종목수가 증가하는가? <span id="learn-q1" class="learning-answer">판단 중</span></div>
                            <div class="learning-question">Q2. 돌파 성공률이 향상되는가? <span id="learn-q2" class="learning-answer">판단 중</span></div>
                            <div class="learning-question">Q3. 손절 발생 비율이 높아지는가? <span id="learn-q3" class="learning-answer">판단 중</span></div>
                            <div class="learning-question">Q4. 리더 종목의 폭이 확대되는가? <span id="learn-q4" class="learning-answer">판단 중</span></div>
                            <div class="learning-question">Q5. 내 전략의 Edge가 개선되는가? <span id="learn-q5" class="learning-answer">판단 중</span></div>
                        </div>
                        <div id="macro-validation-display" style="margin-top: 1.5rem; padding: 1rem; background: rgba(0,0,0,0.3); border-radius: 8px; display: none;">
                            <h5 style="color: var(--accent-blue); margin-bottom: 0.5rem;">Macro Hypothesis Validation</h5>
                            <div id="macro-result-conclusion" style="font-size: 0.9rem; color: #fff; margin-bottom: 0.5rem;">가설 검증 대기 중...</div>
                            <div style="font-size: 0.8rem; color: var(--text-secondary); margin-bottom:0.75rem;">진실 탐지 점수: <span id="macro-result-score" style="color: #fff; font-weight: bold; font-size:1rem;">50/100</span></div>
                            <div id="macro-evidence-container" style="display:flex; flex-direction:column; gap:6px;"></div>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- Narrative Panel Workspace -->
        <div id="narrative-panel" class="workspace-panel">
            <div class="glass-card" style="margin-bottom: 2rem;">
                <h3 style="color:#fff; margin-bottom:1rem; font-size:1.3rem;">🧠 내러티브 시그널 17단계 AI 분석</h3>
                <div style="display:flex; gap:1.5rem; align-items:flex-start;">
                    <div style="flex:1; display:flex; flex-direction:column; gap:1rem;">
                        <div class="form-group">
                            <label for="narrative-preset-select">데모 프리셋 선택</label>
                            <select id="narrative-preset-select" class="form-control" onchange="loadNarrativePreset()">
                                <option value="">-- 직접 입력 / 프리셋 선택 --</option>
                                <option value="preset_google_publisher">1. Google Publisher Exit (Signal 92점)</option>
                                <option value="preset_nvlink_power">2. NVLink Transformer Bottleneck (Signal 88점)</option>
                                <option value="preset_google_eps">3. Google EPS 2% Beat (Noise 82점)</option>
                            </select>
                        </div>
                        <div style="display:flex; gap:1rem;">
                            <div class="form-group" style="flex:2;">
                                <label for="narrative-title">기사 제목 (Article Title)</label>
                                <input type="text" id="narrative-title" class="form-control">
                            </div>
                            <div class="form-group" style="flex:1;">
                                <label for="narrative-source">매체명 (Source)</label>
                                <input type="text" id="narrative-source" class="form-control">
                            </div>
                            <div class="form-group" style="flex:1;">
                                <label for="narrative-ticker">종목코드 (선택)</label>
                                <input type="text" id="narrative-ticker" class="form-control">
                            </div>
                        </div>
                    </div>
                    <div style="flex:1; display:flex; flex-direction:column; gap:1rem; align-self:stretch;">
                        <div class="form-group" style="flex:1;">
                            <label for="narrative-content">기사 본문 / 신호 내용</label>
                            <textarea id="narrative-content" class="form-control" style="height:100%; resize:none;"></textarea>
                        </div>
                        <button class="btn" onclick="runNarrativeAnalysis()" style="background: linear-gradient(135deg, #8b5cf6, #3b82f6); width:100%;">
                            ⚡ 서사 신호 분석 가동
                        </button>
                    </div>
                </div>
            </div>
            
            <div id="narrative-results" class="result-container" style="display:none;">
                <!-- Reused inner HTML for narrative results with minimal tweaks -->
                """ + extract_div("narrative-results") + """
            </div>
        </div>

        <!-- Screener Panel Workspace -->
        <div id="screener-panel" class="workspace-panel">
            <div class="top-controls">
                <div class="form-group"><label for="screener-date">수집 기준일</label><input type="date" id="screener-date" class="form-control"></div>
                <div class="form-group"><label for="screener-capital">투자 자산금액 (원화)</label><input type="number" id="screener-capital" class="form-control" value="10000000" step="1000000"></div>
                <div class="form-group"><label for="screener-risk">단일 리스크 한도 (%)</label><input type="number" id="screener-risk" class="form-control" value="1.0" step="0.1"></div>
                <div class="form-group checkbox-container" style="margin-bottom:0; justify-content:center; align-items:center;">
                    <input type="checkbox" id="screener-ai" checked>
                    <label for="screener-ai" style="margin-bottom:0; cursor:pointer;">DART/News 멀티 에이전트 분석</label>
                </div>
                <button class="btn" onclick="runScreener()">5대 기준 전체 조건 검색</button>
            </div>
            <div id="screener-results" class="result-container" style="display:none;">
                """ + extract_div("screener-results") + """
            </div>
        </div>

        <!-- Backtester Panel Workspace -->
        <div id="backtester-panel" class="workspace-panel">
            <div class="glass-card" style="margin-bottom:2rem;">
                <h3 style="color:#fff; margin-bottom:1rem; font-size:1.2rem;">📊 백테스트 스튜디오 설정</h3>
                <div style="display:flex; gap:2rem;">
                    <div class="form-group" style="flex:1;">
                        <label>A/B 테스트 규칙 선택</label>
                        <div id="backtest-rules" style="background: rgba(0,0,0,0.3); padding: 1rem; border-radius: 8px; border: 1px solid var(--border-color); display: flex; flex-direction: column; gap: 8px; max-height: 200px; overflow-y:auto;">
                            <!-- Checkboxes loaded dynamically -->
                        </div>
                    </div>
                    <div style="flex:1; display:flex; flex-direction:column; justify-content:space-between; gap:1rem;">
                        <div style="display:flex; gap:1rem;">
                            <div class="form-group"><label for="backtest-start">시작 날짜</label><input type="date" id="backtest-start" class="form-control"></div>
                            <div class="form-group"><label for="backtest-end">종료 날짜</label><input type="date" id="backtest-end" class="form-control"></div>
                        </div>
                        <div style="display:flex; gap:1rem;">
                            <div class="form-group"><label for="backtest-holding">보유 일수</label><input type="number" id="backtest-holding" class="form-control" value="10"></div>
                            <div class="form-group"><label for="backtest-capital">테스트 자산금액 (원)</label><input type="number" id="backtest-capital" class="form-control" value="100000000"></div>
                        </div>
                        <button class="btn btn-secondary" onclick="runBacktest()">백테스트 비교 실행</button>
                    </div>
                </div>
            </div>
            <div id="backtest-results" class="result-container" style="display:none;">
                <h3 style="margin-bottom: 1rem; color: #fff;">백테스트 A/B 시뮬레이션 결과</h3>
                <div id="compare-table-container"></div>
                
                <h3 style="margin-top: 2rem; margin-bottom: 1rem; color: #fff;">승리 전략(1위) 진입/청산 개별 기록</h3>
                <div class="table-responsive">
                    <table>
                        <thead>
                            <tr>
                                <th>종목코드</th><th>진입일</th><th>진입가</th><th>청산일</th><th>청산가</th><th>수익률 (%)</th><th>순손익 (PnL)</th><th>청산 구분</th>
                            </tr>
                        </thead>
                        <tbody id="backtest-table-body"></tbody>
                    </table>
                </div>
            </div>
        </div>

        <div id="welcome-panel" class="empty-state" style="display:none;"></div>
    </main>

    <!-- AI Report Modal Drawer -->
    <div id="report-modal" class="modal">
        <div class="modal-content glass-card" style="background:#0a0c10;">
            <div class="modal-header">
                <div class="modal-title" id="modal-ticker-title">종목 AI 분석 요약</div>
                <button class="modal-close" onclick="closeModal()">&times;</button>
            </div>
            <div id="modal-body-content"></div>
        </div>
    </div>
""" + "\n<script>\n" + script_content + "\n</script>\n</body>\n</html>"

with open('backend/app/static/index.html', 'w', encoding='utf-8') as f:
    f.write(new_html)

