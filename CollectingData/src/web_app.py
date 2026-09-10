from __future__ import annotations
import os
import json
import polars as pl
import pandas as pd
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.templating import Jinja2Templates
from datetime import datetime, date
import sys

# 프로젝트 root 및 통합 데이터 경로 설정
from config import DATA_DIR, SAVE_FORMAT
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT_DIR = os.path.dirname(BASE_DIR)
ROOT_DATA_DIR = os.path.join(ROOT_DIR, "data")

# 프로젝트 root를 모듈 경로에 추가
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# ==================== 스마트 갱신 판단 ====================

def _get_market_data_date() -> date | None:
    """
    krx_market_3years.parquet의 최신 데이터 날짜를 반환합니다.
    파일이 없거나 읽기 실패 시 None 반환.
    """
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    if not os.path.exists(market_path):
        return None
    try:
        df = pl.read_parquet(market_path).select(pl.col("Date").max())
        max_date = df.item()
        return pd.to_datetime(max_date).date()
    except Exception:
        return None

def _get_strategy_json_date() -> date | None:
    """
    market_regime.json의 date 필드를 읽어 전략 결과 기준일을 반환합니다.
    """
    regime_path = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")
    if not os.path.exists(regime_path):
        return None
    try:
        with open(regime_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        raw = data.get("date", "")
        return pd.to_datetime(raw).date() if raw else None
    except Exception:
        return None

def _is_latest_trading_day(data_date: date | None) -> bool:
    """
    data_date가 '오늘 또는 가장 최근 영업일'과 같은지 판단합니다.
    주말/휴일 및 당일 장 마감 전 상황을 고려합니다.
    """
    if data_date is None:
        return False
    
    from datetime import timedelta
    now = datetime.now()
    today = now.date()
    weekday = today.weekday()  # 0=월, 5=토, 6=일
    
    # 한국 주식 시장 마감(15:30) 후 데이터 갱신 여유분으로 16시 기준 설정
    market_closed = now.hour >= 16
    
    if weekday == 5:      # 토요일 -> 금요일 데이터 최신
        latest_trading_day = today - timedelta(days=1)
    elif weekday == 6:    # 일요일 -> 금요일 데이터 최신
        latest_trading_day = today - timedelta(days=2)
    elif weekday == 0:    # 월요일 -> 장 마감 전이면 금요일 데이터 최신
        if market_closed:
            latest_trading_day = today
        else:
            latest_trading_day = today - timedelta(days=3)
    else:                 # 화~금요일 -> 장 마감 전이면 어제 데이터 최신
        if market_closed:
            latest_trading_day = today
        else:
            latest_trading_day = today - timedelta(days=1)
            
    return data_date >= latest_trading_day


# ==================== DATA CACHE ====================
GLOBAL_MARKET_DF = None
GLOBAL_SECTOR_DF = None
GLOBAL_FUNDAMENTAL_DF = None
IS_UPDATING = False


def load_all_data():
    global GLOBAL_MARKET_DF, GLOBAL_SECTOR_DF, GLOBAL_FUNDAMENTAL_DF
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    fund_path   = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")

    try:
        GLOBAL_SECTOR_DF = pl.read_parquet(sector_path)
        if os.path.exists(fund_path):
            GLOBAL_FUNDAMENTAL_DF = pl.read_parquet(fund_path)
        GLOBAL_MARKET_DF = pl.read_parquet(market_path)
        print("✅ [Web App] 3대 Parquet 데이터 메모리 로딩 완료")
    except Exception as e:
        print(f"❌ [Web App] 데이터 로드 실패: {e}")


# ==================== STARTUP (lifespan) ====================
@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI v0.93+ 권장 방식 (on_event 대체)"""
    import asyncio
    import time

    def _startup_background():
        global IS_UPDATING
        IS_UPDATING = True
        start_t = time.time()
        today = date.today()

        print("\n" + "="*60)
        print(" 🚀 [CollectingData Pipeline] 시작")
        print("="*60)

        try:
            # ──────────────────────────────────────────────────────
            # Step 1. 스마트 갱신 판단: 오늘 이미 수집됐으면 스킵
            # ──────────────────────────────────────────────────────
            market_date   = _get_market_data_date()
            strategy_date = _get_strategy_json_date()

            data_is_fresh     = _is_latest_trading_day(market_date)
            strategy_is_fresh = _is_latest_trading_day(strategy_date)

            if data_is_fresh:
                print(f"✅ [Skip] 시세 데이터가 이미 최신 상태입니다. ({market_date})")
                print("   → 시세 수집 단계를 건너뜁니다.")
            else:
                print(f"🔄 [Fetch] 시세 데이터 갱신 필요 (최신: {market_date} → 오늘: {today})")
                from market_fetcher import fetch_and_save_market_data
                fetch_and_save_market_data()

            # ──────────────────────────────────────────────────────
            # Step 1.5. 시장 국면 감지
            # ──────────────────────────────────────────────────────
            if strategy_is_fresh:
                print(f"✅ [Skip] 전략 결과가 이미 최신 상태입니다. ({strategy_date})")
                print("   → 전략 재연산 단계를 건너뜁니다.")
                print("\n[Step 3] 기존 데이터를 메모리에 로드합니다...")
                load_all_data()
            else:
                print(f"🔄 [Compute] 전략 재연산 필요 (최신: {strategy_date} → 오늘: {today})")
                from market_regime import detect_regime
                detect_regime()

                # Step 2. 모든 전략 재연산
                import strategy_swing
                import strategy_sector
                import strategy_metascore
                import strategy_champions
                import strategy_stage_transition
                import strategy_theme_leaders

                print("\n[Step 2] 스윙, 섹터로테이션, 마스터 알고리즘 JSON 재생성 중...")
                strategy_swing.run_strategy()
                strategy_sector.run_strategy()
                strategy_champions.run_strategies()
                strategy_stage_transition.run_strategy()
                strategy_theme_leaders.run_strategy()
                strategy_metascore.run_meta_scoring()

                # Step 3. 갱신된 Parquet 메모리 리로드
                print("\n[Step 3] 업데이트된 파일들을 메모리에 리로드합니다...")
                load_all_data()

            elapsed = time.time() - start_t
            print(f"\n✅ 파이프라인 완료! (소요 시간: {elapsed:.1f}초)")

        except Exception as e:
            import traceback
            print(f"❌ 백그라운드 업데이트 실패: {e}")
            traceback.print_exc()
        finally:
            IS_UPDATING = False

    # 앱 시작: 기존 데이터 먼저 메모리에 올려 화면 즉시 표시
    load_all_data()

    # 백그라운드 갱신 (non-blocking)
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _startup_background)

    yield  # 앱 실행 중

    # 앱 종료 시 정리 (필요 시 추가)
    print("🛑 [Web App] 서버 종료.")


from fastapi.staticfiles import StaticFiles
import os

app = FastAPI(title="Sector Rotation Strategy Dashboard", lifespan=lifespan)

# 템플릿 및 정적 파일 설정
base_dir = os.path.dirname(os.path.abspath(__file__))
tmpl_dir = os.path.join(base_dir, "templates")
static_dir = os.path.join(base_dir, "static")

if not os.path.exists(static_dir):
    os.makedirs(static_dir)

app.mount("/static", StaticFiles(directory=static_dir), name="static")
templates = Jinja2Templates(directory=tmpl_dir)


@app.get("/api/portfolio")
def get_toss_portfolio():
    """ 토스증권 API로부터 보유 주식 잔고 및 자산 현황 조회 """
    try:
        from toss_client import TossClient
        toss = TossClient()
        return toss.get_holdings()
    except Exception as e:
        return {"error": str(e), "overview": {}, "items": []}


@app.get("/api/live-price/{ticker}")
def get_toss_live_price(ticker: str):
    """ 토스증권 API로부터 실시간 가격 및 호가 정보 조회 """
    try:
        import requests
        from toss_client import TossClient
        toss = TossClient()
        prices = toss.get_prices([ticker])
        
        # Fetch orderbook
        orderbook = {}
        if not toss.is_mock:
            try:
                url = f"https://openapi.tossinvest.com/api/v1/orderbook?symbols={ticker}"
                headers = toss._get_headers(requires_account=False)
                res = requests.get(url, headers=headers)
                if res.status_code == 200:
                    orderbook = res.json()
            except Exception:
                pass
        else:
            orderbook = {
                "symbol": ticker,
                "ask": [{"price": 73100.0, "quantity": 1200}, {"price": 73200.0, "quantity": 2500}],
                "bid": [{"price": 72900.0, "quantity": 800}, {"price": 72800.0, "quantity": 1100}]
            }
            
        return {
            "ticker": ticker,
            "live_price": prices.get(ticker, {}).get("currentPrice"),
            "orderbook": orderbook
        }
    except Exception as e:
        return {"error": str(e)}


# ==================== DYNAMIC API ====================
@app.get("/api/status")
def get_update_status():
    """ 백그라운드 데이터 수집 상태 확인 """
    market_date   = _get_market_data_date()
    strategy_date = _get_strategy_json_date()
    return {
        "is_updating": IS_UPDATING,
        "market_data_date": str(market_date) if market_date else None,
        "strategy_date": str(strategy_date) if strategy_date else None,
        "data_is_fresh": _is_latest_trading_day(market_date),
        "strategy_is_fresh": _is_latest_trading_day(strategy_date),
    }


@app.get("/api/regime")
def get_market_regime():
    """ 현재 시장 국면(BULL/SIDEWAYS/BEAR) 반환 """
    regime_path = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")
    if os.path.exists(regime_path):
        with open(regime_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"regime": "SIDEWAYS", "strength": 50, "advice": "국면 데이터 미생성"}


@app.get("/api/regime/split")
def get_regime_split():
    """ KOSPI / KOSDAQ 분리 시장 국면 반환 """
    try:
        from market_regime import detect_regime_split
        return detect_regime_split()
    except Exception as e:
        return {"error": str(e), "kospi": {"regime": "SIDEWAYS", "strength": 50, "signals": []},
                "kosdaq": {"regime": "SIDEWAYS", "strength": 50, "signals": []}}


@app.get("/api/global-market")
def get_global_market():
    """ 글로벌 시장 지수 및 VIX 리스크 정보 반환 """
    global_path = os.path.join(DATA_DIR, "strategy_results", "global_market.json")
    if os.path.exists(global_path):
        with open(global_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        "risk_level": "MODERATE",
        "risk_desc": "글로벌 시장 데이터가 없습니다. 스크리너 실행 필요.",
        "vix_value": 15.0,
        "indices": {}
    }


@app.get("/api/today-leaders")
def get_today_leaders():
    """ 당일 상승률 상위 종목 (거래량 포함) """
    if GLOBAL_MARKET_DF is None or GLOBAL_SECTOR_DF is None:
        return []
    try:
        latest_date = GLOBAL_MARKET_DF.select(pl.col("Date").max()).item()
        df_today = GLOBAL_MARKET_DF.filter(pl.col("Date") == latest_date)

        # 섹터 조인
        df_s = GLOBAL_SECTOR_DF.select(["Code", "Name", "Market", "Sector"])
        df_today = df_today.join(df_s, left_on="Ticker", right_on="Code", how="left")

        # 20일 평균 거래량 계산
        date_20d_ago = GLOBAL_MARKET_DF.select(pl.col("Date").unique()).sort("Date").row(-21)[0]
        df_vol_avg = (
            GLOBAL_MARKET_DF.filter(pl.col("Date") >= date_20d_ago)
            .group_by("Ticker")
            .agg(pl.col("Volume").mean().alias("Vol_MA_20"))
        )
        df_today = df_today.join(df_vol_avg, on="Ticker", how="left")

        # 스팩/관리종목 제외, 거래량 최소 필터 (20% 이상 상승한 종목만 필터링)
        df_today = df_today.filter(
            (pl.col("Volume") > 10000) &
            (pl.col("Change") >= 20.0) &
            (~pl.col("Name").is_null())
        )

        df_sorted = df_today.sort("Change", descending=True).head(20)

        result = []
        for row in df_sorted.to_dicts():
            vol_ratio = round(row.get("Volume", 0) / max(row.get("Vol_MA_20", 1), 1), 1)
            result.append({
                "Ticker": row.get("Ticker", ""),
                "Name": row.get("Name", ""),
                "Market": row.get("Market", ""),
                "Sector": row.get("Sector", "기타"),
                "Close": int(row.get("Close", 0)),
                "Change": round(float(row.get("Change", 0)), 2),
                "Volume": int(row.get("Volume", 0)),
                "VolRatio": vol_ratio,
            })
        return result
    except Exception as e:
        return {"error": str(e)}


@app.get("/api/theme-leaders")
def get_theme_leaders():
    """ 시장 주도 테마 추출 (섹터별 그루핑) """
    theme_json = os.path.join(DATA_DIR, "strategy_results", "theme_leaders.json")
    if not os.path.exists(theme_json):
        try:
            from strategy_theme_leaders import run_strategy
            run_strategy()
        except Exception:
            return []
    if not os.path.exists(theme_json):
        return []
    try:
        with open(theme_json, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        return {"error": str(e)}


@app.get("/api/supply-demand")
def get_supply_demand():
    """ 수급 분석 — RS + 거래량 기반 추정 (실제 외국인/기관 데이터 대용) """
    oneil_json    = os.path.join(DATA_DIR, "strategy_results", "champ_oneil.json")
    sector_json   = os.path.join(DATA_DIR, "strategy_results", "sector_rotation_top30.json")
    result = {"foreign_proxy": [], "institution_proxy": [], "note": "RS+거래량 기반 추정 (실제 외국인/기관 데이터 대용)"}
    try:
        # 외국인 대용: RS 상위 + 대형주 (거래대금 높은 종목)
        if os.path.exists(oneil_json):
            with open(oneil_json, 'r', encoding='utf-8') as f:
                oneil = json.load(f)
            result["foreign_proxy"] = [{
                "Name": s["Name"], "Ticker": s["Ticker"], "Sector": s.get("Sector", ""),
                "Score": s.get("Score", 0), "Close": s.get("Close", 0),
                "ROC_20": s.get("ROC_20", ""), "Risk": s.get("Risk_Level", "")
            } for s in oneil[:8]]

        # 기관 대용: 섹터 모멘텀 상위 (sector rotation)
        if os.path.exists(sector_json):
            with open(sector_json, 'r', encoding='utf-8') as f:
                sector = json.load(f)
            # 긍정적 ROC_20만 필터
            pos_sector = [s for s in sector if s.get("ROC_20", 0) > 0]
            result["institution_proxy"] = [{
                "Name": s["Name"], "Ticker": s["Ticker"], "Sector": s.get("Sector", ""),
                "Score": s.get("Score", 0), "Close": s.get("Close", ""), 
                "ROC_20": s.get("ROC_20_Str", "")
            } for s in pos_sector[:8]]
    except Exception as e:
        result["error"] = str(e)
    return result


@app.get("/api/ftd-info")
def get_ftd_info():
    """ Follow Through Day 및 Distribution Day 정보 """
    try:
        from market_regime import calc_ftd_info
        return calc_ftd_info()
    except Exception as e:
        return {"error": str(e), "has_ftd": False, "distribution_days": 0}



@app.get("/api/stock/{ticker}")
def get_stock_detail(ticker: str):
    """ 티커 기반 종합 텍스트 요약 카드 파싱기 """
    if GLOBAL_MARKET_DF is None or GLOBAL_SECTOR_DF is None:
        raise HTTPException(status_code=500, detail="Data not loaded yet. Restarting memory.")

    # 1. 전체 시계열 유지 (히스토리 분석용) / 최신 1행은 별도 추출
    df_history = GLOBAL_MARKET_DF.filter(pl.col("Ticker") == ticker).sort("Date", descending=True)
    if df_history.height == 0:
        return {"error": "Stock market data not found."}
    
    # [BUG FIX] head(1)로 자른 df로 20일 히스토리를 참조하던 버그 수정
    # 최신 시세는 별도 1행으로 추출하고, df_history는 전체 보존
    m_row = df_history.head(1).to_dicts()[0]

    # 2. 섹터 정보
    df_s = GLOBAL_SECTOR_DF.filter(pl.col("Code") == ticker)

    # 3. 재무 및 밸류에이션
    df_f = None
    if GLOBAL_FUNDAMENTAL_DF is not None:
        df_f = GLOBAL_FUNDAMENTAL_DF.filter(pl.col("Ticker") == ticker)

    s_row = df_s.to_dicts()[0] if df_s.height > 0 else {}
    f_row = df_f.to_dicts()[0] if (df_f is not None and df_f.height > 0) else {}

    change_val = m_row.get("Change", 0)
    change_pct_str = f"{change_val:.2f}%" if pd.notna(change_val) else "0.00%"
    stock_name = s_row.get("Name") or m_row.get("Name") or "종목명 알수없음"

    metrics = {
        "종가":     f"{int(m_row['Close']):,} 원" if pd.notna(m_row.get('Close')) else "-",
        "등락률":   change_pct_str,
        "거래량":   f"{int(m_row['Volume']):,} 주" if pd.notna(m_row.get('Volume')) else "-",
        "고가/저가": f"{int(m_row.get('High', 0)):,} / {int(m_row.get('Low', 0)):,} 원",
        "섹터 분류": s_row.get("Sector", "분류없음"),
        "세부 산업": s_row.get("Industry", "-")
    }

    if f_row:
        if pd.notna(f_row.get("Revenue")):          metrics["매출액 (연간)"]    = f"{f_row['Revenue']:,.0f} 억"
        if pd.notna(f_row.get("Operating_Income")): metrics["영업이익"]          = f"{f_row['Operating_Income']:,.0f} 억"
        if pd.notna(f_row.get("Net_Income")):       metrics["당기순이익"]        = f"{f_row['Net_Income']:,.0f} 억"
        if pd.notna(f_row.get("ROE")):              metrics["ROE (자본이익률)"]  = f"{f_row['ROE']:.1f} %"
        if pd.notna(f_row.get("Debt_Ratio")):       metrics["부채비율"]          = f"{f_row['Debt_Ratio']:.1f} %"
        if pd.notna(f_row.get("PER")):              metrics["PER (주가수익비율)"] = f"{f_row['PER']:.2f} x"
        if pd.notna(f_row.get("PBR")):              metrics["PBR (주가순자산비율)"] = f"{f_row['PBR']:.2f} x"

    # 4. AI/Technical Summary — 전체 히스토리(df_history)로 20일 모멘텀 계산
    summary_pts = []
    if df_history.height >= 20:
        price_now = float(m_row['Close'])
        # descending=True 정렬 상태: row(19) = 20거래일 전
        close_col_idx = df_history.columns.index("Close")
        price_20d = float(df_history.row(19)[close_col_idx])
        if price_20d > 0:
            roc_20 = (price_now / price_20d) - 1
            if roc_20 > 0.15:   summary_pts.append("🚀 최근 20일간 강력한 수급과 함께 급등세를 보이고 있습니다.")
            elif roc_20 > 0.05: summary_pts.append("📈 단기 상승 추세가 견고하게 유지되고 있습니다.")
            elif roc_20 < -0.10: summary_pts.append("⚠️ 단기 낙폭이 과대해진 상태로, 기술적 반등 혹은 추세 이탈을 감시해야 합니다.")
    
    change = m_row.get("Change", 0)
    if change and change > 5: summary_pts.append(f"⚡ 금일 {change:.1f}% 이상 급등하며 시장의 관심을 받고 있습니다.")
    
    roe = f_row.get("ROE", 0)
    if roe and pd.notna(roe) and roe > 15: summary_pts.append("💎 높은 ROE를 기록 중인 우량한 수익성 지표를 보유하고 있습니다.")
    
    if not summary_pts:
        summary_pts.append(f"{stock_name} 종목은 현재 안정적인 흐름을 보이고 있으며, 새로운 추세 형성을 위한 에너지를 응축 중인 것으로 보입니다.")
    
    return {
        "ticker":  ticker,
        "name":    stock_name,
        "date":    str(m_row.get("Date"))[:10],
        "metrics": metrics,
        "ai_analysis": " ".join(summary_pts)
    }


# ==================== HTML ROUTERS ====================
STRATEGY_MAP = {
    "minervini": {"file": "champ_minervini.json",       "title": "미너비니 VCP (VCP Engine)"},
    "stage_transition": {"file": "champ_stage_transition.json", "title": "한국형 Stage1→2 전환 스캐너"}
}

@app.get("/api/strategy/{name}")
def get_strategy_api(name: str):
    """ 전략별 종목 리스트를 JSON으로 반환 """
    if name not in STRATEGY_MAP:
        raise HTTPException(status_code=404, detail="Strategy not found")
    
    info = STRATEGY_MAP[name]
    path = os.path.join(DATA_DIR, "strategy_results", info["file"])
    
    if not os.path.exists(path):
        return {"name": name, "title": info["title"], "stocks": []}
    
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    return {"name": name, "title": info["title"], "stocks": data}


@app.get("/")
def read_root(request: Request):
    strategy_json = os.path.join(DATA_DIR, "strategy_results", "sector_rotation_top30.json")
    meta_json     = os.path.join(DATA_DIR, "strategy_results", "meta_picks.json")
    regime_json   = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")

    data = []
    if os.path.exists(strategy_json):
        with open(strategy_json, 'r', encoding='utf-8') as f:
            data = json.load(f)

    meta_picks = {"short_term": [], "long_term": []}
    if os.path.exists(meta_json):
        with open(meta_json, 'r', encoding='utf-8') as f:
            meta_picks = json.load(f)

    regime_data = {"regime": "SIDEWAYS", "strength": 50, "advice": "", "details": {}}
    if os.path.exists(regime_json):
        with open(regime_json, 'r', encoding='utf-8') as f:
            regime_data = json.load(f)

    # 템플릿에 필요한 색상 매핑 추가
    regime_color = {
        "BULL": "#10b981", 
        "BEAR": "#ef4444", 
        "SIDEWAYS": "#f59e0b"
    }

    return templates.TemplateResponse(
        request=request, name="index.html",
        context={
            "stocks": data, 
            "meta": meta_picks, 
            "regime": regime_data,
            "regime_color": regime_color
        }
    )


@app.get("/swing")
def read_swing(request: Request):
    strategy_json = os.path.join(DATA_DIR, "strategy_results", "swing_top30.json")
    data = []
    if os.path.exists(strategy_json):
        with open(strategy_json, 'r', encoding='utf-8') as f:
            data = json.load(f)
    return templates.TemplateResponse(request=request, name="swing.html", context={"stocks": data})


@app.get("/champions/{name}")
def read_champion(request: Request, name: str):
    if name not in STRATEGY_MAP:
        return {"error": "Strategy not found"}

    info = STRATEGY_MAP[name]
    strategy_json = os.path.join(DATA_DIR, "strategy_results", info["file"])

    data = []
    if os.path.exists(strategy_json):
        with open(strategy_json, 'r', encoding='utf-8') as f:
            data = json.load(f)

    return templates.TemplateResponse(
        request=request, name="champion.html",
        context={"stocks": data, "title": info["title"], "current_tab": name}
    )


# ==================== NEW VIZ API ====================

@app.get("/api/candles/{ticker}")
def get_candles(ticker: str):
    """ TradingView Lightweight Charts용 캔들데이터 (OHLCV) 전송 """
    if GLOBAL_MARKET_DF is None:
        raise HTTPException(status_code=500, detail="Data not loaded yet.")

    # 1. 특정 종목 필터링 후 날짜순 정렬
    df = GLOBAL_MARKET_DF.filter(pl.col("Ticker") == ticker).sort("Date")
    if df.height == 0:
        return []

    # 2. 전송용 포맷 변환 (time: 'YYYY-MM-DD', open, high, low, close, value)
    candles = []
    for row in df.to_dicts():
        # 날짜 포맷 (YYYY-MM-DD)
        dt_str = str(row["Date"])[:10]
        candles.append({
            "time":  dt_str,
            "open":  float(row["Open"]),
            "high":  float(row["High"]),
            "low":   float(row["Low"]),
            "close": float(row["Close"]),
            "value": float(row["Volume"]) # 거래량용 별도 필드 (value는 Lightweight Charts 관례)
        })
    return candles


@app.get("/api/breadth-history")
def get_breadth_history():
    """ 전 종목 대비 MA200 상단 종목 비율 (Market Breadth) 시계열 데이터 """
    # 1. 시계열 히스토리 파일 (통합 데이터 폴더 우선)
    history_path = os.path.join(ROOT_DATA_DIR, "strategy_results", "market_regime_history.json")
    if not os.path.exists(history_path):
        # 2. 로컬 데이터 폴더 (fallback)
        history_path = os.path.join(DATA_DIR, "strategy_results", "market_regime_history.json")
        
    if os.path.exists(history_path):
        with open(history_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    # 3. 임시: 현재 국면 데이터라도 리스트로 반환 (차트 호환용)
    regime_json = os.path.join(DATA_DIR, "strategy_results", "market_regime.json")
    if os.path.exists(regime_json):
        with open(regime_json, 'r', encoding='utf-8') as f:
            data = json.load(f)
            # data 내에 details.breadth_pct 가 있다면 활용
            return [data] 
    return []


@app.get("/api/backtest-results")
def get_backtest_results():
    """ 백테스트 리포트 목록 (sample_count > 0인 유효 결과만 반환) """
    backtest_dir = os.path.join(DATA_DIR, "backtest_results")
    os.makedirs(backtest_dir, exist_ok=True)

    results = []
    for filename in sorted(os.listdir(backtest_dir), reverse=True):
        if not filename.endswith(".json") or filename == "summary.json":
            continue
        path = os.path.join(backtest_dir, filename)
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            # 빈 리포트 필터링
            if data.get("sample_count", 0) > 0:
                results.append(data)
        except Exception:
            continue
    return results


@app.post("/api/run-backtest")
async def run_backtest_api():
    """ 백테스트 엔진을 비동기로 실행 """
    import asyncio
    from datetime import date as _date, timedelta
    import importlib.util, sys

    spec = importlib.util.spec_from_file_location(
        "backtest_engine",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest_engine.py")
    )
    be = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(be)

    end = _date.today()
    start_1m = end - timedelta(days=30)
    start_6m = end - timedelta(days=180)
    start_1y = end - timedelta(days=365)

    def _run():
        print("▶ 백테스트 1/3 (최근 1개월)")
        be.run_batch_backtests(
            str(start_1m), str(end),
            interval_weeks=1,
            strategies=["meta_short", "meta_long"]
        )
        print("▶ 백테스트 2/3 (최근 6개월)")
        be.run_batch_backtests(
            str(start_6m), str(end),
            interval_weeks=4,
            strategies=["meta_short", "meta_long"]
        )
        print("▶ 백테스트 3/3 (최근 1년)")
        be.run_batch_backtests(
            str(start_1y), str(end),
            interval_weeks=8,
            strategies=["meta_short", "meta_long"]
        )

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _run)
    return {"status": "done", "period": "1M, 6M, 1Y"}


# 구형 전략명 → 신형(advanced) 전략명 매핑
_ADVANCED_STRATEGY_ALIAS = {
    "minervini":        "minervini_v2",
    "dynamic_switching": "dynamic_switching",
    "pullback":         "pullback",
    "minervini_v2":     "minervini_v2",
    "larry_v2":         "larry_v2",
}

@app.post("/api/run-active-fund")
async def run_active_fund_api(strategy: str = "dynamic_switching"):
    """
    액티브 펀드 리밸런싱 백테스트 실행 및 결과 저장.
    [BUG FIX] 구형 active_fund.py → active_fund_advanced.py 로 교체.
              regimes 사전 계산 후 백테스터에 전달.
    지원 전략: minervini_v2, pullback, larry_v2, dynamic_switching (기본값)
    """
    import asyncio
    import importlib.util
    from datetime import date as _date, timedelta

    # 전략명 정규화 (구형 alias 지원)
    resolved_strategy = _ADVANCED_STRATEGY_ALIAS.get(strategy, strategy)

    # active_fund_advanced 모듈 동적 로드
    spec = importlib.util.spec_from_file_location(
        "active_fund_advanced",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "active_fund_advanced.py")
    )
    af = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(af)

    global GLOBAL_MARKET_DF
    if GLOBAL_MARKET_DF is None:
        load_all_data()
    if GLOBAL_MARKET_DF is None:
        raise HTTPException(status_code=500, detail="Market data not loaded")

    # advanced 엔진 전처리 (ATR·Tightness 포함)
    df_prepped = af._prepare_advanced_market_data(GLOBAL_MARKET_DF)

    end_date = _date.today()
    start_date = end_date - timedelta(days=365)

    def _run_fund():
        # [BUG FIX] regimes 사전 계산 후 백테스터에 전달 (미전달 시 TypeError)
        regimes = af.compute_daily_regimes(df_prepped)

        backtester = af.ActiveFundBacktester(
            df_prepped=df_prepped,
            strategy_name=resolved_strategy,
            regimes=regimes,
            initial_capital=100_000_000,
        )
        trades_df, equity_df = backtester.run(start_date=str(start_date), end_date=str(end_date))
        
        # Fetch and normalize KOSPI index as benchmark
        kospi_benchmark = []
        try:
            import FinanceDataReader as fdr
            df_kospi = fdr.DataReader("^KS11", str(start_date), str(end_date))
            if not df_kospi.empty:
                kospi_map = {idx.strftime("%Y-%m-%d"): float(row["Close"]) for idx, row in df_kospi.iterrows()}
                sorted_dates = sorted(kospi_map.keys())
                first_close = None
                if sorted_dates:
                    first_date = str(start_date)
                    for d in sorted_dates:
                        if d >= first_date:
                            first_close = kospi_map[d]
                            break
                    if first_close is None:
                        first_close = kospi_map[sorted_dates[0]]
                
                if first_close and first_close > 0:
                    last_close = first_close
                    for row in equity_df.to_dict(orient="records"):
                        row_date = row["Date"]
                        if not isinstance(row_date, str):
                            row_date = str(row_date)[:10]
                        if row_date in kospi_map:
                            current_close = kospi_map[row_date]
                            last_close = current_close
                        else:
                            current_close = last_close
                        
                        normalized_val = 100_000_000.0 * (current_close / first_close)
                        kospi_benchmark.append({
                            "Date": row_date,
                            "Equity": float(normalized_val)
                        })
        except Exception as e:
            print(f"⚠️ Error fetching KOSPI benchmark: {e}")
        
        summary = {}
        trades = []
        equity_curve = []
        
        if not trades_df.empty:
            total_trades = len(trades_df)
            winning_trades = len(trades_df[trades_df["Return(%)"] > 0])
            win_rate = (winning_trades / total_trades) * 100
            
            final_equity = equity_df.iloc[-1]["Equity"]
            total_return = ((final_equity - 100_000_000) / 100_000_000) * 100
            
            equity_df["Peak"] = equity_df["Equity"].cummax()
            equity_df["Drawdown"] = (equity_df["Equity"] - equity_df["Peak"]) / equity_df["Peak"] * 100
            mdd = equity_df["Drawdown"].min()
            
            summary = {
                "strategy": strategy,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "initial_capital": 100_000_000.0,
                "final_equity": float(final_equity),
                "total_return": float(total_return),
                "mdd": float(mdd),
                "total_trades": int(total_trades),
                "win_rate": float(win_rate),
                "avg_hold_days": float(trades_df['HoldDays'].mean())
            }
            
            trades = []
            for row in trades_df.to_dict(orient="records"):
                row_date = row["Date"]
                if not isinstance(row_date, str):
                    row_date = str(row_date)[:10]
                trades.append({
                    "Date": row_date,
                    "Ticker": str(row["Ticker"]),
                    "Name": str(row.get("Name", "")),
                    "Entry": float(row["Entry"]),
                    "Exit": float(row["Exit"]),
                    "HoldDays": int(row["HoldDays"]),
                    "Return": float(row.get("Return(%)") or row.get("Return") or 0.0),
                    "Reason": str(row.get("Reason", ""))
                })
                
            equity_curve = []
            for row in equity_df.to_dict(orient="records"):
                row_date = row["Date"]
                if not isinstance(row_date, str):
                    row_date = str(row_date)[:10]
                equity_curve.append({
                    "Date": row_date,
                    "Equity": float(row["Equity"])
                })
                
            save_dir = os.path.join(DATA_DIR, "active_fund_results")
            os.makedirs(save_dir, exist_ok=True)
            res_path = os.path.join(save_dir, f"active_fund_result_{strategy}.json")
            with open(res_path, 'w', encoding='utf-8') as f:
                json.dump({
                    "summary": summary,
                    "equity_curve": equity_curve,
                    "kospi_benchmark": kospi_benchmark,
                    "trades": trades
                }, f, ensure_ascii=False, indent=2)
        else:
            summary = {
                "strategy": strategy,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "initial_capital": 100_000_000.0,
                "final_equity": 100_000_000.0,
                "total_return": 0.0,
                "mdd": 0.0,
                "total_trades": 0,
                "win_rate": 0.0,
                "avg_hold_days": 0.0
            }
            trades = []
            equity_curve = []
            for row in equity_df.to_dict(orient="records"):
                row_date = row["Date"]
                if not isinstance(row_date, str):
                    row_date = str(row_date)[:10]
                equity_curve.append({
                    "Date": row_date,
                    "Equity": float(row["Equity"])
                })
            save_dir = os.path.join(DATA_DIR, "active_fund_results")
            os.makedirs(save_dir, exist_ok=True)
            res_path = os.path.join(save_dir, f"active_fund_result_{strategy}.json")
            with open(res_path, 'w', encoding='utf-8') as f:
                json.dump({
                    "summary": summary,
                    "equity_curve": equity_curve,
                    "kospi_benchmark": kospi_benchmark,
                    "trades": trades
                }, f, ensure_ascii=False, indent=2)
                
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _run_fund)
    return {"status": "success", "strategy": strategy}


@app.get("/api/active-fund-results/{strategy}")
def get_active_fund_results(strategy: str):
    """ 액티브 펀드 백테스트 결과 반환 """
    res_path = os.path.join(DATA_DIR, "active_fund_results", f"active_fund_result_{strategy}.json")
    if not os.path.exists(res_path):
        raise HTTPException(status_code=404, detail="Active fund results not found. Run simulation first.")
        
    try:
        with open(res_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading results: {str(e)}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("web_app:app", host="0.0.0.0", port=8000, reload=True)
