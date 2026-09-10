import os
import polars as pl
import pandas as pd
from datetime import datetime, date

# 기존 backtest_engine.py에서 핵심 함수와 필터를 가져옵니다.
from backtest_engine import _prepare_market_data, STRATEGY_FILTERS, load_ticker_name_map
from config import DATA_DIR, SAVE_FORMAT
from swing_score import calc_atr_stops

STRATEGY_PARAMS = {
    "minervini": {
        "max_hold_days": 15,
        "use_atr": False
    },
    "oneil": {
        "max_hold_days": 30,
        "use_atr": True
    },
    "ryan": {
        "max_hold_days": 20,
        "use_atr": True
    }
}

def compute_daily_regimes(df: pl.DataFrame) -> dict:
    """
    백테스트 대상 전체 시장 데이터를 이용하여 매 영업일의 시장 국면(BULL, SIDEWAYS, BEAR)을 계산합니다.
    """
    print("⏳ 일별 시장 국면(Market Regime) 계산 중...")
    
    # 5대 지표 합산을 위한 당일 집계 데이터 산출
    df_temp = df.with_columns([
        (pl.col("Close") > pl.col("MA200")).cast(pl.Int32).alias("above_ma200"),
        (pl.col("MA50") > pl.col("MA200")).cast(pl.Int32).alias("golden_cross"),
        ((pl.col("High") - pl.col("Low")) / pl.col("Close") * 100).alias("daily_range")
    ])
    
    daily_stats = df_temp.group_by("Date").agg([
        (pl.col("above_ma200").sum() / pl.col("above_ma200").count() * 100).alias("breadth_pct"),
        (pl.col("golden_cross").sum() / pl.col("golden_cross").count() * 100).alias("golden_pct"),
        pl.col("ROC_20").median().alias("median_return_20d"),
        pl.col("ROC_60").median().alias("median_return_60d"),
        pl.col("daily_range").median().alias("median_volatility")
    ]).sort("Date")
    
    regimes = {}
    for row in daily_stats.iter_rows(named=True):
        date_val = row["Date"]
        # Date 타입에 맞춰 포맷팅
        if isinstance(date_val, (datetime, date)):
            date_str = date_val.strftime("%Y-%m-%d")
        else:
            date_str = str(date_val)[:10]
            
        breadth_pct = row["breadth_pct"] if row["breadth_pct"] is not None else 50.0
        golden_pct = row["golden_pct"] if row["golden_pct"] is not None else 50.0
        median_return_20d = row["median_return_20d"] if row["median_return_20d"] is not None else 0.0
        median_return_60d = row["median_return_60d"] if row["median_return_60d"] is not None else 0.0
        median_volatility = row["median_volatility"] if row["median_volatility"] is not None else 3.0
        
        score = 0.0
        # A. 시장 폭 (30%)
        if breadth_pct >= 60:     score += 30
        elif breadth_pct >= 45:   score += 15
        elif breadth_pct >= 30:   score += 0
        elif breadth_pct >= 20:   score -= 15
        else:                     score -= 30

        # B. 모멘텀 (30%)
        momentum_combined = median_return_20d * 0.6 + median_return_60d * 0.4
        if momentum_combined > 0.03:      score += 30
        elif momentum_combined > 0.01:    score += 15
        elif momentum_combined > -0.01:   score += 0
        elif momentum_combined > -0.03:   score -= 15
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


class ActiveFundBacktester:
    def __init__(
        self, 
        df_prepped: pl.DataFrame, 
        strategy_name: str,
        regimes: dict,
        initial_capital: float = 100_000_000, # 초기 자본금 1억 원
        max_hold_days: int = 15,
        use_atr: bool = False
    ):
        self.df = df_prepped
        self.strategy_name = strategy_name
        self.strategy_fn = STRATEGY_FILTERS.get(strategy_name)
        self.regimes = regimes
        
        self.initial_capital = initial_capital
        self.cash = initial_capital
        self.max_stocks = 3            # 국면에 의해 동적 갱신됨
        self.max_hold_days = max_hold_days
        self.use_atr = use_atr
        
        # 포트폴리오 상태: 
        # { 'Ticker': {'shares': 주식수, 'entry_price': 진입가, 'tp': 1차익절가, 'sl': 손절가, 'days': 보유일, 'half_sold': 분할매도여부, 'entry_regime': 진입당시국면} }
        self.portfolio = {}
        self.trade_log = []     # 매매 기록
        self.daily_equity = []  # 일일 계좌 잔고 추적
        self.pending_buys = []  # T일에 스크리닝되어 T+1일 시가에 매수할 종목 대기열

    def run(self, start_date: str, end_date: str):
        start_dt = pd.Timestamp(start_date).date()
        end_dt = pd.Timestamp(end_date).date()
        
        df_period = self.df.filter(
            (pl.col("Date").cast(pl.Date) >= start_dt) & 
            (pl.col("Date").cast(pl.Date) <= end_dt)
        ).sort("Date")
        
        trading_days = df_period.select("Date").unique().sort("Date").to_series().to_list()
        ticker_names = load_ticker_name_map()
        
        print(f"\n🚀 [{self.strategy_name}] VCP 한국형 액티브 펀드 1년 시뮬레이션 시작")
        print(f"기간: {start_date} ~ {end_date} (총 {len(trading_days)} 거래일)")
        
        daily_data = {}
        for date_val, group in df_period.group_by("Date"):
            actual_date = date_val[0] if isinstance(date_val, tuple) else date_val
            daily_data[actual_date] = {row["Ticker"]: row for row in group.to_dicts()}

        for current_date in trading_days:
            # 날짜를 YYYY-MM-DD 문자열로 변환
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
            
            # ========================================================
            # [STEP 1] T+1일 아침: 어제 대기열(pending_buys)에 있던 종목 시가(Open) 매수
            # ========================================================
            if self.pending_buys:
                for buy_req in self.pending_buys:
                    ticker = buy_req["Ticker"]
                    if ticker not in todays_market: continue
                    if len(self.portfolio) >= self.max_stocks: break # 슬롯 가득 참
                    
                    row = todays_market[ticker]
                    open_price = float(row.get("Open", row["Close"]))
                    high_price = float(row.get("High", row["Close"]))
                    if open_price <= 0: continue
                    
                    pivot_price = buy_req["Pivot"]
                    atr_val = buy_req["ATR"]
                    
                    # 피벗 돌파 조건 검사
                    if high_price >= pivot_price:
                        # 갭상승 시 시가 진입, 그렇지 않으면 피벗 가격 진입
                        entry_price = max(open_price, pivot_price)
                        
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
                        
                        # 매수 실행
                        cost = shares * entry_price
                        self.cash -= cost
                        
                        # 익절(TP) 및 손절(SL) 가격 결정
                        if self.use_atr and atr_val > 0:
                            # ATR 기반 동적 셋업 (BULL은 ATR 3배 타겟, 1.5배 손절 등)
                            stops = calc_atr_stops(entry_price, atr_val, stop_mult=1.5, target_mult=3.0)
                            tp_price = stops["atr_target"]
                            sl_price = stops["atr_stop"]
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
                self.pending_buys = [] # 매수 대기열 초기화

            # ========================================================
            # [STEP 2] 장중: 보유 종목 매도 조건(TP, SL, 기간종료) 검사
            # ========================================================
            sold_tickers = []
            for ticker, pos in list(self.portfolio.items()):
                if ticker not in todays_market:
                    pos["days"] += 1
                    continue
                    
                row = todays_market[ticker]
                high = float(row.get("High", row["Close"]))
                low = float(row.get("Low", row["Close"]))
                close = float(row["Close"])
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
                    gross_revenue = pos["shares"] * pos["sl"]
                    net_revenue = gross_revenue * (1 - 0.0023)
                    self.cash += net_revenue
                    
                    return_pct = (net_revenue - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                    self.trade_log.append({
                        "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                        "Entry": pos["entry_price"], "Exit": round(pos["sl"], 0),
                        "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": "손절가 이탈(SL)"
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
                    gross_revenue = pos["shares"] * close
                    net_revenue = gross_revenue * (1 - 0.0023)
                    self.cash += net_revenue
                    
                    return_pct = (net_revenue - (pos["shares"] * pos["entry_price"])) / (pos["shares"] * pos["entry_price"]) * 100
                    self.trade_log.append({
                        "Date": current_date, "Ticker": ticker, "Name": pos["name"],
                        "Entry": pos["entry_price"], "Exit": round(close, 0),
                        "HoldDays": pos["days"], "Return(%)": round(return_pct, 2), "Reason": f"기간만료({self.max_hold_days}일)"
                    })
                    sold_tickers.append(ticker)
                    
            for t in sold_tickers:
                if t in self.portfolio:
                    del self.portfolio[t]
                
            # ========================================================
            # [STEP 3] 장 마감: 빈 슬롯만큼 새로운 종목 스크리닝 (대기열 추가)
            # ========================================================
            empty_slots = self.max_stocks - len(self.portfolio)
            if empty_slots > 0:
                df_today = self.df.filter(pl.col("Date") == current_date)
                if df_today.height > 10:
                    df_today = df_today.with_columns(
                        (pl.col("ROC_120").rank(descending=True) / df_today.height * 100).alias("RS_Rank_Pct")
                    )
                    # 당일의 국면(regime) 정보를 넘겨주어 동적 스크리닝 수행 (하락장 완화 등)
                    df_filtered = self.strategy_fn(df_today, regime)
                    
                    current_holdings = list(self.portfolio.keys())
                    if current_holdings:
                        df_filtered = df_filtered.filter(~pl.col("Ticker").is_in(current_holdings))
                        
                    candidates = df_filtered.head(empty_slots).to_dicts()
                    
                    for c in candidates:
                        atr_val = c.get("ATR")
                        atr_val = float(atr_val) if atr_val is not None else 0.0
                        pivot_price = c.get("Target_Price", c.get("High", c["Close"]))
                        self.pending_buys.append({
                            "Ticker": c["Ticker"],
                            "ATR": atr_val,
                            "Pivot": float(pivot_price)
                        })

            # ========================================================
            # [STEP 4] 일일 정산 (Daily Equity)
            # ========================================================
            stock_value = sum([v['shares'] * todays_market.get(k, {}).get("Close", v['entry_price']) for k, v in self.portfolio.items()])
            total_equity = self.cash + stock_value
            self.daily_equity.append({"Date": current_date, "Equity": total_equity})

        return pd.DataFrame(self.trade_log), pd.DataFrame(self.daily_equity)


def run_1year_active_fund():
    # 1. 데이터 로드 및 전처리
    market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
    df_market = pl.read_parquet(market_path) if SAVE_FORMAT == "parquet" else pl.read_csv(market_path)
    df_prepped = _prepare_market_data(df_market)
    
    # 2. 일별 시장 국면(Regime) 일괄 사정 계산
    regimes = compute_daily_regimes(df_prepped)
    
    # 3. 기간 설정 (최근 1년 백테스트)
    end_date = date.today()
    start_date = end_date.replace(year=end_date.year - 1)
    
    # 테스트할 전략 선택 (마크 미너비니 VCP)
    strategy = "minervini"
    params = STRATEGY_PARAMS.get(strategy, {
        "max_hold_days": 15,
        "use_atr": False
    })
    
    # 4. 백테스터 초기화 및 실행
    backtester = ActiveFundBacktester(
        df_prepped=df_prepped, 
        strategy_name=strategy,
        regimes=regimes,
        initial_capital=100_000_000,
        **params
    )
    
    trades_df, equity_df = backtester.run(start_date=str(start_date), end_date=str(end_date))
    
    # 5. 성과 분석 출력
    if not trades_df.empty:
        total_trades = len(trades_df)
        winning_trades = len(trades_df[trades_df["Return(%)"] > 0])
        win_rate = (winning_trades / total_trades) * 100
        
        final_equity = equity_df.iloc[-1]["Equity"]
        total_return = ((final_equity - 100_000_000) / 100_000_000) * 100
        
        # MDD 계산
        equity_df["Peak"] = equity_df["Equity"].cummax()
        equity_df["Drawdown"] = (equity_df["Equity"] - equity_df["Peak"]) / equity_df["Peak"] * 100
        mdd = equity_df["Drawdown"].min()
        
        print("\n" + "="*50)
        print("📊 한국형 VCP 액티브 펀드 운용 결과 요약")
        print("="*50)
        print(f"운용 기간: {start_date} ~ {end_date}")
        print(f"적용 알고리즘: {strategy.upper()} (VCP 규칙 적용)")
        print(f"초기 자본금: 100,000,000원")
        print(f"최종 자산:   {final_equity:,.0f}원")
        print(f"총 수익률:   {total_return:+.2f}%")
        print(f"최대 낙폭(MDD): {mdd:.2f}%")
        print("-" * 50)
        print(f"총 매매 건수(분할거래 포함): {total_trades}회")
        print(f"승률(Hit Rate): {win_rate:.1f}%")
        print(f"평균 보유일: {trades_df['HoldDays'].mean():.1f}일")
        print("="*50)
        
        # 최근 매매 내역 15건 출력
        print("\n📝 최근 매매 내역 (Top 15)")
        print(trades_df.tail(15).to_string(index=False))
        
        # CSV 저장
        trades_df.to_csv(os.path.join(DATA_DIR, f"active_fund_trades_{strategy}.csv"), index=False, encoding='utf-8-sig')

if __name__ == "__main__":
    run_1year_active_fund()