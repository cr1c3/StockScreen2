import os
import argparse
import polars as pl
from config import DATA_DIR, SAVE_FORMAT
from database_manager import init_schema, bulk_insert_features, seed_sector_value_chain

def run_migration(init_db=True, import_local=True):
    if init_db:
        print("🔧 Initializing database schema...")
        init_schema()
        
    if import_local:
        market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
        sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
        fund_path = os.path.join(DATA_DIR, f"naver_fundamentals.{SAVE_FORMAT}")
        
        if not os.path.exists(market_path):
            print(f"❌ Local market file not found at: {market_path}")
            return
            
        print("⏳ Loading local Parquet data...")
        df_m = pl.read_parquet(market_path).sort(["Ticker", "Date"])
        df_s = pl.read_parquet(sector_path)
        df_f = pl.read_parquet(fund_path) if os.path.exists(fund_path) else None
        
        # Seed sector value chain in database
        try:
            seed_sector_value_chain(df_s)
        except Exception as e:
            print(f"⚠️ Failed to seed sector value chain (skipping/will fallback): {e}")
        
        print("📊 Calculating time-series features in Polars...")
        
        # Calculate features (moving averages, returns, std, etc.)
        df_ind = df_m.with_columns([
            (pl.col("Close") * pl.col("Volume")).alias("Value"),
            
            pl.col("Close").rolling_mean(window_size=20).over("Ticker").alias("MA_20"),
            pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("MA_50"),
            pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA_150"),
            pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
            
            pl.col("Volume").rolling_mean(window_size=50).over("Ticker").alias("Vol_MA_50"),
            (pl.col("Close") * pl.col("Volume")).rolling_mean(window_size=20).over("Ticker").alias("Value_MA_20"),
            
            (pl.col("High") - pl.col("Low")).rolling_mean(window_size=14).over("Ticker").alias("ATR_14"),
            (pl.col("Close") / pl.col("Close").shift(120).over("Ticker") - 1).alias("Return_6M"),
            
            pl.col("Close").rolling_std(window_size=5).over("Ticker").alias("STD_5"),
            pl.col("Close").rolling_std(window_size=20).over("Ticker").alias("STD_20"),
        ]).with_columns([
            pl.col("MA_200").shift(20).over("Ticker").alias("Prev_MA_200_20"),
            (pl.col("STD_5") / pl.when(pl.col("STD_20") > 0).then(pl.col("STD_20")).otherwise(1.0)).fill_null(1.0).alias("Tightness")
        ])
        
        # Calculate RS Rank Pct historically (per Date)
        print("⚡ Calculating historical Relative Strength (RS) Rank Percentiles...")
        df_ind = df_ind.with_columns([
            (pl.col("Return_6M").rank(descending=True).over("Date") / 
             pl.when(pl.col("Return_6M").count().over("Date") > 0)
             .then(pl.col("Return_6M").count().over("Date"))
             .otherwise(1) * 100).alias("RS_Rank_Pct")
        ])
        
        # Calculate Stage Status and Volume Dry Up
        df_ind = df_ind.with_columns([
            pl.when(
                (pl.col("Close") > pl.col("MA_150")) &
                (pl.col("Close") > pl.col("MA_200")) &
                (pl.col("MA_150") > pl.col("MA_200")) &
                (pl.col("MA_200") > pl.col("Prev_MA_200_20")) &
                (pl.col("MA_50") > pl.col("MA_150")) &
                (pl.col("MA_50") > pl.col("MA_200")) &
                (pl.col("Close") > pl.col("MA_50"))
            ).then(2).otherwise(1).alias("Stage_Status"),
            
            (pl.col("Volume") < pl.col("Vol_MA_50") * 0.5).alias("Volume_Dry_Up")
        ])
        
        # Join sectors
        print("🔗 Joining sector metadata...")
        df_merged = df_ind.join(df_s.select(["Code", "Sector"]), left_on="Ticker", right_on="Code", how="inner")
        
        # Join fundamentals
        if df_f is not None:
            print("🔗 Joining fundamental metadata...")
            df_merged = df_merged.join(df_f.select(["Ticker", "Revenue", "Operating_Income", "ROE"]), on="Ticker", how="left")
        else:
            df_merged = df_merged.with_columns([
                pl.lit(None).cast(pl.Float64).alias("Revenue"),
                pl.lit(None).cast(pl.Float64).alias("Operating_Income"),
                pl.lit(None).cast(pl.Float64).alias("ROE")
            ])
            
        # Clean null values and map to DB columns
        df_final = df_merged.select([
            pl.col("Ticker").alias("ticker"),
            pl.col("Date").alias("base_date"),
            pl.col("Close").cast(pl.Float64).alias("close_price"),
            pl.col("Change").cast(pl.Float64).alias("daily_change"),
            pl.col("Volume").cast(pl.Int64).alias("volume"),
            pl.col("Value").cast(pl.Int64).alias("value_amount"),
            pl.col("Value_MA_20").cast(pl.Int64).alias("value_ma_20"),
            pl.col("RS_Rank_Pct").fill_null(50.0).cast(pl.Int64).alias("rs_score"),
            pl.lit(0).cast(pl.Int64).alias("vcp_stage"),
            pl.col("Tightness").cast(pl.Float64).alias("tightness_score"),
            pl.col("Volume_Dry_Up").fill_null(False).cast(pl.Boolean).alias("volume_dry_up"),
            pl.col("Stage_Status").cast(pl.Int64).alias("stage_status"),
            pl.col("ATR_14").fill_null(0.0).cast(pl.Float64).alias("atr_value"),
            pl.col("Revenue").fill_null(0).cast(pl.Int64).alias("revenue"),
            pl.col("Operating_Income").fill_null(0).cast(pl.Int64).alias("operating_income"),
            pl.col("ROE").fill_null(0.0).cast(pl.Float64).alias("roe_ratio"),
            pl.lit(0.0).cast(pl.Float64).alias("eps_revision_rate"),
            pl.lit(False).cast(pl.Boolean).alias("earnings_growth"),
            pl.lit(0).cast(pl.Int64).alias("net_institution_buy"),
            pl.lit(0).cast(pl.Int64).alias("net_foreigner_buy"),
            pl.lit(0.0).cast(pl.Float64).alias("foreigner_ratio_slope")
        ]).drop_nulls(subset=["ticker", "base_date", "close_price"])
        
        # Insert in chunks of 100,000 rows to optimize database memory usage
        chunk_size = 100000
        total_rows = df_final.height
        print(f"📦 Starting migration of {total_rows:,} rows into PostgreSQL...")
        
        for i in range(0, total_rows, chunk_size):
            chunk = df_final.slice(i, chunk_size)
            print(f"  → Inserting rows {i:,} to {min(i + chunk_size, total_rows):,}...")
            bulk_insert_features(chunk)
            
        print("🎉 Migration completed successfully!")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Adaptive OS v5.0 PostgreSQL Database Migration CLI")
    parser.add_argument("--init-schema", action="store_true", help="Initialize PostgreSQL schemas and tables")
    parser.add_argument("--import-local", action="store_true", help="Migrate local Parquet data to PostgreSQL")
    args = parser.parse_args()
    
    # If no flags are provided, run both
    if not args.init_schema and not args.import_local:
        run_migration(init_db=True, import_local=True)
    else:
        run_migration(init_db=args.init_schema, import_local=args.import_local)
