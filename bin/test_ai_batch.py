import sys
from lib.ai_analysis import AIAnalysis
import json

def test_batch():
    ai = AIAnalysis()
    stocks = [
        {"symbol": "005930", "name": "삼성전자", "news": "HBM3E 양산 성공 소식"},
        {"symbol": "000660", "name": "SK하이닉스", "news": "AI 반도체 수요 증가 수혜"},
        {"symbol": "035420", "name": "NAVER", "news": "AI 챗봇 서비스 론칭 예상보다 저조"},
        {"symbol": "035720", "name": "카카오", "news": "경영진 리스크 및 실적 악화 우려"},
        {"symbol": "068270", "name": "셀트리온", "news": "바이오시밀러 미국 시장 점유율 증가"}
    ]
    theme_info = "반도체 및 원격의료 테마 주도"
    
    print("Testing score_stocks_batch...")
    results = ai.score_stocks_batch(stocks, theme_info)
    print("Batch Results:")
    print(json.dumps(results, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    test_batch()
