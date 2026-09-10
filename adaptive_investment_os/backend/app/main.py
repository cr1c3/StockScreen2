from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import os

from app.routers import screener, backtest, broker, narrative, vnext
from app.database import engine, Base
import app.models.narrative # Create tables if not exist

# Create tables
try:
    Base.metadata.create_all(bind=engine)
except Exception as e:
    print(f"⚠️ [DB Setup] Table creation warning: {e}")

app = FastAPI(
    title="Adaptive Investment OS vNext API",
    description="개인 투자자를 위한 초고속 하이브리드 주식 스크리너 및 자금 관리 시스템 API",
    version="vNext"
)

# CORS 미들웨어 등록 (React/Next.js 연동 대비)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 라우터 등록
app.include_router(screener.router, prefix="/api")
app.include_router(backtest.router, prefix="/api")
app.include_router(broker.router)
app.include_router(narrative.router)
app.include_router(vnext.router)

# Static directory path
static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
def serve_index():
    index_file = os.path.join(static_dir, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {
        "status": "online",
        "system": "Adaptive Investment OS",
        "version": "6.0",
        "message": "static/index.html not created yet. Please create it."
    }

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
