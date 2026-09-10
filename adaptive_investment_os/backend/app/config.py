import os
from datetime import datetime
from dotenv import load_dotenv

# .env 파일 로드
load_dotenv()

# DART API 인증키
DART_API_KEY = os.getenv("DART_API_KEY", "")

# LLM API 인증키
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# PostgreSQL 데이터베이스 설정
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "stockscreen")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

# 토스증권 API 설정
TOSS_CLIENT_ID = os.getenv("TOSS_CLIENT_ID", "")
TOSS_CLIENT_SECRET = os.getenv("TOSS_CLIENT_SECRET", "")
TOSS_ACCOUNT_SEQ = os.getenv("TOSS_ACCOUNT_SEQ", "1")

# RSS 피드 설정
RSS_FEEDS = {
    "naver_economy": "https://news.naver.com/rss/section/101",
    "google_news_kr": "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko",
}

# 기본 설정값
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

# 수집 및 백테스트 시작 기준일
DEFAULT_START_DATE = "2023-01-01"
