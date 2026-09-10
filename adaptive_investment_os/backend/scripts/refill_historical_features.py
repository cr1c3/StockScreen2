import os
import sys
from datetime import datetime
from sqlalchemy import text

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

# Do NOT pass --test flag to ensure all 98 tickers are processed for correct RS rankings
sys.argv = ["refill_historical_features.py"]

from app.database import SessionLocal
from app.models.stock import DailyOHLCV
from app.pipeline.manager import PipelineManager
from scripts.populate_top_market import TOP_MARKET_TICKERS

def main():
    session = SessionLocal()
    # Get distinct trading dates between 2026-06-22 and 2026-07-20
    dates = session.execute(
        text("SELECT DISTINCT trade_date FROM daily_ohlcv WHERE trade_date >= '2026-06-22' AND trade_date <= '2026-07-20' ORDER BY trade_date ASC")
    ).fetchall()
    date_strs = [r[0] for r in dates]
    session.close()
    
    print(f"Refilling features for all {len(TOP_MARKET_TICKERS)} tickers on {len(date_strs)} dates: {date_strs}")
    
    manager = PipelineManager()
    
    for date_str in date_strs:
        print(f"\n==========================================")
        print(f"🔄 Processing date: {date_str}")
        print(f"==========================================")
        
        # Clear existing FeatureStore, FeatureSnapshot, MarketHealthHistory for this date
        session = SessionLocal()
        session.execute(text("DELETE FROM feature_store WHERE base_date = :d"), {"d": date_str})
        session.execute(text("DELETE FROM feature_snapshot WHERE snapshot_date = :d"), {"d": date_str})
        session.execute(text("DELETE FROM market_health_history WHERE base_date = :d"), {"d": date_str})
        session.commit()
        session.close()
        
        # Run pipeline with full market tickers list
        try:
            manager.run_daily_pipeline(
                target_date_str=date_str,
                days_back=380,
                custom_tickers=TOP_MARKET_TICKERS
            )
        except Exception as e:
            print(f"❌ Error on {date_str}: {e}")
            
    print("Done refilling historical features!")

if __name__ == "__main__":
    main()
