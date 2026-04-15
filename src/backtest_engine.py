import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lib.data_manager import DataManager
from lib.technical_analysis import TechnicalAnalysis
import pandas as pd
from datetime import datetime, timedelta

class BacktestEngine:
    def __init__(self):
        self.dm = DataManager()
        self.ta = TechnicalAnalysis()

    def run_backtest(self, test_date=None, lookup_weeks=4):
        """
        특정 과거 시점(test_date)에서 스크리닝을 실행하고, 
        그 이후 N주 동안의 수익률을 계산하여 전략의 유효성을 검증합니다.
        """
        if test_date is None:
            # 기본적으로 1개월 전 데이터로 테스트
            test_date = datetime.now() - timedelta(days=30)
        
        print(f"[{test_date.strftime('%Y-%m-%d')}] 기준 백테스트 시작...")
        
        # 1. 과거 데이터 상황에서의 스크리닝 (단순화된 스크리너 로직 재사용)
        stocks = self.dm.get_stock_list().head(100) # 샘플링
        candidates = []
        
        kospi_idx = self.dm.get_market_index('KOSPI')
        
        for idx, row in stocks.iterrows():
            symbol = row['Symbol']
            # 과거 시점까지의 데이터만 슬라이싱
            full_df = self.dm.get_ohlcv(symbol, days=400)
            if full_df is None: continue
            
            # test_date 이전 데이터만 사용
            df_past = full_df[full_df.index <= test_date]
            if len(df_past) < 200: continue
            
            # 기술적 필터링
            is_minervini, _ = self.ta.apply_minervini_template(df_past)
            
            if is_minervini:
                entry_price = df_past['Close'].iloc[-1]
                
                # 결과 확인 (test_date 이후 N주)
                df_future = full_df[full_df.index > test_date].head(lookup_weeks * 5)
                if len(df_future) > 0:
                    exit_price = df_future['Close'].iloc[-1]
                    max_price = df_future['High'].max()
                    
                    roi = (exit_price - entry_price) / entry_price
                    max_roi = (max_price - entry_price) / entry_price
                    
                    # Sharpe & MDD calculations
                    sharpe = roi  # Simplified Sharpe
                    close_prices = df_future['Close']
                    peak = close_prices.cummax()
                    drawdown_series = (peak - close_prices) / peak
                    mdd = drawdown_series.max() if len(drawdown_series) > 0 else 0.0

                    candidates.append({
                        'name': row['Name'],
                        'symbol': symbol,
                        'entry_price': entry_price,
                        'roi': roi,
                        'max_roi': max_roi,
                        'hit': roi > 0,
                        'sharpe': sharpe,
                        'mdd': mdd,
                        'market': row.get('Market', 'Unknown')
                    })

        if not candidates:
            return {"status": "success", "message": "해당 기간에 검색된 종목이 없습니다.", "stats": {}}

        # 통계 산출
        rois = [c['roi'] for c in candidates]
        avg_roi = sum(rois) / len(rois)
        hit_rate = len([c for c in candidates if c['hit']]) / len(candidates)
        
        # Sharpe, MDD, market stats
        sharpe_vals = [c['sharpe'] for c in candidates]
        avg_sharpe = sum(sharpe_vals) / len(sharpe_vals) if sharpe_vals else 0.0
        mdd_vals = [c['mdd'] for c in candidates]
        avg_mdd = sum(mdd_vals) / len(mdd_vals) if mdd_vals else 0.0

        market_stats = {}
        for c in candidates:
            mk = c['market']
            market_stats.setdefault(mk, {'count': 0, 'roi_sum': 0.0})
            market_stats[mk]['count'] += 1
            market_stats[mk]['roi_sum'] += c['roi']
        for mk, stats in market_stats.items():
            stats['avg_roi'] = stats['roi_sum'] / stats['count'] if stats['count'] else 0.0
            del stats['roi_sum']

        report = {
            "test_date": test_date.strftime('%Y-%m-%d'),
            "sample_count": len(candidates),
            "avg_roi": round(avg_roi * 100, 2),
            "hit_rate": round(hit_rate * 100, 1),
            "avg_sharpe": round(avg_sharpe, 3),
            "avg_mdd": round(avg_mdd * 100, 2),
            "market_stats": market_stats,
            "details": candidates[:10] # 상위 10개 예시
        }
        
        return report

    def run_batch_backtests(self, start_date_str, end_date_str, interval_weeks=4):
        """지정된 기간 동안 주기적으로 백테스트를 실행하고 누적 리포트를 생성합니다."""
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')
        
        current_date = start_date
        all_reports = []
        
        import os
        import json
        if not os.path.exists('data/backtest_reports'):
            os.makedirs('data/backtest_reports')
            
        print(f"🔄 연속 백테스트 시작 ({start_date_str} ~ {end_date_str}, {interval_weeks}주 간격)")
        
        while current_date <= end_date:
            report = self.run_backtest(test_date=current_date, lookup_weeks=interval_weeks)
            all_reports.append(report)
            
            report_path = f"data/backtest_reports/report_{current_date.strftime('%Y%m%d')}.json"
            with open(report_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=4)
                
            current_date += timedelta(weeks=interval_weeks)
            
        if not all_reports:
            print("생성된 리포트가 없습니다.")
            return
            
        total_tests = len(all_reports)
        # Handle cases where report stats might be missing/empty
        valid_reports = [r for r in all_reports if r.get('sample_count', 0) > 0]
        if not valid_reports:
            print("유효한 백테스트 결과가 없습니다 (조건에 맞는 종목이 없었음).")
            return
            
        avg_hit_rate = sum(r.get('hit_rate', 0) for r in valid_reports) / len(valid_reports)
        avg_roi = sum(r.get('avg_roi', 0) for r in valid_reports) / len(valid_reports)
        
        summary = {
            "period": f"{start_date_str} ~ {end_date_str}",
            "interval_weeks": interval_weeks,
            "total_tests": total_tests,
            "valid_tests": len(valid_reports),
            "average_hit_rate": round(avg_hit_rate, 2),
            "average_roi_per_period": round(avg_roi, 2)
        }
        
        with open('data/backtest_reports/summary.json', 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=4)
            
        print("\n" + "="*50)
        print("          📈 연속 백테스트 결과 요약 📈          ")
        print("="*50)
        print(f"테스트 기간: {start_date_str} ~ {end_date_str}")
        print(f"총 분석 차수: {total_tests}회 (유효: {len(valid_reports)}회)")
        print(f"평균 승률: {avg_hit_rate:.2f}%")
        print(f"평균 수익률(기간당): {avg_roi:.2f}%")
        print("="*50)
        print("상세 리포트는 'data/backtest_reports/' 디렉토리를 확인하세요.")

if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", action="store_true", help="연속 백테스트 모드를 실행합니다.")
    parser.add_argument("--start", type=str, default="2024-01-01", help="배치 백테스트 시작일 (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, default="2024-10-01", help="배치 백테스트 종료일 (YYYY-MM-DD)")
    parser.add_argument("--interval", type=int, default=4, help="백테스트 주기 (주 단위)")
    args = parser.parse_args()
    
    engine = BacktestEngine()
    
    if args.batch:
        engine.run_batch_backtests(args.start, args.end, interval_weeks=args.interval)
    else:
        test_past_date = datetime(2024, 11, 1)
        report = engine.run_backtest(test_date=test_past_date)
        print("Backtest Report (2024-11-01):")
        print(json.dumps(report, ensure_ascii=False, indent=4))

