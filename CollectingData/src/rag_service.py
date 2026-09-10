import os
import json
import polars as pl
from config import DATA_DIR, SAVE_FORMAT
from database_manager import get_connection, release_connection

class RAGService:
    def __init__(self):
        pass
        
    def get_sector_context(self, ticker: str) -> dict:
        """
        Retrieves the sector name, description, and list of peer stocks for a given ticker.
        Tries PostgreSQL query on sector_value_chain first; falls back to Polars on local files.
        """
        conn = None
        try:
            conn = get_connection()
            cursor = conn.cursor()
            
            # Query by checking if ticker exists as a key in JSONB constituent_tickers
            query = """
                SELECT sector_name, description, constituent_tickers
                FROM sector_value_chain
                WHERE constituent_tickers ? %s;
            """
            cursor.execute(query, (ticker,))
            row = cursor.fetchone()
            
            if row:
                sector_name = row[0]
                description = row[1]
                constituents = row[2] # dict
                
                # If it's a string, load it
                if isinstance(constituents, str):
                    constituents = json.loads(constituents)
                    
                peers = list(constituents.values())
                
                return {
                    "sector_name": sector_name,
                    "description": description,
                    "peers": peers[:10], # Limit to top 10 peers to prevent context overflow
                    "total_peers": len(peers)
                }
        except Exception as e:
            # Silent fallback
            pass
        finally:
            if conn:
                release_connection(conn)
                
        # Polars Fallback
        return self._get_sector_context_polars_fallback(ticker)
        
    def _get_sector_context_polars_fallback(self, ticker: str) -> dict:
        sector_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
        if not os.path.exists(sector_path):
            return {
                "sector_name": "기타",
                "description": "No sector database found.",
                "peers": [],
                "total_peers": 0
            }
            
        try:
            df_s = pl.read_parquet(sector_path)
            
            # Find the sector of the ticker
            ticker_row = df_s.filter(pl.col("Code") == ticker)
            if ticker_row.height == 0:
                return {
                    "sector_name": "기타",
                    "description": "Ticker not found in sector database.",
                    "peers": [],
                    "total_peers": 0
                }
                
            sector_name = ticker_row.item(0, "Sector")
            if not sector_name:
                sector_name = "기타"
                
            # Get peers in the same sector
            df_peers = df_s.filter(pl.col("Sector") == sector_name)
            peers = df_peers["Name"].to_list()
            
            return {
                "sector_name": sector_name,
                "description": f"Industry sector covering {sector_name} stocks.",
                "peers": peers[:10],
                "total_peers": len(peers)
            }
        except Exception as e:
            print(f"⚠️ RAG Polars fallback failed: {e}")
            return {
                "sector_name": "기타",
                "description": f"Fallback error: {e}",
                "peers": [],
                "total_peers": 0
            }
