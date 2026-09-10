import os
import yaml
import polars as pl
from config import DATA_DIR, SAVE_FORMAT
from database_manager import get_connection, release_connection

class RuleEngine:
    def __init__(self, policy_path=None):
        if policy_path is None:
            # Default path
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            policy_path = os.path.join(base_dir, "configuration", "policies", "decision_policy.yaml")
        
        self.policy_path = policy_path
        self.policy = self.load_policy()
        
    def load_policy(self):
        try:
            with open(self.policy_path, "r", encoding="utf-8") as f:
                policy = yaml.safe_load(f)
            print(f"✅ Policy '{policy['metadata']['name']}' loaded successfully.")
            return policy
        except Exception as e:
            print(f"⚠️ Failed to load policy from {self.policy_path}: {e}")
            # Return a default fallback policy
            return {
                "rule_constraints": {
                    "min_rs_rating": 90,
                    "allowed_stages": [2],
                    "volume_dry_up_required": True
                },
                "decision_weights": {
                    "fundamental_momentum": 0.30,
                    "technical_structure": 0.35,
                    "supply_demand_flow": 0.35
                },
                "risk_management": {
                    "max_portfolio_allocation": 0.20,
                    "default_stop_loss_atr_multiplier": 1.5
                }
            }

    def filter_candidates(self, base_date: str) -> list:
        """
        Filters candidates using the policy constraints.
        Attempts PostgreSQL execution first; falls back to Polars processing on local Parquet files.
        """
        constraints = self.policy.get("rule_constraints", {})
        min_rs = constraints.get("min_rs_rating", 90)
        allowed_stages = constraints.get("allowed_stages", [2])
        dry_up_req = constraints.get("volume_dry_up_required", True)
        
        # Try PostgreSQL
        conn = None
        try:
            conn = get_connection()
            cursor = conn.cursor()
            
            # Construct PostgreSQL query based on allowed_stages array
            query = """
                SELECT ticker, close_price, daily_change, volume, value_amount, rs_score, tightness_score, volume_dry_up, stage_status, atr_value
                FROM feature_store
                WHERE base_date = %s
                  AND rs_score >= %s
                  AND stage_status = ANY(%s)
                  AND (volume_dry_up = %s OR %s = FALSE);
            """
            
            cursor.execute(query, (base_date, min_rs, allowed_stages, dry_up_req, dry_up_req))
            rows = cursor.fetchall()
            
            candidates = []
            for r in rows:
                candidates.append({
                    "Ticker": r[0],
                    "Close": float(r[1]),
                    "Change": float(r[2]),
                    "Volume": int(r[3]),
                    "Value": int(r[4]),
                    "RS_Score": int(r[5]),
                    "Tightness": float(r[6]),
                    "Volume_Dry_Up": bool(r[7]),
                    "Stage_Status": int(r[8]),
                    "ATR": float(r[9])
                })
            
            print(f"📊 PostgreSQL Filter returned {len(candidates)} candidates.")
            return candidates
            
        except Exception as db_err:
            print(f"⚠️ PostgreSQL filter query failed ({db_err}). Falling back to Polars + Parquet processing...")
        finally:
            if conn:
                release_connection(conn)
                
        # Polars Fallback
        return self._filter_candidates_polars_fallback(base_date, min_rs, allowed_stages, dry_up_req)

    def _filter_candidates_polars_fallback(self, base_date: str, min_rs: int, allowed_stages: list, dry_up_req: bool) -> list:
        market_path = os.path.join(DATA_DIR, f"krx_market_3years.{SAVE_FORMAT}")
        if not os.path.exists(market_path):
            print("❌ Local Parquet file not found. Ingestion/fetching is required first.")
            return []
            
        try:
            df_m = pl.read_parquet(market_path)
            
            # Format Date column to string YYYY-MM-DD for matching
            df_m = df_m.with_columns(pl.col("Date").dt.strftime("%Y-%m-%d").alias("Date_Str"))
            
            # Group by ticker and sort
            df_m = df_m.sort(["Ticker", "Date"])
            
            # Calculate minimal features required for filtering
            df_features = df_m.with_columns([
                (pl.col("Close") * pl.col("Volume")).alias("Value"),
                pl.col("Close").rolling_mean(window_size=50).over("Ticker").alias("MA_50"),
                pl.col("Close").rolling_mean(window_size=150).over("Ticker").alias("MA_150"),
                pl.col("Close").rolling_mean(window_size=200).over("Ticker").alias("MA_200"),
                pl.col("Volume").rolling_mean(window_size=50).over("Ticker").alias("Vol_MA_50"),
                (pl.col("Close") / pl.col("Close").shift(120).over("Ticker") - 1).alias("Return_6M"),
                (pl.col("High") - pl.col("Low")).rolling_mean(window_size=14).over("Ticker").alias("ATR"),
                pl.col("Close").rolling_std(window_size=5).over("Ticker").alias("STD_5"),
                pl.col("Close").rolling_std(window_size=20).over("Ticker").alias("STD_20"),
            ]).with_columns([
                pl.col("MA_200").shift(20).over("Ticker").alias("Prev_MA_200_20"),
                (pl.col("STD_5") / pl.when(pl.col("STD_20") > 0).then(pl.col("STD_20")).otherwise(1.0)).fill_null(1.0).alias("Tightness")
            ])
            
            # Filter base date records
            df_today = df_features.filter(pl.col("Date_Str") == base_date)
            if df_today.height == 0:
                print(f"ℹ️ Base date {base_date} has no records in local Parquet file.")
                return []
                
            # Calculate RS Score historically on base date
            num_stocks = df_today.height
            df_today = df_today.with_columns([
                (pl.col("Return_6M").rank(descending=True) / num_stocks * 100).alias("RS_Rank_Pct")
            ])
            
            # Calculate stage status
            df_today = df_today.with_columns([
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
            
            # Apply Policy filter logic in Polars
            df_filtered = df_today.filter(
                (pl.col("RS_Rank_Pct") >= min_rs) &
                (pl.col("Stage_Status").is_in(allowed_stages))
            )
            
            if dry_up_req:
                df_filtered = df_filtered.filter(pl.col("Volume_Dry_Up") == True)
                
            candidates = []
            for row in df_filtered.to_dicts():
                candidates.append({
                    "Ticker": row["Ticker"],
                    "Close": float(row["Close"]),
                    "Change": float(row["Change"]),
                    "Volume": int(row["Volume"]),
                    "Value": int(row["Value"]),
                    "RS_Score": int(row["RS_Rank_Pct"]),
                    "Tightness": float(row["Tightness"]),
                    "Volume_Dry_Up": bool(row["Volume_Dry_Up"]),
                    "Stage_Status": int(row["Stage_Status"]),
                    "ATR": float(row["ATR"]) if row["ATR"] is not None else 0.0
                })
                
            print(f"📊 Polars Fallback Filter returned {len(candidates)} candidates.")
            return candidates
            
        except Exception as e:
            print(f"❌ Polars fallback calculation failed: {e}")
            return []
