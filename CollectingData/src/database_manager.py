import os
import io
import psycopg2
from psycopg2 import pool
from psycopg2.extras import execute_values
from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

# Connection Pool instance
_connection_pool = None

def get_connection_pool():
    global _connection_pool
    if _connection_pool is None:
        try:
            # Min 2 connections, Max 10 connections
            _connection_pool = psycopg2.pool.SimpleConnectionPool(
                2, 10,
                host=DB_HOST,
                port=DB_PORT,
                database=DB_NAME,
                user=DB_USER,
                password=DB_PASSWORD
            )
            print("✅ PostgreSQL Connection Pool Initialized.")
        except Exception as e:
            print(f"❌ Failed to initialize connection pool: {e}")
            raise e
    return _connection_pool

def get_connection():
    try:
        pool = get_connection_pool()
        return pool.getconn()
    except Exception as e:
        # Fallback to direct connection if pool fails
        return psycopg2.connect(
            host=DB_HOST,
            port=DB_PORT,
            database=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD
        )

def release_connection(conn):
    try:
        pool = get_connection_pool()
        pool.putconn(conn)
    except Exception:
        if conn:
            conn.close()

def init_schema():
    """
    Initializes PostgreSQL tables required for Adaptive Investment OS v5.0.
    Checks pgvector availability and logs status.
    """
    conn = get_connection()
    cursor = conn.cursor()
    try:
        # 1. pgvector Extension check
        try:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS pgvector;")
            conn.commit()
            print("✅ pgvector extension enabled.")
            has_vector = True
        except Exception as e:
            conn.rollback()
            print(f"⚠️ pgvector extension check failed (embeddings won't be fully operational): {e}")
            has_vector = False

        # 2. CREATE feature_store
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS feature_store (
                ticker VARCHAR(10) NOT NULL,
                base_date DATE NOT NULL,
                close_price NUMERIC(12, 2) NOT NULL,
                daily_change NUMERIC(6, 2) NOT NULL,
                volume BIGINT NOT NULL,
                value_amount BIGINT NOT NULL,
                value_ma_20 BIGINT NOT NULL,
                rs_score INT NOT NULL,
                vcp_stage INT NOT NULL,
                tightness_score NUMERIC(5, 2) NOT NULL,
                volume_dry_up BOOLEAN NOT NULL,
                stage_status INT NOT NULL,
                atr_value NUMERIC(10, 2) NOT NULL,
                revenue BIGINT,
                operating_income BIGINT,
                roe_ratio NUMERIC(5, 2),
                eps_revision_rate NUMERIC(5, 2),
                earnings_growth BOOLEAN DEFAULT FALSE,
                net_institution_buy BIGINT NOT NULL,
                net_foreigner_buy BIGINT NOT NULL,
                foreigner_ratio_slope NUMERIC(5, 2),
                PRIMARY KEY (ticker, base_date)
            );
        """)
        
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_feature_store_date_ticker ON feature_store(base_date, ticker);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_feature_store_rs_score ON feature_store(rs_score) WHERE stage_status = 2;")

        # 3. CREATE decision_weights
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS decision_weights (
                policy_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                policy_name VARCHAR(100) NOT NULL UNIQUE,
                version VARCHAR(10) NOT NULL DEFAULT '5.0',
                min_rs_rating INT NOT NULL DEFAULT 90,
                allowed_stages INT[] NOT NULL DEFAULT '{2}',
                volume_dry_up_required BOOLEAN NOT NULL DEFAULT TRUE,
                fundamental_momentum_weight NUMERIC(3, 2) NOT NULL DEFAULT 0.30,
                technical_structure_weight NUMERIC(3, 2) NOT NULL DEFAULT 0.35,
                supply_demand_flow_weight NUMERIC(3, 2) NOT NULL DEFAULT 0.35,
                max_portfolio_allocation NUMERIC(3, 2) NOT NULL DEFAULT 0.20,
                atr_multiplier NUMERIC(3, 2) NOT NULL DEFAULT 1.5,
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # 4. CREATE trade_journal
        embedding_type = "vector(1536)" if has_vector else "REAL[]"
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS trade_journal (
                journal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                ticker VARCHAR(10) NOT NULL,
                policy_id UUID REFERENCES decision_weights(policy_id),
                entry_date DATE NOT NULL,
                exit_date DATE,
                entry_price NUMERIC(12, 2) NOT NULL,
                exit_price NUMERIC(12, 2),
                position_size_pct NUMERIC(5, 2) NOT NULL,
                realized_return NUMERIC(6, 2),
                technical_score_at_buy INT NOT NULL,
                fundamental_score_at_buy INT NOT NULL,
                supply_demand_score_at_buy INT NOT NULL,
                user_notes TEXT,
                catalyst_embedding {embedding_type},
                created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_trade_journal_ticker ON trade_journal(ticker);")

        # 5. CREATE weights_history
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS weights_history (
                history_id SERIAL PRIMARY KEY,
                policy_id UUID REFERENCES decision_weights(policy_id),
                old_fundamental_weight NUMERIC(3, 2) NOT NULL,
                old_technical_weight NUMERIC(3, 2) NOT NULL,
                old_supply_demand_weight NUMERIC(3, 2) NOT NULL,
                new_fundamental_weight NUMERIC(3, 2) NOT NULL,
                new_technical_weight NUMERIC(3, 2) NOT NULL,
                new_supply_demand_weight NUMERIC(3, 2) NOT NULL,
                update_reason TEXT NOT NULL,
                changed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # Seed default policy if not exists
        cursor.execute("""
            INSERT INTO decision_weights (policy_name, version, min_rs_rating, allowed_stages, volume_dry_up_required)
            VALUES ('Minervini Momentum Breakout Policy', '5.0', 90, '{2}', TRUE)
            ON CONFLICT (policy_name) DO NOTHING;
        """)

        # 6. CREATE sector_value_chain
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS sector_value_chain (
                sector_name VARCHAR(100) PRIMARY KEY,
                description TEXT,
                constituent_tickers JSONB NOT NULL,
                sector_embedding {embedding_type},
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """)

        conn.commit()
        print("✅ Database Schema initialized successfully.")
    except Exception as e:
        conn.rollback()
        print(f"❌ Failed to initialize schema: {e}")
        raise e
    finally:
        release_connection(conn)

def seed_sector_value_chain(df_sectors):
    """
    Seeds the sector_value_chain table with aggregated sector ticker mappings.
    """
    if df_sectors is None or df_sectors.height == 0:
        return
        
    # Group sectors and tickers
    sector_map = {}
    for row in df_sectors.to_dicts():
        sec = row.get("Sector")
        code = row.get("Code")
        name = row.get("Name")
        if sec and code:
            if sec not in sector_map:
                sector_map[sec] = {}
            sector_map[sec][code] = name
            
    conn = get_connection()
    cursor = conn.cursor()
    try:
        print(f"🌱 Seeding {len(sector_map)} sectors into sector_value_chain...")
        for sec, constituents in sector_map.items():
            desc = f"Industry sector covering {sec} stocks."
            cursor.execute("""
                INSERT INTO sector_value_chain (sector_name, description, constituent_tickers, updated_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (sector_name) 
                DO UPDATE SET constituent_tickers = EXCLUDED.constituent_tickers, updated_at = NOW();
            """, (sec, desc, json.dumps(constituents)))
            
        conn.commit()
        print("✅ Sector value chain seeded successfully.")
    except Exception as e:
        conn.rollback()
        print(f"❌ Failed to seed sector value chain: {e}")
        raise e
    finally:
        release_connection(conn)

def bulk_insert_features(df_polars):
    """
    Inserts a Polars DataFrame into the feature_store table using PostgreSQL COPY command.
    Highly optimized for millions of rows.
    """
    if df_polars.height == 0:
        return
        
    conn = get_connection()
    cursor = conn.cursor()
    try:
        # Convert Polars DataFrame to a CSV buffer (excluding header)
        # Note: We must ensure columns in DataFrame match database table columns
        cols = [
            "ticker", "base_date", "close_price", "daily_change", "volume", "value_amount",
            "value_ma_20", "rs_score", "vcp_stage", "tightness_score", "volume_dry_up",
            "stage_status", "atr_value", "revenue", "operating_income", "roe_ratio",
            "eps_revision_rate", "earnings_growth", "net_institution_buy", "net_foreigner_buy",
            "foreigner_ratio_slope"
        ]
        
        # Ensure DataFrame has all columns in correct order, fill missing fundamentals with null
        for col in cols:
            if col not in df_polars.columns:
                df_polars = df_polars.with_columns(pl.lit(None).alias(col))
                
        df_to_copy = df_polars.select(cols)
        
        # Save to memory buffer as tab-separated values
        buffer = io.BytesIO()
        df_to_copy.write_csv(buffer, separator="\t", include_header=False, null_value="")
        buffer.seek(0)
        
        # Perform COPY expert
        cursor.copy_expert(f"""
            COPY feature_store ({",".join(cols)})
            FROM STDIN WITH (FORMAT text, NULL '', DELIMITER '\t')
        """, buffer)
        
        conn.commit()
        print(f"✅ Bulk inserted {df_polars.height} rows into feature_store.")
    except Exception as e:
        conn.rollback()
        print(f"❌ Bulk insert failed: {e}")
        raise e
    finally:
        release_connection(conn)
