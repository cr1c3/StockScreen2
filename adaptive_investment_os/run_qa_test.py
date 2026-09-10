import time
import os
from playwright.sync_api import sync_playwright

def run_qa():
    errors = []
    console_logs = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        
        # Capture console and page errors
        page.on("console", lambda msg: console_logs.append(f"[{msg.type}] {msg.text}"))
        page.on("pageerror", lambda exc: errors.append(f"[PageError] {exc}"))
        
        print("🔍 1. 홈 대시보드 (Home) 점검 중...")
        page.goto("http://localhost:8000")
        page.wait_for_load_state("networkidle")
        time.sleep(2)
        page.screenshot(path="qa_dashboard.png")
        
        tabs = [
            ("qas", "🎯 QAS v3.0 4-Bucket"),
            ("health", "시장 건전성"),
            ("narrative", "내러티브 엔진"),
            ("screen", "실시간 스크리너"),
            ("backtest", "백테스트 스튜디오")
        ]
        
        for tab_id, tab_name in tabs:
            print(f"🔍 2. '{tab_name}' ({tab_id}) 탭 점검 중...")
            page.evaluate(f"switchTab('{tab_id}')")
            time.sleep(2)
            page.screenshot(path=f"qa_{tab_id}.png")
            
            # 탭별 세부 기능 인터랙션 테스트
            if tab_id == "qas":
                # 테이블 첫 번째 행 클릭 테스트
                row = page.query_selector("#qas-table-body tr")
                if row:
                    row.click()
                    time.sleep(0.5)
                # 필터 버튼 클릭 테스트
                btn = page.query_selector("#qas-bucket-filters button:nth-child(2)")
                if btn:
                    btn.click()
                    time.sleep(0.5)
                    
            elif tab_id == "health":
                # 시장 건전성 지표 확인
                regime = page.inner_text("#health-regime") if page.query_selector("#health-regime") else "N/A"
                print(f"   -> 시장 레짐 상태: {regime}")
                
            elif tab_id == "screen":
                # 스크리너 버튼 존재 확인
                btn = page.query_selector("button[onclick*='runScreener']")
                print(f"   -> 스크리너 실행 버튼 감지: {'성공' if btn else '실패'}")
                
            elif tab_id == "backtest":
                # 백테스트 룰 리스트 확인
                rules = page.query_selector_all("#backtest-rules input")
                print(f"   -> 백테스트 등록 룰 수: {len(rules)}개")

        browser.close()
        
    print("\n================ QA 결과 보고서 ================")
    print(f"총 Page Error 수: {len(errors)}")
    for e in errors:
        print(f"  ❌ {e}")
        
    js_errors = [log for log in console_logs if "[error]" in log.lower()]
    print(f"총 콘솔 Error 로그 수: {len(js_errors)}")
    for log in js_errors:
        print(f"  ⚠️ {log}")
    print("================================================")

if __name__ == "__main__":
    run_qa()
