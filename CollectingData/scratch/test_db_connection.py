import sys
import os

# Add src to system path
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from config import DB_HOST, DB_PORT, DB_NAME, DB_USER
from database_manager import get_connection, init_schema, release_connection

def test_db():
    print("=" * 60)
    print(" 🛠️ PostgreSQL Connection & Schema Verification")
    print("=" * 60)
    print(f"Target DB Host: {DB_HOST}")
    print(f"Target DB Port: {DB_PORT}")
    print(f"Target DB Name: {DB_NAME}")
    print(f"Target DB User: {DB_USER}")
    print("-" * 60)
    
    conn = None
    try:
        print("🔌 Attempting to connect to PostgreSQL...")
        conn = get_connection()
        print("✅ Successfully connected to PostgreSQL database!")
        
        print("\n🔨 Testing table schema initialization...")
        init_schema()
        
        # Verify tables created
        cursor = conn.cursor()
        cursor.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
            AND table_name IN ('feature_store', 'decision_weights', 'trade_journal', 'weights_history');
        """)
        tables = [row[0] for row in cursor.fetchall()]
        print(f"✅ Verified tables in database: {tables}")
        
        if len(tables) == 4:
            print("\n🎉 ALL TESTS PASSED! Your Feature Store database is fully operational.")
        else:
            print(f"\n⚠️ Missing tables (expected 4, found {len(tables)}). Schema may be incomplete.")
            
    except Exception as e:
        print("\n❌ Connection or Schema Initialization FAILED!")
        print(f"Error Details: {e}")
        print("\n💡 Troubleshooting Tips:")
        print("  1. Check if your PostgreSQL server is running.")
        print("  2. If using Docker, start a container: docker run --name postgres-db -e POSTGRES_PASSWORD=your_pwd -p 5432:5432 -d postgres")
        print("  3. Ensure the database name exists: CREATE DATABASE stockscreen;")
        print("  4. Verify the credentials in your .env file.")
    finally:
        if conn:
            release_connection(conn)
    print("=" * 60)

if __name__ == "__main__":
    test_db()
