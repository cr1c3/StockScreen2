import FinanceDataReader as fdr
import pandas as pd
import datetime

assets = {
    "S&P 500": "US500",
    "Nasdaq": "IXIC",
    "SOXX": "SOXX",
    "VIX": "VIX"
}

global_data = {}

for name, symbol in assets.items():
    print(f"Fetching {name} ({symbol})...")
    try:
        # Fetch last 60 days of daily data
        df = fdr.DataReader(symbol)
        if df.empty:
            print(f"Empty df for {symbol}")
            continue
        print(f"Fetched {len(df)} rows. Columns: {df.columns}")
        
        # Calculate daily change and 20-day return
        df = df.sort_index()
        latest = df.iloc[-1]
        prev = df.iloc[-2] if len(df) > 1 else latest
        
        close = float(latest["Close"])
        prev_close = float(prev["Close"])
        daily_change = ((close - prev_close) / prev_close) * 100
        
        # 20-day return: (close_t / close_t-20) - 1
        if len(df) >= 21:
            close_20d_ago = float(df.iloc[-21]["Close"])
            return_20d = ((close / close_20d_ago) - 1) * 100
        else:
            return_20d = 0.0
            
        latest_date = df.index[-1].strftime("%Y-%m-%d")
        
        global_data[name] = {
            "close": round(close, 2),
            "daily_change": round(daily_change, 2),
            "return_20d": round(return_20d, 2),
            "date": latest_date
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")

print("Results:")
import json
print(json.dumps(global_data, indent=2))
