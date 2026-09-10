import os
import sys
from datetime import datetime
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

# 환경변수 로드 (.env 파일에서)
load_dotenv()

# DART API 인증키
DART_API_KEY = os.getenv("DART_API_KEY", "")

# PostgreSQL 데이터베이스 설정
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "stockscreen")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# 토스증권 Open API 설정
TOSS_CLIENT_ID = os.getenv("TOSS_CLIENT_ID", "mock_id")
TOSS_CLIENT_SECRET = os.getenv("TOSS_CLIENT_SECRET", "mock_secret")
TOSS_ACCOUNT_SEQ = os.getenv("TOSS_ACCOUNT_SEQ", "1")

# 디렉토리 설정
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

# 데이터 저장 포맷
SAVE_FORMAT = "parquet"  # 고속 연산을 위해 parquet 권장

# 수집 기간 설정
END_DATE = datetime.today()

# 테스트 모드 여부 감지
if "--test" in sys.argv:
    print("⚠️ [Config] 테스트 모드(--test) 감지. 최근 5일 데이터만 수집합니다.")
    START_DATE = END_DATE - relativedelta(days=5)
else:
    START_DATE = END_DATE - relativedelta(years=3)

START_DATE_STR = START_DATE.strftime("%Y%m%d")
END_DATE_STR = END_DATE.strftime("%Y%m%d")
