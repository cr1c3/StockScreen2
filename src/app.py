import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from src.screener import StockScreener
from src.backtest_engine import BacktestEngine
import json
import os
from datetime import datetime

app = FastAPI()
screener = StockScreener()
backtester = BacktestEngine()

# 결과 저장 데이타
RESULTS_FILE = "data/latest_results.json"
BACKTEST_FILE = "data/backtest_results.json"

# 진행 상태 관리
SCREENING_PROGRESS = {"status": "idle", "current": 0, "total": 100, "message": ""}

@app.get("/")
async def get_index():
    return FileResponse("src/web/index.html")

@app.get("/api/results")
async def get_results():
    if os.path.exists(RESULTS_FILE):
        with open(RESULTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"status": "no_data", "message": "스크리닝 데이터가 없습니다."}

@app.get("/api/progress")
async def get_progress():
    return SCREENING_PROGRESS

@app.get("/api/backtest-results")
async def get_backtest_results():
    if os.path.exists(BACKTEST_FILE):
        with open(BACKTEST_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"status": "no_data", "message": "백테스트 데이터가 없습니다."}

@app.post("/api/run-screening")
async def run_screening_task(background_tasks: BackgroundTasks):
    SCREENING_PROGRESS["status"] = "running"
    SCREENING_PROGRESS["current"] = 0
    SCREENING_PROGRESS["message"] = "스크리닝 준비 중..."
    background_tasks.add_task(execute_screening)
    return {"status": "started", "message": "스크리닝이 백그라운드에서 시작되었습니다."}

@app.post("/api/run-backtest")
async def run_backtest_task(background_tasks: BackgroundTasks):
    background_tasks.add_task(execute_backtest)
    return {"status": "started", "message": "백테스트가 백그라운드에서 시작되었습니다."}

def update_progress(current, total, message):
    SCREENING_PROGRESS["current"] = current
    SCREENING_PROGRESS["total"] = total
    SCREENING_PROGRESS["message"] = message
    if current >= total:
        SCREENING_PROGRESS["status"] = "completed"

def execute_screening():
    analysis_data = screener.run_screening(limit_stocks=150, progress_cb=update_progress)
    top10 = analysis_data["top10"]
    global_sent = analysis_data["global_sentiment"]
    themes = analysis_data.get("themes", [])
    
    # 결과 포맷팅
    results = {
        "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "global_sentiment": global_sent,
        "themes": themes,
        "stocks": []
    }
    
    for s in top10:
        results["stocks"].append({
            "name": s["name"],
            "symbol": s["symbol"],
            "market": s["market"],
            "price": int(s["current_price"]),
            "current_price": int(s["current_price"]),
            "rs_score": round(s["rs_score"], 2),
            "final_score": round(s["final_score"], 2),
            "ai_reason": s["ai_reason"],
            "stop_loss": int(s["stop_loss"]),
            "target_price": int(s["target_price"]),
            "market_cap": s.get("market_cap", 0),
            "breakout_ma": s.get("breakout_ma", "-"),
            "breakout_price": s.get("breakout_price", 0),
            "breakout_yield": s.get("breakout_yield", 0.0),
            "pattern": s.get("pattern", "-"),
            "is_inst_buying": s.get("is_inst_buying", False),
            "is_foreign_buying": s.get("is_foreign_buying", False)
        })
    
    with open(RESULTS_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=4)

def execute_backtest():
    report = backtester.run_backtest()
    with open(BACKTEST_FILE, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=4)

@app.on_event("startup")
async def startup_event():
    import asyncio

    def _startup_sync():
        print("\n" + "="*60)
        print(" 🚀 [Startup] 시스템 가동 및 데이터 최신화 시작")
        print("="*60)

        # 1. 주가 데이터 증분 동기화
        print("\n[Step 1/2] 주가 데이터 증분 동기화 진행 중...")
        try:
            from src.sync_manager import SyncManager
            sync = SyncManager()
            sync.sync_all()
        except Exception as e:
            print(f"❌ [Startup] 동기화 실패: {e}")

        # 2. 초기 스크리닝 실행
        print("\n[Step 2/2] 초기 섹터/종목 분석(스크리닝) 수행 중...")
        try:
            execute_screening()
            print("✅ [Startup] 초기 분석 완료. 대시보드가 준비되었습니다.")
        except Exception as e:
            print(f"❌ [Startup] 초기 분석 실패: {e}")

        print("\n" + "="*60)
        print(" 🎉 [Startup] 모든 준비 완료! (Server Ready)")
        print("="*60 + "\n")

    # 블로킹 작업을 별도 스레드에서 비동기로 실행 (이벤트 루프를 막지 않음)
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _startup_sync)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
