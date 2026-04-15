import sqlite3
import pandas as pd
import os
import glob
from datetime import datetime

class DatabaseManager:
    def __init__(self, db_path="data/stock_data.db"):
        self.db_path = db_path
        # 데이터베이스 파일을 절대 경로로 확실히 지정
        self.abs_db_path = os.path.abspath(self.db_path)
        print(f"Connecting to database at: {self.abs_db_path}")
        self.conn = sqlite3.connect(self.abs_db_path)
        self._create_tables()

    def _create_tables(self):
        cursor = self.conn.cursor()
        # 테이블이 없을 때만 생성 (DROP 제거)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ohlcv (
                symbol TEXT,
                date TEXT,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                volume REAL,
                PRIMARY KEY (symbol, date)
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_symbol ON ohlcv (symbol)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_date ON ohlcv (date)")
        self.conn.commit()

    def get_existing_data_count(self):
        cursor = self.conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM ohlcv")
        return cursor.fetchone()[0]

    def migrate_csv_to_db(self, data_dir="data"):
        csv_files = glob.glob(os.path.join(data_dir, "*.csv"))
        total = len(csv_files)
        
        existing_count = self.get_existing_data_count()
        print(f"현재 DB 내 데이터 수: {existing_count:,}행")
        print(f"총 {total}개 CSV 마이그레이션 시작...")

        inserted_count = 0
        error_count = 0

        for i, file_path in enumerate(csv_files):
            symbol = os.path.basename(file_path).replace(".csv", "")
            try:
                # 데이터 로드 시 날짜 파싱 및 헤더 정규화
                df = pd.read_csv(file_path, skiprows=3, header=None)
                if df.empty: continue

                df.columns = ['date', 'close', 'high', 'low', 'open', 'volume']
                df['symbol'] = symbol
                df['date'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')
                
                df_to_save = df[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume']].dropna()
                
                # INSERT OR REPLACE로 중복 데이터 처리
                df_to_save.to_sql('ohlcv', self.conn, if_exists='append', index=False, method=self._upsert_method)
                
                inserted_count += len(df_to_save)
                
                if (i+1) % 500 == 0:
                    self.conn.commit()
                    print(f"  진행 완료: {i+1}/{total} (현재 총 {inserted_count}행 저장됨)")
            except Exception as e:
                error_count += 1
                if error_count < 10: # 초기 몇 개의 에러만 상세 출력
                    print(f"  Error in {symbol}: {e}")
                continue
        
        self.conn.commit()
        print(f"\n마이그레이션 최종 완료!")
        print(f" - 총 파일 수: {total}")
        print(f" - 총 저장 행 수: {inserted_count}")
        print(f" - 실패 파일 수: {error_count}")

    def _upsert_method(self, table, conn, keys, data_iter):
        """SQLite 전용 UPSERT 처리 (INSERT OR REPLACE)"""
        from sqlite3 import IntegrityError
        columns = ', '.join(keys)
        placeholders = ', '.join(['?'] * len(keys))
        sql = f"INSERT OR REPLACE INTO {table.name} ({columns}) VALUES ({placeholders})"
        conn.executemany(sql, data_iter)

if __name__ == "__main__":
    db_mgr = DatabaseManager()
    db_mgr.migrate_csv_to_db()
