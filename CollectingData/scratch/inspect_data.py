import polars as pl
import os

DATA_DIR = "/Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/data"

market_path = os.path.join(DATA_DIR, "krx_market_3years.parquet")
sector_path = os.path.join(DATA_DIR, "krx_sectors.parquet")
fund_path = os.path.join(DATA_DIR, "naver_fundamentals.parquet")

print("--- Market Schema ---")
df_m = pl.read_parquet(market_path, n_rows=5)
print(df_m.schema)
print(df_m)

print("\n--- Sector Schema ---")
df_s = pl.read_parquet(sector_path, n_rows=5)
print(df_s.schema)
print(df_s)

print("\n--- Fundamental Schema ---")
df_f = pl.read_parquet(fund_path, n_rows=5)
print(df_f.schema)
print(df_f)
