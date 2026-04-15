from google import genai
import os
from dotenv import load_dotenv
import json
import sqlite3

load_dotenv()

class AIAnalysis:
    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        if api_key:
            self.client = genai.Client(api_key=api_key)
            self.model_name = 'gemini-2.5-flash'
        else:
            self.client = None
            print("Warning: GEMINI_API_KEY not found in environment variables.")
        self.db_path = "data/stock_data.db"
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ai_cache (
                    symbol TEXT,
                    date TEXT,
                    score INTEGER,
                    reason TEXT,
                    PRIMARY KEY (symbol, date)
                )
            """)
            conn.commit()

    def get_cached_sentiment(self, symbol, date):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT score, reason FROM ai_cache WHERE symbol=? AND date=?", (symbol, date))
            row = cursor.fetchone()
            if row: return {"score": row[0], "reason": row[1]}
        return None

    def set_cached_sentiment(self, symbol, date, score, reason):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT OR REPLACE INTO ai_cache (symbol, date, score, reason) VALUES (?, ?, ?, ?)", (symbol, date, score, reason))
            conn.commit()

    def analyze_themes(self, news_text):
        """
        수집된 뉴스 텍스트를 분석하여 현재 가장 강한 테마 TOP 3를 선정합니다.
        """
        if not self.client:
            return ["테마 분석 불가 (API 키 없음)"], {}

        prompt = f"""
        다음은 최근 한국 주식 시장의 뉴스 헤드라인들입니다.
        이 내용들을 바탕으로 현재 시장을 주도하고 있는 '강한 테마' TOP 3를 선정하고, 
        각 테마에 대한 요약과 강도(1~10)를 매겨주세요.
        
        뉴스 데이터:
        {news_text}
        
        응답 형식 (JSON):
        {{
            "themes": [
                {{"name": "테마명", "summary": "요약", "score": 8}},
                ...
            ]
        }}
        """
        
        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    self.client.models.generate_content,
                    model=self.model_name,
                    contents=prompt
                )
                response = future.result(timeout=10) # 10초 타임아웃
                
            # JSON 응답 추출 (Markdown 코드 블록 제거 등)
            content = response.text
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            return json.loads(content)
        except concurrent.futures.TimeoutError:
            print("AI 테마 분석 응답 지연 (타임아웃)")
            return {"themes": []}
        except Exception as e:
            print(f"AI 테마 분석 중 오류: {e}")
            return {"themes": []}

    def score_stock_sentiment(self, symbol, name, news_text, theme_info):
        """
        특정 종목에 대한 뉴스 모멘텀 및 테마 적합성 점수를 부여합니다.
        """
        if not self.client:
            return {"score": 5, "reason": "테마 분석 불가 (API 키 없음)"}

        prompt = f"""
        종목명: {name} ({symbol})
        관련 뉴스 및 테마 정보:
        {news_text}
        
        현재 주도 테마: {theme_info}
        
        위 정보를 바탕으로 이 종목의 '테마 적합성'과 '뉴스 모멘텀'을 고려하여 1점부터 10점까지 점수를 매겨주세요.
        점수가 높은 이유를 한 문장으로 설명해주세요.
        
        응답 형식 (JSON):
        {{
            "score": 8,
            "reason": "최근 XX 테마의 대장주로 부각되며 외인 순매수가 집중됨"
        }}
        """
        
        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    self.client.models.generate_content,
                    model=self.model_name,
                    contents=prompt
                )
                response = future.result(timeout=10) # 10초 타임아웃
                
            content = response.text
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            return json.loads(content)
        except concurrent.futures.TimeoutError:
            print(f"AI 종목 분석 응답 지연 (타임아웃): {name}")
            return {"score": 5, "reason": "API 응답 지연으로 인한 기본값 부여"}
        except Exception as e:
            print(f"AI 종목 분석 중 오류: {e}")
            return {"score": 5, "reason": "분석 오류 발생"}

    def score_stocks_batch(self, stocks_info, theme_info):
        """
        여러 종목(최대 10개)에 대해 한 번의 API 호출로 모멘텀 및 테마 적합성 점수를 부여합니다.
        stocks_info: [{'symbol': '005930', 'name': '삼성전자', 'news': '관련 뉴스...'}, ...]
        """
        if not self.client:
            return {s['symbol']: {"score": 5, "reason": "테마 분석 불가 (API 키 없음)"} for s in stocks_info}

        stocks_prompt = ""
        for s in stocks_info:
            stocks_prompt += f"- 종목명: {s['name']} ({s['symbol']})\n  관련 정보: {s.get('news', '기술적 조건 부합 및 RS 강세')}\n\n"

        prompt = f"""
        다음은 여러 주식 종목들에 대한 정보입니다.
        현재 주도 테마: {theme_info}
        
        아래 각 종목들에 대해 '테마 적합성'과 '뉴스 모멘텀'을 고려하여 1점부터 10점까지 점수를 매기고,
        점수가 높은 이유를 한 문장으로 설명해주세요.
        
        종목 리스트:
        {stocks_prompt}
        
        반드시 아래의 JSON Array 형식으로만 응답해주세요. 다른 마크다운 설명은 제외해주세요.
        [
            {{
                "symbol": "005930",
                "score": 8,
                "reason": "최근 XX 테마의 대장주로 부각되며 외인 순매수가 집중됨"
            }}
        ]
        """
        
        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    self.client.models.generate_content,
                    model=self.model_name,
                    contents=prompt
                )
                response = future.result(timeout=30) # 30초 타임아웃
                
            content = response.text
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            
            # 파싱된 결과 리스트를 딕셔너리로 매핑 (symbol -> {score, reason})
            results = json.loads(content)
            result_map = {}
            for res in results:
                sym = res.get('symbol')
                if sym:
                    result_map[sym] = {"score": res.get('score', 5), "reason": res.get('reason', '')}
                    
            # API가 누락한 종목들에 대한 기본값 처리
            for s in stocks_info:
                if s['symbol'] not in result_map:
                    result_map[s['symbol']] = {"score": 5, "reason": "AI 분석 누락 (기본값 부여)"}
                    
            return result_map
            
        except concurrent.futures.TimeoutError:
            print("AI 종목 일괄 분석 응답 지연 (타임아웃)")
            return {s['symbol']: {"score": 5, "reason": "API 응답 지연"} for s in stocks_info}
        except Exception as e:
            print(f"AI 종목 일괄 분석 중 오류: {e}")
            return {s['symbol']: {"score": 5, "reason": "분석 오류 발생"} for s in stocks_info}

if __name__ == "__main__":
    ai = AIAnalysis()
    print("Testing AI Theme Analysis...")
    themes = ai.analyze_themes("반도체 수출 호조, AI 서버 수요 폭증, 엔비디아 실적 발표 대기")
    print(f"Themes: {themes}")
    
    print("\nTesting AI Stock Sentiment...")
    sentiment = ai.score_stock_sentiment("005930", "삼성전자", "HBM3E 양산 성공 소식", themes.get('themes', []))
    print(f"Sentiment: {sentiment}")

