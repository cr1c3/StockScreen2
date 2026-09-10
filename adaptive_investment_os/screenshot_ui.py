from playwright.sync_api import sync_playwright
import time

def take_screenshots():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        
        # Load the index
        page.goto("http://localhost:8000")
        time.sleep(2)  # Wait for JS to render and fetch
        page.screenshot(path="dashboard_new.png")
        
        # Click Market Health
        page.evaluate("switchTab('health')")
        time.sleep(1)
        page.screenshot(path="health_new.png")
        
        # Click Narrative Engine
        page.evaluate("switchTab('narrative')")
        time.sleep(1)
        page.screenshot(path="narrative_new.png")

        # Click Screener
        page.evaluate("switchTab('screen')")
        time.sleep(1)
        page.screenshot(path="screener_new.png")
        
        # Click Backtest
        page.evaluate("switchTab('backtest')")
        time.sleep(1)
        page.screenshot(path="backtest_new.png")

        browser.close()
        print("Screenshots saved.")

if __name__ == "__main__":
    take_screenshots()
