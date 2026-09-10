import FinanceDataReader as fdr
import datetime

print("Fetching VIX...")
try:
    df_vix = fdr.DataReader('VIX')
    print("VIX head:")
    print(df_vix.tail(5))
except Exception as e:
    print(f"VIX failed: {e}")

print("\nFetching US500...")
try:
    df_us500 = fdr.DataReader('US500')
    print("US500 head:")
    print(df_us500.tail(5))
except Exception as e:
    print(f"US500 failed: {e}")
