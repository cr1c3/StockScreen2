import sys
import os
import FinanceDataReader as fdr
import pandas as pd

def main():
    start_date = "2025-05-25"
    end_date = "2026-05-25"
    
    # 1. Fetch KOSPI index
    df_kospi = fdr.DataReader("^KS11", start_date, end_date)
    print("df_kospi size:", len(df_kospi))
    
    # Create date map
    kospi_map = {}
    for idx, row in df_kospi.iterrows():
        date_str = idx.strftime("%Y-%m-%d")
        kospi_map[date_str] = float(row["Close"])
        
    # Let's say we have dummy equity_curve dates
    equity_curve = [
        {"Date": "2025-05-26", "Equity": 100_000_000},
        {"Date": "2025-05-27", "Equity": 100_100_000},
        {"Date": "2025-05-28", "Equity": 100_200_000},
        {"Date": "2025-05-29", "Equity": 100_150_000},
        {"Date": "2025-05-30", "Equity": 99_850_000},
        {"Date": "2026-05-20", "Equity": 115_000_000},
        {"Date": "2026-05-21", "Equity": 115_300_000},
        {"Date": "2026-05-22", "Equity": 116_000_000},
        {"Date": "2026-05-25", "Equity": 116_200_000},
    ]
    
    # Align and normalize KOSPI
    # The starting KOSPI value should be the close on the first available date of the equity curve or KOSPI series
    first_date = equity_curve[0]["Date"]
    # Find first available close in KOSPI
    first_close = None
    sorted_kospi_dates = sorted(kospi_map.keys())
    for d in sorted_kospi_dates:
        if d >= first_date:
            first_close = kospi_map[d]
            break
    if first_close is None:
        first_close = kospi_map[sorted_kospi_dates[0]]
        
    print(f"First date: {first_date}, First close: {first_close}")
    
    benchmark_curve = []
    last_close = first_close
    
    for item in equity_curve:
        date_str = item["Date"]
        if date_str in kospi_map:
            current_close = kospi_map[date_str]
            last_close = current_close
        else:
            # Forward fill
            current_close = last_close
            
        normalized_val = 100_000_000.0 * (current_close / first_close)
        benchmark_curve.append({
            "Date": date_str,
            "Equity": normalized_val
        })
        
    print("Benchmark curve head (5):", benchmark_curve[:5])
    print("Benchmark curve tail (5):", benchmark_curve[-5:])

if __name__ == "__main__":
    main()
