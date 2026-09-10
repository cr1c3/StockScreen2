import os
import polars as pl
import pandas as pd
from datetime import datetime, date

from config import DATA_DIR, SAVE_FORMAT
from swing_score import calc_atr_stops

# ─── 1. 고속 데이터 전처리 (개선된 지표 포함) ───────────────────────
def _prepare_advanced_market_data(df_market: pl.DataFrame) -> pl.DataFrame:
    df = df_market.sort(["Ticker", "Date"])
    
    # 1차 기본 지표 (MA10, MA50 추가)
    df = df.with_columns([
        (pl.col("Close") * pl.col("Volume")).alias("Value"),
        pl.col("Close").rolling_mean(10).over("Ticker").alias("MA10"),
        pl.col("Close").rolling_mean(20).over("Ticker").alias("MA20"),
        pl.col("Close").rolling_mean(50).over("Ticker").alias("MA50"),
        pl.col("Close").rolling_mean(60).over("Ticker").alias("MA60"),
        pl.col("Close").rolling_mean(200).over("Ticker").alias("MA200"),
        pl.col("Volume").rolling_mean(10).over("Ticker").alias("Vol_MA_10"),
        pl.col("Volume").rolling_mean(20).over("Ticker").alias("Vol_MA_20"),
        pl.col("High").rolling_max(250).over("Ticker").alias("High_52W"),
        pl.col("Low").rolling_min(250).over("Ticker").alias("Low_52W"),
        pl.col("High").shift(1).over("Ticker").alias("Prev_High"),
        pl.col("Low").shift(1).over("Ticker").alias("Prev_Low"),
        ((pl.col("Close") - pl.col("Close").shift(1)) / pl.col("Close").shift(1) * 100).alias("Change"),
        (pl.col("Close") / pl.col("Close").shift(20).over("Ticker") - 1).alias("ROC_20"),
    ])

    # 2차 ATR 및 변동성 수축(Tightness) 지표
    df = df.with_columns([
        pl.max_horizontal(
            pl.col("High") - pl.col("Low"),
            (pl.col("High") - pl.col("Close").shift(1)).abs(),
            (pl.col("Low") - pl.col("Close").shift(1)).abs()
        ).alias("TR")
    ])
    
    df = df.with_columns([
        pl.col("TR").rolling_mean(14).over("Ticker").alias("ATR"),
        (pl.col("High") - pl.col("Low")).alias("Daily_Range")
    ])
    
    # Tightness: 당일 변동폭이 최근 14일 평균(ATR) 대비 얼마나 좁은가? (낮을수록 수축됨)
    df = df.with_columns([
        (pl.col("Daily_Range") / pl.when(pl.col("ATR") > 0).then(pl.col("ATR")).otherwise(1.0)).alias("Tightness")
    ])
    
    if "ROE" not in df.columns:
        df = df.with_columns(pl.lit(10.0).alias("ROE"))
        
    return df

# ─── 2. 개선된 한국형 스크리닝 필터 ────────────────────────────────
def load_ticker_name_map() -> dict:
    sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if not os.path.exists(sector_path): return {}
    df_sector = pl.read_parquet(sector_path) if SAVE_FORMAT == "parquet" else pl.read_csv(sector_path)
    return {row["Code"]: row["Name"] for row in df_sector.select(["Code", "Name"]).to_dicts() if row.get("Code")}

def _advanced_minervini(df_slice: pl.DataFrame) -> pl.DataFrame:
    """가격 수축(Tightness)이 결합된 한국형 VCP"""
    return df_slice.filter(
        (pl.col("Close") > pl.col("MA200")) &
        (pl.col("Close") >= pl.col("High_52W") * 0.85) &
        (pl.col("Vol_MA_10") < pl.col("Vol_MA_20")) &      # 거래량 수축
        (pl.col("Tightness") < 0.85) &                     # [개선] 가격 수축 (ATR의 85% 이하 변동폭)
        (pl.col("Change") > 0) &                           # 양봉/상승 마감
        (pl.col("Value") > 3_000_000_000)
    ).sort("ROC_20", descending=True)

def _pullback_swing(df_slice: pl.DataFrame) -> pl.DataFrame:
    """신규: 20일선 눌림목 스윙 (돌파 실패 휩쏘 방어용)"""
    return df_slice.filter(
        (pl.col("MA20") > pl.col("MA60")) &                # 중기 추세 상승
        (pl.col("Close") > pl.col("MA60")) &
        (pl.col("Close") <= pl.col("MA20") * 1.02) &       # 20일선 근접 (상단 2% 이내)
        (pl.col("Close") >= pl.col("MA20") * 0.96) &       # 20일선 근접 (하단 4% 이내 지지)
        (pl.col("Change") > 0) &                           # 지지받고 턴어라운드 (양봉/상승)
        (pl.col("Value") > 3_000_000_000)
    ).sort("ROC_20", descending=True)

def _dynamic_larry(df_slice: pl.DataFrame) -> pl.DataFrame:
    """신규: 변동성 비례 동적 K-Factor 래리 윌리엄스"""
    # 기본 K=0.5, 가격 수축이 안 되어있을수록(Tightness 높음) K를 0.75까지 높여서 빡빡하게 체결
    df_slice = df_slice.with_columns(
        pl.when(pl.col("Tightness") > 1.2).then(pl.lit(0.75))
        .when(pl.col("Tightness") > 0.8).then(pl.lit(0.65))
        .otherwise(pl.lit(0.55)).alias("Dynamic_K")
    )
    
    return df_slice.with_columns(
        (pl.col("Open") + (pl.col("Prev_High") - pl.col("Prev_Low")) * pl.col("Dynamic_K")).alias("Target_Price")
    ).filter(
        (pl.col("Close") > pl.col("Target_Price")) & 
        (pl.col("Value") > 3_000_000_000)
    ).with_columns(
        (pl.col("Close") / pl.col("Target_Price") * 100 - 100).alias("Score")
    ).sort("Score", descending=True)

ADVANCED_STRATEGIES = {
    "minervini_v2": _advanced_minervini,
    "pullback": _pullback_swing,
    "larry_v2": _dynamic_larry
}


# ─── 3. 일별 시장 국면 고속 연산 함수 ──────────────────────────────
def compute_daily_regimes(df: pl.DataFrame) -> dict:
    """
    백테스트 대상 전체 시장 데이터를 이용하여 매 영업일의 시장 국면(BULL, SIDEWAYS, BEAR)을 계산합니다.
    """
    print("⏳ 일별 시장 국면(Market Regime) 계산 중...")
    
    df_temp = df.with_columns([
        (pl.col("Close") > pl.col("MA200")).cast(pl.Int32).alias("above_ma200"),
        (pl.col("MA50") > pl.col("MA200")).cast(pl.Int32).alias("golden_cross"),
        ((pl.col("High") - pl.col("Low")) / pl.col("Close") * 100).alias("daily_range")
    ])
    
    daily_stats = df_temp.group_by("Date").agg([
        (pl.col("above_ma200").sum() / pl.col("above_ma200").count() * 100).alias("breadth_pct"),
        (pl.col("golden_cross").sum() / pl.col("golden_cross").count() * 100).alias("golden_pct"),
        pl.col("ROC_20").median().alias("median_return_20d"),
        pl.col("daily_range").median().alias("median_volatility")
    ]).sort("Date")
    
    regimes = {}
    for row in daily_stats.iter_rows(named=True):
        date_val = row["Date"]
        if isinstance(date_val, (datetime, date)):
            date_str = date_val.strftime("%Y-%m-%d")
        else:
            date_str = str(date_val)[:10]
            
        breadth_pct = row["breadth_pct"] if row["breadth_pct"] is not None else 50.0
        golden_pct = row["golden_pct"] if row["golden_pct"] is not None else 50.0
        median_return_20d = row["median_return_20d"] if row["median_return_20d"] is not None else 0.0
        median_volatility = row["median_volatility"] if row["median_volatility"] is not None else 3.0
        
        score = 0.0
        # A. 시장 폭 (30%)
        if breadth_pct >= 60:     score += 30
        elif breadth_pct >= 45:   score += 15
        elif breadth_pct >= 30:   score += 0
        elif breadth_pct >= 20:   score -= 15
        else:                     score -= 30

        # B. 모멘텀 (30%)
        if median_return_20d > 0.03:      score += 30
        elif median_return_20d > 0.01:    score += 15
        elif median_return_20d > -0.01:   score += 0
        elif median_return_20d > -0.03:   score -= 15
        else:                             score -= 30

        # C. 변동성 (20%)
        if median_volatility < 2.0:       score += 20
        elif median_volatility < 3.5:     score += 8
        elif median_volatility < 5.0:     score -= 8
        else:                             score -= 20

        # 국면 결정
        if score >= 25:
            regime = "BULL"
        elif score >= -15:
            regime = "SIDEWAYS"
        else:
            regime = "BEAR"
            
        regimes[date_str] = regime
        
    print(f"✅ {len(regimes)}개 거래일의 시장 국면 계산 완료.")
    return regimes


# ─── 4. 액티브 펀드 백테스트 엔진 ─────────────────────────────────
class ActiveFundBacktester:
    def __init__(self, df_prepped: pl.DataFrame, strategy_name: str, regimes: dict, initial_capital=100_000_000):
        self.df = df_prepped
        self.strategy_name = strategy_name
        self.strategy_fn = ADVANCED_STRATEGIES.get(strategy_name, _pullback_swing)
        self.regimes = regimes
        
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.max_stocks = 3            # 국면에 의해 동적 결정됨
        self.max_hold_days = 15
        
        # 포트폴리오 상태:
        # { 'Ticker': {'shares': 주식수, 'entry_price': 진입가, 'tp': 1차익절가, 'sl': 손절가, 'days': 보유일, 'half_sold': 분할매도여부, 'entry_regime': 진입국면} }
        self.portfolio = {}
        self.trade_log = []     
        self.daily_equity = []  
        self.pending_buys = []  

    def run(self, start_date: str, end_date: str):
        start_dt = pd.Timestamp(start_date).date()
        end_dt = pd.Timestamp(end_date).date()
        
        df_period = self.df.filter(
            (pl.col("Date").cast(pl.Date) >= start_dt) & 
            (pl.col("Date").cast(pl.Date) <= end_dt)
        ).sort("Date")
        
        trading_days = df_period.select("Date").unique().sort("Date").to_series().to_list()
        ticker_names = load_ticker_name_map()
        
        print(f"\n🚀 [{self.strategy_name.upper()}] VCP 적용 고급 액티브 펀드 시뮬레이션 시작")
        
        daily_data = {}
        for date_val, group in df_period.group_by("Date"):
            actual_date = date_val[0] if isinstance(date_val, tuple) else date_val
            daily_data[actual_date] = {row["Ticker"]: row for row in group.to_dicts()}

        for current_date in trading_days:
            if isinstance(current_date, (datetime, date)):
                date_str = current_date.strftime("%Y-%m-%d")
            else:
                date_str = str(current_date)[:10]
                
            # 당일 시장 국면 적용
            regime = self.regimes.get(date_str, "SIDEWAYS")
            
            # 국면별 파라미터 동적 갱신
            if regime == "BULL":
                self.max_stocks = 5
                stop_loss_pct = 0.07       # 강세장 손절폭 7%
                target_profit_pct = 0.20   # 1차 익절 목표 20%
            elif regime == "SIDEWAYS":
                self.max_stocks = 3
                stop_loss_pct = 0.05       # 혼조장 손절폭 5%
                target_profit_pct = 0.15   # 1차 익절 목표 15%
            else:  # BEAR
                self.max_stocks = 2
                stop_loss_pct = 0.03       # 약세장 손절폭 극단 압축 3%
                target_profit_pct = 0.15   # 1차 익절 목표 15%
                
            todays_market = daily_data.get(current_date, {})
            
            # [STEP 1] T+1일 아침 시가(Open) 매수 (미래 참조 편향 제거)
            if self.pending_buys:
                for ticker, atr_val, target_price in self.pending_buys:
                    if ticker not in todays_market: continue
                    if len(self.portfolio) >= self.max_stocks: break 
                    
                    row = todays_market[ticker]
                    open_price = float(row.get("Open", row["Close"]))
                    if open_price <= 0: continue
                    
                    # 래리 윌리엄스 돌파 전략인 경우 갭상승/돌파선 중 높은 가격 진입
                    if "larry" in self.strategy_name and target_price > 0:
                        entry_price = max(open_price, target_price)
                    else:
                        entry_price = open_price
                    
                    # ── 자금 관리 공식 ──
                    # 포지션 크기 = 허용 손실금액 (계좌 전체 자산의 1%) / 손절폭
                    current_holdings_val = sum([v['shares'] * todays_market.get(k, {}).get("Close", v['entry_price']) for k, v in self.portfolio.items()])
                    current_total_equity = self.cash + current_holdings_val
                    
                    allowed_loss = current_total_equity * 0.01  # 최대 손실 1%
                    allocate_amount = allowed_loss / stop_loss_pct
                    
                    # BEAR장(약세장)에서는 포지션을 추가로 50% 축소
                    if regime == "BEAR":
                        allocate_amount = allocate_amount * 0.5
                        
                    # 가용한 현금 한도 제한
                    allocate_amount = min(allocate_amount, self.cash)
                    
                    shares = int(allocate_amount // entry_price)
                    if shares <= 0: continue
                    
                    self.cash -= (shares * entry_price)
                    
                    # ATR 동적 손익절 라인
                    if atr_val > 0:
                        stops = calc_atr_stops(entry_price, atr_val, stop_mult=1.5, target_mult=3.0)
                        tp_price = stops["atr_target"]
                        # ATR 손절 가격이 국면별 최대 % 손절선보다 깊으면 컷오프(더 타이트하게 제한)
                        sl_price = max(stops["atr_stop"], entry_price * (1 - stop_loss_pct))
                    else:
                        tp_price = entry_price * (1 + target_profit_pct)
                        sl_price = entry_price * (1 - stop_loss_pct)
                    
                    self.portfolio[ticker] = {
                        "shares": shares, 
                        "entry_price": entry_price, 
                        "tp": tp_price, 
                        "sl": sl_price, 
                        "days": 0, 
                        "name": ticker_names.get(ticker, ticker),
                        "half_sold": False,
                        "entry_regime": regime
                    }
                self.pending_buys = [] 

            # [STEP 2] 장중 TP / SL / Time Stop 매도
            sold_tickers = []
            for ticker, pos in list(self.portfolio.items()):
                if ticker not in todays_market:
                    pos["days"] += 1
                    continue
                    
                row = todays_market[ticker]
                high, low, close = float(row.get("High", row["Close"])), float(row.get("Low", row["Close"])), float(row["Close"])
                pos["days"] += 1
                
                # 1) 1차 분할 익절 검사 (수익률 15%~20% 돌파 시 50% 분할 매도)
                if not pos["half_sold"] and high >= pos["tp"]:
                    sell_shares = pos["shares"] // 2
                    if sell_shares > 0:
                        gross_revenue = sell_shares * pos["tp"]
                        net_revenue = gross_revenue * (1 - 0.0023)
                        self.cash += net_revenue
                        
                        return_pct = (net_revenue - (sell_shares * pos["entry_price"])) / (sell_shares * pos["entry_price"]) * 100
                        self.trade_log.append({
                            "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                            "Entry": pos["entry_price"], "Exit": round(pos["tp"], 0),
                            "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": "1차 분할익절(50%)"
                        })
                        pos["shares"] -= sell_shares
                        pos["half_sold"] = True
                        
                        # 약세장(BEAR)에서는 추세 추종을 금지하고 1차 익절 도달 시 전량 청산
                        if pos["entry_regime"] == "BEAR":
                            remaining_revenue = pos["shares"] * pos["tp"]
                            self.cash += remaining_revenue * (1 - 0.0023)
                            
                            return_pct_remain = (remaining_revenue * (1 - 0.0023) - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                            self.trade_log.append({
                                "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                                "Entry": pos["entry_price"], "Exit": round(pos["tp"], 0),
                                "HoldDays": pos["days"], "Return(%)": round(return_pct_remain, 2), "Reason": "약세장 추세추종금지 전량익절"
                            })
                            sold_tickers.append(ticker)
                            continue
                            
                # 2) 손절 검사 (SL)
                if low <= pos["sl"]:
                    net_revenue = (pos["shares"] * pos["sl"]) * (1 - 0.0023)
                    self.cash += net_revenue
                    return_pct = (net_revenue - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                    
                    self.trade_log.append({
                        "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                        "Entry": pos["entry_price"], "Exit": round(pos["sl"], 0),
                        "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": "손절(SL)"
                    })
                    sold_tickers.append(ticker)
                    continue

                # 3) 나머지 50% 물량의 동적 이평선 추세 추종 검사
                if pos["half_sold"]:
                    exit_remain = False
                    reason_remain = ""
                    
                    if regime == "BULL":
                        # 강세장: 10일선 유지 검사
                        ma10_val = float(row.get("MA10", close))
                        if close < ma10_val:
                            exit_remain = True
                            reason_remain = "잔량 청산(10일선 이탈)"
                    elif regime == "SIDEWAYS":
                        # 혼조장: 21일선(MA20) 유지 검사
                        ma20_val = float(row.get("MA20", close))
                        if close < ma20_val:
                            exit_remain = True
                            reason_remain = "잔량 청산(21일선 이탈)"
                            
                    if exit_remain:
                        gross_revenue = pos["shares"] * close
                        net_revenue = gross_revenue * (1 - 0.0023)
                        self.cash += net_revenue
                        
                        return_pct = (net_revenue - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                        self.trade_log.append({
                            "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                            "Entry": pos["entry_price"], "Exit": round(close, 0),
                            "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": reason_remain
                        })
                        sold_tickers.append(ticker)
                        continue

                # 4) 기간 종료 (Time Stop)
                if pos["days"] >= self.max_hold_days:
                    net_revenue = (pos["shares"] * close) * (1 - 0.0023)
                    self.cash += net_revenue
                    return_pct = (net_revenue - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                    
                    self.trade_log.append({
                        "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                        "Entry": pos["entry_price"], "Exit": round(close, 0),
                        "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": "기간만료"
                    })
                    sold_tickers.append(ticker)
                    
            for t in sold_tickers: 
                if t in self.portfolio:
                    del self.portfolio[t]
                
            # [STEP 3] 장 마감 스크리닝 (빈 슬롯 채우기)
            # 동적 전략 스위칭 적용:
            # - 강세장(BULL) -> minervini_v2 (돌파)
            # - 횡보장(SIDEWAYS) / 약세장(BEAR) -> pullback (눌림목)
            if self.strategy_name == "dynamic_switching":
                if regime == "BULL":
                    current_strategy_fn = ADVANCED_STRATEGIES["minervini_v2"]
                else:
                    current_strategy_fn = ADVANCED_STRATEGIES["pullback"]
            else:
                current_strategy_fn = self.strategy_fn
                
            empty_slots = self.max_stocks - len(self.portfolio)
            if empty_slots > 0:
                df_today = self.df.filter(pl.col("Date") == current_date)
                if df_today.height > 10:
                    df_filtered = current_strategy_fn(df_today)
                    current_holdings = list(self.portfolio.keys())
                    if current_holdings:
                        df_filtered = df_filtered.filter(~pl.col("Ticker").is_in(current_holdings))
                        
                    candidates = df_filtered.head(empty_slots).to_dicts()
                    for c in candidates:
                        target_p = float(c.get("Target_Price", 0))
                        self.pending_buys.append((c["Ticker"], float(c.get("ATR", 0)), target_p))

            # [STEP 4] 일일 정산 (MDD 및 수익률 계산용)
            stock_value = sum([v['shares'] * todays_market.get(k, {}).get("Close", v['entry_price']) for k, v in self.portfolio.items()])
            self.daily_equity.append({"Date": current_date, "Equity": self.cash + stock_value})

        return pd.DataFrame(self.trade_log), pd.DataFrame(self.daily_equity)


def run_test():
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    print("⏳ 데이터 로딩 및 지표 병렬 연산 중...")
    df_market = pl.read_parquet(market_path) if SAVE_FORMAT == "parquet" else pl.read_csv(market_path)
    df_prepped = _prepare_advanced_market_data(df_market)
    
    # 일별 시장 국면 계산
    regimes = compute_daily_regimes(df_prepped)
    
    end_date = date.today()
    start_date = end_date.replace(year=end_date.year - 1)
    
    # 🧪 테스트할 전략 선택 ("pullback", "minervini_v2", "larry_v2", "dynamic_switching")
    strategy_to_test = "dynamic_switching" 
    
    backtester = ActiveFundBacktester(df_prepped, strategy_name=strategy_to_test, regimes=regimes)
    trades_df, equity_df = backtester.run(str(start_date), str(end_date))
    
    if not trades_df.empty:
        win_rate = (len(trades_df[trades_df["Return(%)"] > 0]) / len(trades_df)) * 100
        final_equity = equity_df.iloc[-1]["Equity"]
        total_return = ((final_equity - 100_000_000) / 100_000_000) * 100
        
        equity_df["Peak"] = equity_df["Equity"].cummax()
        mdd = ((equity_df["Equity"] - equity_df["Peak"]) / equity_df["Peak"] * 100).min()
        
        print("\n" + "="*50)
        print(f"📊 [ {strategy_to_test.upper()} ] 1년 운용 결과 (VCP 룰셋 적용)")
        print("  - BULL: minervini_v2 (돌파)")
        print("  - SIDEWAYS/BEAR: pullback (눌림목)")
        print("="*50)
        print(f"최종 자산:   {final_equity:,.0f}원 (초기 1억)")
        print(f"총 수익률:   {total_return:+.2f}%")
        print(f"최대 낙폭(MDD): {mdd:.2f}%")
        print(f"총 매매 횟수(분할거래 포함): {len(trades_df)}회 (승률: {win_rate:.1f}%)")
        print("="*50)
        
        # 최근 15건 매매 출력
        print("\n📝 최근 매매 내역 (Top 15)")
        print(trades_df.tail(15).to_string(index=False))

if __name__ == "__main__":
    run_test()