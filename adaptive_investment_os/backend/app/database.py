import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD, BASE_DIR

# PostgreSQL Connection URL
SQLALCHEMY_DATABASE_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

# Attempt to connect to PostgreSQL, fallback to SQLite if it fails
is_sqlite = False
try:
    # Test connection with a short timeout
    temp_engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"connect_timeout": 2}
    )
    with temp_engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    engine = temp_engine
    print("✅ Successfully connected to PostgreSQL.")
except Exception as e:
    print(f"⚠️ PostgreSQL connection failed ({e}). Falling back to SQLite...")
    is_sqlite = True
    sqlite_dir = os.path.join(BASE_DIR, "data")
    os.makedirs(sqlite_dir, exist_ok=True)
    SQLALCHEMY_DATABASE_URL = f"sqlite:///{os.path.join(sqlite_dir, 'stock_data_v6.db')}"
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False}
    )
    print(f"✅ SQLite engine created at {SQLALCHEMY_DATABASE_URL}")

# Sessionmaker
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base model
Base = declarative_base()

def get_db():
    """FastAPI Dependency to get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def ensure_schema_migrations(target_engine=None):
    """Idempotent schema migrations for columns added after initial table creation."""
    eng = target_engine or engine
    try:
        insp = inspect(eng)
        if insp.has_table("investor_flow"):
            cols = {c["name"] for c in insp.get_columns("investor_flow")}
            if "foreign_hold_ratio" not in cols:
                with eng.begin() as conn:
                    conn.execute(text("ALTER TABLE investor_flow ADD COLUMN foreign_hold_ratio NUMERIC(6, 2)"))
                print("✅ [DB Migration] Added investor_flow.foreign_hold_ratio column.")

        if insp.has_table("portfolio_state"):
            p_cols = {c["name"] for c in insp.get_columns("portfolio_state")}
            additions = [
                ("entry_date", "DATE"),
                ("initial_quantity", "NUMERIC(12, 2)"),
                ("partial_taken", "BOOLEAN DEFAULT 0"),
                ("first_target", "NUMERIC(12, 2)"),
                ("sector", "VARCHAR(100)"),
            ]
            if eng.dialect.name == "postgresql":
                additions[2] = ("partial_taken", "BOOLEAN DEFAULT FALSE")
            for col_name, col_type in additions:
                if col_name not in p_cols:
                    with eng.begin() as conn:
                        conn.execute(text(f"ALTER TABLE portfolio_state ADD COLUMN {col_name} {col_type}"))
                    print(f"✅ [DB Migration] Added portfolio_state.{col_name} column.")
    except Exception as e:
        print(f"⚠️ [DB Migration] Schema migration check warning: {e}")


def init_db_extensions():
    """Initialize pgvector and TimescaleDB extensions if available"""
    if is_sqlite:
        print("ℹ️ Skipping pgvector and TimescaleDB extension checks for SQLite.")
        return
        
    with engine.connect() as conn:
        # pgvector extension check
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgvector;"))
            conn.commit()
            print("✅ pgvector extension enabled.")
        except Exception as e:
            print(f"⚠️ Failed to enable pgvector: {e}")
            
        # TimescaleDB extension check
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb;"))
            conn.commit()
            print("✅ TimescaleDB extension enabled.")
        except Exception as e:
            print(f"⚠️ TimescaleDB extension check failed: {e}")

def create_timescale_hypertable():
    """Create TimescaleDB hypertable for daily_ohlcv if not exists"""
    if is_sqlite:
        print("ℹ️ Skipping TimescaleDB hypertable creation for SQLite.")
        return
        
    with engine.connect() as conn:
        try:
            # check if hypertable exists or make it a hypertable
            # TimescaleDB's create_hypertable will fail if already a hypertable, so we check first
            res = conn.execute(text(
                "SELECT * FROM timescaledb_information.hypertables WHERE hypertable_name = 'daily_ohlcv';"
            )).fetchone()
            
            if not res:
                conn.execute(text(
                    "SELECT create_hypertable('daily_ohlcv', 'trade_date', if_not_exists => TRUE);"
                ))
                conn.commit()
                print("✅ daily_ohlcv converted to TimescaleDB Hypertable.")
            else:
                print("ℹ️ daily_ohlcv is already a TimescaleDB Hypertable.")
        except Exception as e:
            print(f"⚠️ TimescaleDB hypertable creation failed (falling back to standard table): {e}")

