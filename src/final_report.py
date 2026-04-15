from src.screener import StockScreener
from lib.technical_analysis import MinerviniStrategy
import time

def generate_final_report():
    screener = StockScreener(MinerviniStrategy())
    
    # 이전 로그에서 발굴된 상위 RS 종목들 (수동으로 리스트업하여 AI 분석만 실행)
    candidates = [
        {'symbol': '272210', 'name': '한화시스템', 'rs_score': 1.91, 'current_price': 0},
        {'symbol': '005930', 'name': '삼성전자', 'rs_score': 0.88, 'current_price': 0},
        {'symbol': '000660', 'name': 'SK하이닉스', 'rs_score': 0.88, 'current_price': 0},
        {'symbol': '005380', 'name': '현대차', 'rs_score': 0.88, 'current_price': 0},
        {'symbol': '373220', 'name': 'LG에너지솔루션', 'rs_score': 0.88, 'current_price': 0},
        {'symbol': '278470', 'name': '에이피알', 'rs_score': 0.72, 'current_price': 0},
        {'symbol': '307950', 'name': '현대오토에버', 'rs_score': 0.72, 'current_price': 0},
        {'symbol': '323410', 'name': '카카오뱅크', 'rs_score': 0.70, 'current_price': 0},
        {'symbol': '039490', 'name': '키움증권', 'rs_score': 0.70, 'current_price': 0},
        {'symbol': '267250', 'name': 'HD현대', 'rs_score': 0.68, 'current_price': 0},
        {'symbol': '010120', 'name': 'LS ELECTRIC', 'rs_score': 0.40, 'current_price': 0},
        {'symbol': '005387', 'name': '현대차2우B', 'rs_score': 0.34, 'current_price': 0},
        {'symbol': '064350', 'name': '현대로템', 'rs_score': 0.20, 'current_price': 0}
    ]
    
    print("🚀 발굴된 후보군에 대한 Gemini AI 모멘텀 분석을 시작합니다...")
    
    news = screener.dm.get_latest_news_headlines()
    theme_results = screener.ai.analyze_themes(news)
    themes = theme_results.get('themes', [])
    
    final_list = []
    for c in candidates:
        # 현재가 정보 업데이트
        df = screener.dm.get_ohlcv(c['symbol'])
        if df is not None:
            c['current_price'] = int(df['Close'].iloc[-1])
            is_vcp, _ = screener.ta.detect_vcp(df)
            c['is_vcp'] = is_vcp
        
        print(f"  분석 중: {c['name']}...")
        ai_res = screener.ai.score_stock_sentiment(c['symbol'], c['name'], "상대강도(RS) 상위 종목", themes)
        
        # 최종 점수 계산
        c['final_score'] = (c['rs_score'] * 10 * 0.7) + (ai_res.get('score', 5) * 0.3)
        if c.get('is_vcp'): c['final_score'] += 1.0
        
        c['ai_reason'] = ai_res.get('reason', '데이터 분석 중')
        c['stop_loss'] = int(c['current_price'] * 0.93)
        c['target_price'] = int(c['current_price'] * 1.20)
        final_list.append(c)
        time.sleep(1) # API 보호

    # 최종 TOP 10 정렬
    top10 = sorted(final_list, key=lambda x: x['final_score'], reverse=True)[:10]
    
    print("\n" + "="*60)
    print("       🔥 현재 시장 최강 상승 모멘텀 TOP 10 리포트 🔥       ")
    print("="*60)
    
    for i, s in enumerate(top10):
        print(f"[{i+1}] {s['name']} ({s['symbol']})")
        print(f"    - 최종 점수: {s['final_score']:.2f} (RS: {s['rs_score']:.2f})")
        print(f"    - 패턴: {'변동성수축(VCP) 진행 중' if s.get('is_vcp') else '강력한 정배열 추세'}")
        print(f"    - AI 분석: {s['ai_reason']}")
        print(f"    - 전략: 매수가 {s['current_price']:,}원 | 손절가 {s['stop_loss']:,}원 | 목표가 {s['target_price']:,}원")
        print("-" * 60)

if __name__ == "__main__":
    generate_final_report()
