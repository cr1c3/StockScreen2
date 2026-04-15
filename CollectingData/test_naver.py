import polars as pl
from config import DATA_DIR
import os

df = pl.read_parquet(os.path.join(DATA_DIR, "naver_fundamentals.parquet"))
print(df)
