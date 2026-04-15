import os

# New CSS to append right before </style>
NEW_CSS = """
        /* --- Dynamic Summary Card UI --- */
        .summary-card {
            display: flex;
            flex-direction: column;
            gap: 1.2rem;
            width: 100%;
            background: rgba(15, 23, 42, 0.6);
            border-radius: 1rem;
            padding: 1.5rem;
            border: 1px solid rgba(255, 255, 255, 0.05);
            box-shadow: inset 0 0 20px rgba(0,0,0,0.2);
        }
        
        .summary-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
            padding-bottom: 0.8rem;
        }
        
        .summary-header h3 {
            margin: 0;
            color: #60A5FA;
            font-size: 1.3rem;
            font-weight: 800;
        }

        .summary-date {
            font-size: 0.85rem;
            color: #94a3b8;
            background: rgba(255, 255, 255, 0.1);
            padding: 0.3rem 0.6rem;
            border-radius: 0.5rem;
        }

        .summary-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
            gap: 1rem;
        }

        .metric-box {
            background: rgba(255, 255, 255, 0.03);
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-radius: 0.8rem;
            padding: 1rem;
            display: flex;
            flex-direction: column;
            gap: 0.4rem;
            transition: all 0.2s;
        }

        .metric-box:hover {
            background: rgba(255, 255, 255, 0.06);
            border-color: rgba(96, 165, 250, 0.3);
            transform: translateY(-2px);
        }

        .metric-key {
            font-size: 0.85rem;
            color: #94a3b8;
            font-weight: 600;
        }

        .metric-value {
            font-size: 1.15rem;
            color: #f8fafc;
            font-weight: 800;
            font-family: monospace;
        }
"""

# New JS to replace <script> content
NEW_JS = """<script>
    async function loadStockSummary(ticker, containerId) {
        const container = document.getElementById(containerId);
        if (container.dataset.loaded === 'true') return;
        
        container.innerHTML = '<div style="color:#94a3b8; font-size: 0.9rem; text-align:center; padding: 2rem;">⏳ 자체 빅데이터를 분석하여 요약 카드를 생성 중입니다...</div>';
        
        try {
            const res = await fetch('/api/stock/' + ticker);
            if (!res.ok) throw new Error('Network response was not ok');
            const data = await res.json();
            
            if (data.error) {
                container.innerHTML = `<div style="color:#ef4444; padding: 1rem; text-align:center;">❌ ${data.error}</div>`;
                return;
            }
            
            let html = `
                <div class="summary-card">
                    <div class="summary-header">
                        <h3>${data.name} <span style="font-size: 0.9rem; color: #94a3b8;">(${data.ticker})</span></h3>
                        <span class="summary-date">업데이트: ${data.date}</span>
                    </div>
                    <div class="summary-grid">
            `;
            
            for (const [key, value] of Object.entries(data.metrics)) {
                let colorStyle = "";
                let valStr = String(value);
                if (valStr.includes("-") && !valStr.includes("원") && !valStr.includes("주")) colorStyle = "color:#ef4444;";
                else if (valStr.includes("%") && !valStr.includes("-") && valStr !== "0.00%") colorStyle = "color:#10b981;";
                
                html += `
                    <div class="metric-box">
                        <div class="metric-key">${key}</div>
                        <div class="metric-value" style="${colorStyle}">${value}</div>
                    </div>
                `;
            }
            
            html += `
                    </div>
                </div>
            `;
            
            container.innerHTML = html;
            container.dataset.loaded = 'true';
            
        } catch (e) {
            container.innerHTML = `<div style="color:#ef4444; padding: 1rem; text-align:center;">❌ 데이터를 불러오는데 실패했습니다: ${e.message}</div>`;
        }
    }

    function toggleDetails(row, ticker) {
        const detailRow = row.nextElementSibling;
        const sumContainer = document.getElementById('summary-' + ticker);
        
        if (detailRow.style.display === 'none' || detailRow.style.display === '') {
            document.querySelectorAll('.detail-row.expanded').forEach(el => {
                if (el !== detailRow) {
                    el.classList.remove('expanded');
                    setTimeout(() => { if(!el.classList.contains('expanded')) el.style.display = 'none'; }, 400); 
                }
            });

            detailRow.style.display = 'table-row';
            setTimeout(() => { detailRow.classList.add('expanded'); }, 10);
            
            if (sumContainer) {
                loadStockSummary(ticker, 'summary-' + ticker);
            }
        } else {
            detailRow.classList.remove('expanded');
            setTimeout(() => { detailRow.style.display = 'none'; }, 400); 
        }
    }

    function toggleMetaDetails(itemDiv, ticker) {
        const detailRow = itemDiv.nextElementSibling;
        const sumContainer = document.getElementById('meta-summary-' + ticker);
        
        if (detailRow.style.display === 'none' || detailRow.style.display === '') {
            document.querySelectorAll('.meta-detail-row.expanded').forEach(el => {
                if (el !== detailRow) {
                    el.classList.remove('expanded');
                    setTimeout(() => { if(!el.classList.contains('expanded')) el.style.display = 'none'; }, 400); 
                }
            });

            detailRow.style.display = 'block';
            setTimeout(() => { detailRow.classList.add('expanded'); }, 10);
            
            if (sumContainer) {
                loadStockSummary(ticker, 'meta-summary-' + ticker);
            }
        } else {
            detailRow.classList.remove('expanded');
            setTimeout(() => { detailRow.style.display = 'none'; }, 400); 
        }
    }
</script>"""

import glob

for fp in glob.glob("/Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/templates/*.html"):
    with open(fp, "r", encoding="utf-8") as f:
        content = f.read()

    # Apply CSS
    if "/* --- Dynamic Summary Card UI --- */" not in content:
        content = content.replace("</style>", NEW_CSS + "\n    </style>")
    
    # Replace iframe containers with summary containers
    content = content.replace('class="iframe-container"', 'class="summary-container" style="flex:2.5;"')
    content = content.replace('id="iframe-', 'id="summary-')
    content = content.replace('id="meta-iframe-', 'id="meta-summary-')
    content = content.replace('<iframe src="', '<!-- Removed iframe -->')
    content = content.replace('</iframe>', '')

    # Remove the 💡 warning text about Daum Finance Iframe
    content = content.replace('<p style="margin-top:2rem; font-size: 0.85rem; color:#94a3b8; line-height: 1.5;">💡 오른쪽 실시간 차트 패널에서 <b>시가총액, PER, 외국인 소진율</b> 등 종합 증권 포털 제공 세부 현황을 즉시 확인할 수 있습니다.</p>', '')
    
    # Replace scripts
    import re
    content = re.sub(r'<script>.*?</script>', NEW_JS, content, flags=re.DOTALL)
    
    with open(fp, "w", encoding="utf-8") as f:
        f.write(content)
        
    print(f"Updated {fp}")
