import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlite3
import pandas as pd
from pykrx import stock
from datetime import datetime, timedelta
import time
import sys
import os

class SyncManager:
    def __init__(self, db_path="data/stock_data.db", ticker_csv="data/all_tickers_naver.csv"):
        self.db_path = db_path
        self.ticker_csv = ticker_csv
        self.conn = sqlite3.connect(self.db_path)
        self._init_db()

    def _init_db(self):
        """거래량 인덱스 등 데이터베이스 최적화"""
        cursor = self.conn.cursor()
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_volume ON ohlcv (volume)")
        self.conn.commit()

    def get_last_trading_day(self):
        """가장 최근 거래일(영업일)을 계산합니다."""
        now = datetime.now()
        # 장 중(15:40 이전)이면 어제 데이터를 목표로 함
        if now.hour < 16:
            target = now - timedelta(days=1)
        else:
            target = now
            
        # 주말(토:5, 일:6)이면 금요일로 조정
        while target.weekday() >= 5:
            target -= timedelta(days=1)
            
        return target.strftime('%Y-%m-%d')

    def check_if_fully_updated(self, last_trading_day):
        """삼성전자(005930)를 기준으로 시장 전체가 이미 업데이트되었는지 확인합니다."""
        query = "SELECT MAX(date) FROM ohlcv WHERE symbol = '005930'"
        cursor = self.conn.cursor()
        cursor.execute(query)
        res = cursor.fetchone()
        
        if res and res[0] >= last_trading_day:
            return True
        return False

    def sync_all(self):
        last_trading_day = self.get_last_trading_day()
        print(f"📅 오늘: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"🎯 목표 거래일: {last_trading_day}")

        # 1. 스마트 스킵 로직: 주말/공휴일 및 이미 최신인 경우 즉시 종료
        if self.check_if_fully_updated(last_trading_day):
            print(f"✅ [Smart Skip] 이미 {last_trading_day}까지의 데이터가 모두 축적되어 있습니다. 동기화를 종료합니다.")
            return

        if not os.path.exists(self.ticker_csv):
            print(f"Error: {self.ticker_csv} 파일이 없습니다.")
            return

        stocks_df = pd.read_csv(self.ticker_csv)
        stocks_df['Symbol'] = stocks_df['Symbol'].astype(str).str.zfill(6)
        
        total = len(stocks_df)
        success_count = 0
        skip_count = 0
        error_count = 0
        start_time = time.time()

        print(f"🚀 증분 동기화 시작 (대상: {total}개 종목)")
        print("-" * 60)

        # 2. 개별 종목 업데이트 (pykrx 사용으로 안정성 극대화)
        for i, row in stocks_df.iterrows():
            symbol = row['Symbol']
            name = row['Name']
            
            # DB에서 이 종목의 마지막 저장 날짜 확인
            cursor = self.conn.cursor()
            cursor.execute("SELECT MAX(date) FROM ohlcv WHERE symbol = ?", (symbol,))
            last_date = cursor.fetchone()[0]
            
            if last_date and last_date >= last_trading_day:
                skip_count += 1
                continue
            
            # 시작일 설정 (마지막 날짜 다음날부터)
            start_str = (datetime.strptime(last_date, '%Y-%m-%d') + timedelta(days=1)).strftime('%Y%m%d') if last_date else "20240101"
            end_str = last_trading_day.replace("-", "")

            try:
                # pykrx는 한국 시장에 가장 안정적이고 무료임
                df = stock.get_market_ohlcv_by_date(start_str, end_str, symbol)
                
                if not df.empty:
                    df = df.reset_index()
                    df = df.iloc[:, :6]
                    df.columns = ['date', 'open', 'high', 'low', 'close', 'volume']
                    df['symbol'] = symbol
                    df['date'] = df['date'].dt.strftime('%Y-%m-%d')
                    
                    # 필수 컬럼만 추출하여 저장
                    df_to_save = df[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume']].dropna()
                    
                    # 거래량 데이터가 0인 경우(거래정지 등)도 모멘텀 확인을 위해 일단 저장
                    df_to_save.to_sql('ohlcv', self.conn, if_exists='append', index=False, method=self._upsert_method)
                    success_count += 1
                else:
                    skip_count += 1

            except Exception as e:
                error_count += 1
                if error_count < 5:
                    print(f"\n[Error] {symbol} ({name}): {e}")
                
            # 진행 상태 출력
            progress = (i + 1) / total * 100
            sys.stdout.write(f"\r[{i+1}/{total}] {progress:.1f}% | 성공: {success_count} | 건너뜀: {skip_count} | 에러: {error_count} | 현재: {name}")
            sys.stdout.flush()
            
            # 50개마다 커밋하여 DB 안정성 확보
            if success_count % 50 == 0:
                self.conn.commit()
            
            # pykrx는 속도가 빠르지만 서버 부하 방지를 위해 아주 짧게 대기
            time.sleep(0.05)

        self.conn.commit()
        print(f"\n\n✅ 동기화 완료! (소요 시간: {(time.time()-start_time)/60:.1f}분)")
        print(f" - 신규 업데이트: {success_count}개 종목")
        print(f" - 최신 상태 유지: {skip_count}개 종목")

    def _upsert_method(self, table, conn, keys, data_iter):
        """SQLite UPSERT 처리"""
        columns = ', '.join(keys)
        placeholders = ', '.join(['?'] * len(keys))
        sql = f"INSERT OR REPLACE INTO {table.name} ({columns}) VALUES ({placeholders})"
        conn.executemany(sql, data_iter)

    def fill_data_gaps(self):
        """기존 데이터베이스 내에서 이빨 빠진 날짜(Missing Dates)를 탐지하고 복구합니다."""
        print("🔍 데이터 누락(Gap) 검사를 시작합니다...")
        
        # 1. 삼성전자(005930)를 기준으로 전체 영업일 목록 추출
        cursor = self.conn.cursor()
        cursor.execute("SELECT DISTINCT date FROM ohlcv WHERE symbol = '005930' ORDER BY date")
        trading_days = [row[0] for row in cursor.fetchall()]
        
        if not trading_days:
            print("기준 데이터(삼성전자)가 부족합니다. 먼저 전체 동기화를 진행해주세요.")
            return

        print(f"총 {len(trading_days)}일의 영업일 기준력이 준비되었습니다.")

        if not os.path.exists(self.ticker_csv):
            print(f"Error: {self.ticker_csv} 파일이 없습니다.")
            return

        stocks_df = pd.read_csv(self.ticker_csv)
        stocks_df['Symbol'] = stocks_df['Symbol'].astype(str).str.zfill(6)
        
        gaps_found = 0
        success_count = 0
        
        # 2. 모든 데이터 메모리에 로드
        print("전체 데이터 로드 중 (약 1~2초 소요)...")
        cursor.execute("SELECT symbol, date FROM ohlcv")
        existing_records = set(cursor.fetchall())
        
        # 각 종목의 min, max date 가져오기 (상장일 이전 데이터는 검사 방지용)
        cursor.execute("SELECT symbol, MIN(date), MAX(date) FROM ohlcv GROUP BY symbol")
        stock_ranges = {row[0]: (row[1], row[2]) for row in cursor.fetchall()}

        print("누락일 탐지 및 복구 중...")
        for i, row in stocks_df.iterrows():
            symbol = row['Symbol']
            name = row['Name']
            
            if symbol not in stock_ranges:
                continue
                
            min_date, max_date = stock_ranges[symbol]
            
            # 해당 종목의 기대 영업일 (상장일 ~ 최근 업데이트일)
            expected_days = [d for d in trading_days if min_date <= d <= max_date]
            missing_days = []
            
            for d in expected_days:
                if (symbol, d) not in existing_records:
                    missing_days.append(d)
                    
            if not missing_days:
                continue
                
            gaps_found += len(missing_days)
            print(f"[{name}({symbol})] 누락일 발견: {len(missing_days)}일 ({missing_days[0]} 등)")
            
            # 누락일 복구
            for missing_date in missing_days:
                start_str = missing_date.replace("-", "")
                
                try:
                    df = stock.get_market_ohlcv_by_date(start_str, start_str, symbol)
                    if not df.empty:
                        df = df.reset_index()
                        df = df.iloc[:, :6]
                        df.columns = ['date', 'open', 'high', 'low', 'close', 'volume']
                        df['symbol'] = symbol
                        df['date'] = df['date'].dt.strftime('%Y-%m-%d')
                        
                        df_to_save = df[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume']].dropna()
                        df_to_save.to_sql('ohlcv', self.conn, if_exists='append', index=False, method=self._upsert_method)
                        success_count += 1
                        print(f"  -> {missing_date} 복구 성공")
                except Exception as e:
                    print(f"  -> [복구 실패] {missing_date}: {e}")
                time.sleep(0.05) # 서버 부하 방지
            
            self.conn.commit()
            
        print(f"\n✅ 누락 데이터 검사 및 복구 완료!")
        print(f" - 발견된 전체 누락일 수: {gaps_found}건")
        print(f" - 성공적 복구 데이터 수: {success_count}건")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="데이터 동기화 매니저")
    parser.add_argument("--fill-gaps", action="store_true", help="누락된 과거 데이터를 탐지하고 복구합니다.")
    args = parser.parse_args()
    
    sync = SyncManager()
    if args.fill_gaps:
        sync.fill_data_gaps()
    else:
        sync.sync_all()
