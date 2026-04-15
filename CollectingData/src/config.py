import os
import sys
from datetime import datetime
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv

# 환경변수 로드 (.env 파일에서)
load_dotenv()

# DART API 인증키
DART_API_KEY = os.getenv("DART_API_KEY", "")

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
