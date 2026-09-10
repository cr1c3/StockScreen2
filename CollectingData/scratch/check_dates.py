import os
import polars as pl
from config import DATA_DIR, SAVE_FORMAT

market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
print(f"Format: {SAVE_FORMAT}, Path: {market_path}")
df = pl.read_parquet(market_path) if SAVE_FORMAT == "parquet" else pl.read_csv(market_path)
print("Schema:")
print(df.schema)
all_dates = df.select(pl.col("Date").unique()).sort("Date")
print(f"Total dates: {all_dates.height}")
print("First 5 dates:")
print(all_dates.head(5))
print("Last 5 dates:")
print(all_dates.tail(5))
