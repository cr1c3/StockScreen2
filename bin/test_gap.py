import sqlite3
import pandas as pd
import time
start = time.time()
conn = sqlite3.connect('data/stock_data.db')
cursor = conn.cursor()
cursor.execute("SELECT symbol, date FROM ohlcv")
existing_records = set(cursor.fetchall())
print(len(existing_records))
print("Time:", time.time() - start)
