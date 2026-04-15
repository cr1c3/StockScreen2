import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.data_manager import DataManager
from lib.technical_analysis import TechnicalAnalysis, MinerviniStrategy
from lib.technical_analysis_fast import TechnicalAnalysisFast
from lib.ai_analysis import AIAnalysis
from lib.us_market_analyzer import USMarketAnalyzer
from src.sync_manager import SyncManager
import pandas as pd
import polars as pl
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

class StockScreener:
    def __init__(self, strategy=None):
        self.dm = DataManager()
        self.ta = TechnicalAnalysis(strategy or MinerviniStrategy())
        self.ta_fast = TechnicalAnalysisFast("data/stock_data.db")
        self.ai = AIAnalysis()
        self.us = USMarketAnalyzer()
        self.sync = SyncManager("data/stock_data.db", "data/all_tickers_naver.csv")

    def run_screening(self, limit_stocks=None, progress_cb=None):
        def report_progress(current, total, message):
            if progress_cb: progress_cb(current, total, message)

        report_progress(0, 100, "미국 시장 분석 중...")
        us_score, us_msg = self.us.analyze_global_sentiment()
        print(f"Global Market: {us_msg}")
        
        # 1. 증분 업데이트
        report_progress(5, 100, "주식 데이터 최신화(증분 동기화) 중...")
        try:
            self.sync.sync_all()  # 최신 주도주 포착을 위한 필수 업데이트
        except Exception as e:
            print(f"Sync failed: {e}")
        
        report_progress(20, 100, "종목 리스트 로드 중...")
        stocks = self.dm.get_stock_list()
        stocks_dict = stocks.set_index('Symbol').to_dict('index')
        
        # 2. Polars Engine
        report_progress(25, 100, "DB 로딩 및 고속 필터링 (Polars Engine) 진행 중...")
        print("🚀 데이터 로딩 중 (SQLite -> Polars)...")
        df_all = self.ta_fast.load_ohlcv_all()
        
        if df_all.is_empty():
            return {"global_sentiment": {"score": us_score, "message": us_msg}, "top10": []}
            
        print("\n🔍 전 종목 RS 랭킹 계산 중...")
        rs_ranks = self.ta_fast.calculate_rs_scores(df_all)
        
        print("\n📉 미너비니 트렌드 템플릿 필터링 중...")
        candidates_pl = self.ta_fast.apply_minervini_all(df_all)
        
        # 조인 및 필터링
        joined = candidates_pl.join(rs_ranks, on="symbol").sort("rs_rank", descending=True)
        # 필터: 거래대금 10억 초과, 주가 1000원 초과
        joined = joined.filter(
            (pl.col("close") > 1000) & 
            ((pl.col("close") * pl.col("volume")) > 1000000000)
        )
        
        # Limit rows if limit_stocks is provided (otherwise 30 to limit slow operations)
        slice_limit = min(limit_stocks, 30) if limit_stocks else 30
        top_candidates = joined.head(slice_limit)
        
        candidates = []
        print(f"🔍 필터링 종목 세부 분석 중 (대상: {len(top_candidates)}개)...")
        
        for row in top_candidates.iter_rows(named=True):
            symbol = row['symbol']
            rs_score = row['rs_rank']
            current_price = row['close']
            
            s_info = stocks_dict.get(symbol, {"Name": "Unknown", "Market": "Unknown"})
            name = s_info.get("Name", "Unknown")
            market = s_info.get("Market", "Unknown")
            sector = s_info.get("Sector", "기타")
            industry = s_info.get("Industry", "기타")
            
            # 시가총액 (억)
            marcap = s_info.get("Marcap", 0)
            market_cap = int(marcap / 100000000) if pd.notna(marcap) else 0
            
            print(f"  [분석중] {name} ({symbol})...", end='\r')
            
            # 수급 체크
            is_foreign, is_inst = self.dm.get_trading_volume(symbol)
            
            # VCP 탐지
            symbol_df = df_all.filter(pl.col("symbol") == symbol).tail(20).to_pandas()
            symbol_df = symbol_df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume', 'date': 'Date'})
            
            is_vcp, _ = self.ta.detect_vcp(symbol_df)
            pattern = "VCP" if is_vcp else "Trending"

            # 돌파 이평선 및 수익률 로직
            sma50 = row.get('sma50', 0)
            sma150 = row.get('sma150', 0)
            sma200 = row.get('sma200', 0)
            
            if sma50 > 0 and current_price < sma50 * 1.05:
                breakout_ma = "50일선"
                breakout_price = sma50
            elif sma150 > 0 and current_price < sma150 * 1.05:
                breakout_ma = "150일선"
                breakout_price = sma150
            elif sma200 > 0 and current_price < sma200 * 1.05:
                breakout_ma = "200일선"
                breakout_price = sma200
            else:
                breakout_ma = "돌파진행중"
                breakout_price = sma50 if sma50 > 0 else current_price
                
            breakout_yield = ((current_price / breakout_price) - 1) * 100 if breakout_price > 0 else 0.0
            
            candidates.append({
                'symbol': symbol, 'name': name, 'market': market,
                'sector': sector, 'industry': industry,
                'rs_score': rs_score, 'current_price': current_price,
                'is_foreign_buying': is_foreign, 'is_inst_buying': is_inst,
                'is_vcp': is_vcp,
                'market_cap': market_cap,
                'breakout_ma': breakout_ma,
                'breakout_price': int(breakout_price),
                'breakout_yield': breakout_yield,
                'pattern': pattern
            })
            print(f"  [발굴] {name} ({symbol}) - RS: {rs_score}점")

        if not candidates:
            return {"global_sentiment": {"score": us_score, "message": us_msg}, "top10": []}

        # 3. AI Analysis (병렬 처리로 속도 대폭 향상)
        print(f"\nAI 정성 분석 시작 (대상: {len(candidates)}개)...")
        report_progress(80, 100, "AI 테마 및 모멘텀 분석 중...")
        news = self.dm.get_latest_news_headlines()
        theme_results = self.ai.analyze_themes(news)
        themes = theme_results.get('themes', [])
        
        today_date = datetime.now().strftime('%Y-%m-%d')
        final_list = []

        # 1. 캐시된 결과 먼저 확인
        uncached_candidates = []
        for c in candidates:
            ai_res = self.ai.get_cached_sentiment(c['symbol'], today_date)
            if ai_res:
                c['ai_res'] = ai_res
                final_list.append(c)
            else:
                uncached_candidates.append(c)

        # 2. 미캐시 종목들 배치 분석 (10개씩 묶어서)
        if uncached_candidates:
            batch_size = 10
            chunks = [uncached_candidates[i:i + batch_size] for i in range(0, len(uncached_candidates), batch_size)]
            
            def process_batch(chunk):
                stocks_info = [{'symbol': c['symbol'], 'name': c['name'], 'news': "기술적 조건 부합 및 RS 강세"} for c in chunk]
                batch_results = self.ai.score_stocks_batch(stocks_info, themes)
                
                processed = []
                for c in chunk:
                    res = batch_results.get(c['symbol'], {"score": 5, "reason": "분석 누락"})
                    self.ai.set_cached_sentiment(c['symbol'], today_date, res['score'], res['reason'])
                    c['ai_res'] = res
                    processed.append(c)
                return processed

            # ThreadPoolExecutor로 배치 병렬 처리 (최대 3개 스레드 - 분당 API 제한 고려)
            with ThreadPoolExecutor(max_workers=3) as executor:
                future_to_chunk = {executor.submit(process_batch, chunk): chunk for chunk in chunks}
                for i, future in enumerate(as_completed(future_to_chunk)):
                    chunk_processed = future.result()
                    final_list.extend(chunk_processed)
                    print(f"  [배치 {i+1}/{len(chunks)}] AI 분석 완료 ({len(chunk_processed)}개 종목)")
                    report_progress(80 + int((i+1)/len(chunks)*15), 100, f"AI 분석 중... 배치({i+1}/{len(chunks)})")

        # 3. 최종 점수 및 목표가 계산
        for c in final_list:
            ai_res = c.pop('ai_res')
            c['final_score'] = (c['rs_score'] * 0.7) + (ai_res.get('score', 5) * 3)
            if c['is_vcp']: c['final_score'] += 1.0
            
            c['ai_reason'] = ai_res.get('reason', '')
            c['stop_loss'] = int(c['current_price'] * 0.93)
            c['target_price'] = int(c['current_price'] * 1.20)

        # 4. Sector Rotation (주도 섹터 연산)
        sector_scores = {}
        for c in final_list:
            sec = c.get('sector', '기타')
            if sec == '기타' or sec == '알수없음':
                continue
            if sec not in sector_scores:
                sector_scores[sec] = {'count': 0, 'total': 0, 'stocks': []}
            sector_scores[sec]['count'] += 1
            sector_scores[sec]['total'] += c['final_score']
            sector_scores[sec]['stocks'].append(c['name'])
            
        sector_ranking = []
        for sec, data in sector_scores.items():
            # 평균 점수 + 종목 개수 가중치 (섹터 내 편입 종목이 많을수록 주도 테마일 확률 높음)
            sec_score = (data['total'] / data['count']) + (data['count'] * 2)
            sector_ranking.append({
                'sector': sec,
                'score': sec_score,
                'count': data['count'],
                'stocks': data['stocks']
            })
            
        top_sectors = sorted(sector_ranking, key=lambda x: x['score'], reverse=True)[:3]

        final_top10 = sorted(final_list, key=lambda x: x['final_score'], reverse=True)[:10]
        report_progress(100, 100, "스크리닝 완료!")
        
        return {
            "global_sentiment": {"score": us_score, "message": us_msg},
            "themes": themes,
            "top_sectors": top_sectors,
            "top10": final_top10
        }

if __name__ == "__main__":
    screener = StockScreener(MinerviniStrategy())
    result = screener.run_screening(limit_stocks=30)
    top10 = result.get("top10", [])
    top_sectors = result.get("top_sectors", [])
    
    print("\n" + "="*50)
    print("       🔥 오늘의 주도 섹터 TOP 3 🔥       ")
    print("="*50)
    if top_sectors:
        for i, sec in enumerate(top_sectors):
            print(f"[{i+1}] {sec['sector']} (강도: {sec['score']:.1f} | 편입종목: {sec['count']}개)")
            print(f"    - 관련종목: {', '.join(sec['stocks'])}")
    else:
        print("섹터 쏠림 현상이 뚜렷하지 않습니다.")

    print("\n" + "="*50)
    print("       🚀 현재 시장 모멘텀 TOP 10 종목 🚀       ")
    print("="*50)
    
    if not top10:
        print(f"조건에 맞는 종목을 찾지 못했습니다. (시장 상황: {result.get('global_sentiment', {}).get('message')})")
    else:
        for i, s in enumerate(top10):
            print(f"[{i+1}] {s['name']} ({s['symbol']})")
            print(f"    - 기술+AI 점수: {s['final_score']:.2f} | RS 상대강도(Rank): {s['rs_score']}")
            print(f"    - 패턴: {'변동성수축(VCP)' if s.get('is_vcp') else '정배열 추세'}")
            print(f"    - 외국인/기관: {'양매수' if s['is_foreign_buying'] and s['is_inst_buying'] else '외인매수' if s['is_foreign_buying'] else '기관매수' if s['is_inst_buying'] else '없음'}")
            print(f"    - AI 사유: {s['ai_reason']}")
            print(f"    - 가이드: 현재가 {s['current_price']:,}원 | 손절가 {s['stop_loss']:,}원 | 목표가 {s['target_price']:,}원")
            print("-" * 50)
