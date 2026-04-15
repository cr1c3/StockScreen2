import os
import glob
import re

INLINE_TEMPLATE_LITERAL = """
            // 템플릿 CSS 인라인 강제 주입 (캐시 무시용)
            let html = `
                <div style="display:flex; flex-direction:column; gap:1.2rem; width:100%; background:rgba(15,23,42,0.8); border-radius:1rem; padding:1.5rem; border:1px solid rgba(255,255,255,0.1); box-shadow:0 10px 25px rgba(0,0,0,0.3);">
                    <div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid rgba(255,255,255,0.2); padding-bottom:0.8rem;">
                        <h3 style="margin:0; color:#60A5FA; font-size:1.3rem; font-weight:800;">
                            ${data.name} <span style="font-size:0.9rem; color:#94a3b8;">(${data.ticker})</span>
                        </h3>
                        <span style="font-size:0.85rem; color:#94a3b8; background:rgba(255,255,255,0.1); padding:0.3rem 0.6rem; border-radius:0.5rem; white-space:nowrap;">업데이트: ${data.date}</span>
                    </div>
                    <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(140px, 1fr)); gap:1rem;">
            `;
            
            for (const [key, value] of Object.entries(data.metrics)) {
                let colorStyle = "";
                let valStr = String(value);
                if (valStr.includes("-") && !valStr.includes("원") && !valStr.includes("주")) colorStyle = "color:#ef4444;";
                else if (valStr.includes("%") && !valStr.includes("-") && valStr !== "0.00%") colorStyle = "color:#10b981;";
                
                html += `
                        <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.15); border-radius:0.8rem; padding:1rem; display:flex; flex-direction:column; gap:0.5rem; box-shadow: inset 0 0 10px rgba(0,0,0,0.1);">
                            <div style="font-size:0.8rem; color:#cbd5e1; font-weight:600;">${key}</div>
                            <div style="font-size:1.1rem; color:#f8fafc; font-weight:800; font-family:monospace; word-break:break-word; line-height:1.2;" style="${colorStyle}">${value}</div>
                        </div>
                `;
            }
            
            html += `
                    </div>
                </div>
            `;
"""

for fp in glob.glob("/Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/templates/*.html"):
    with open(fp, "r", encoding="utf-8") as f:
        content = f.read()

    # JS 코드 내부의 기존 html 조립 부분을 정규식으로 찾아서 인라인 스타일 버전으로 통째로 교체합니다.
    # 기존 코드:
    # let html = `
    #    <div class="summary-card">...</div>
    # `;
    
    # 정규식 패턴: let html = ` 부터 html += ` </div> </div> `; 부분까지 모두 잡기
    
    # 더 안전하게, 직접 문자열 치환
    if 'let html = `' in content:
        start_idx = content.find('let html = `')
        end_idx = content.find('            container.innerHTML = html;', start_idx)
        
        if start_idx != -1 and end_idx != -1:
            old_part = content[start_idx:end_idx]
            content = content.replace(old_part, INLINE_TEMPLATE_LITERAL)

    with open(fp, "w", encoding="utf-8") as f:
        f.write(content)
        
    print(f"Hot-patched {fp} with INLINE CSS to force browser update!")
