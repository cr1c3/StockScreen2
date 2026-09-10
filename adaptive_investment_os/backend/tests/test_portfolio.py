import os
import sys
import unittest
from datetime import datetime

# Add backend directory to Python path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, backend_dir)

# Clean up namespace conflicts
sys.path = [p for p in sys.path if "StockScreen" not in p or "StockScreen2" in p]

from app.database import engine, SessionLocal, Base
from app.portfolio.engine import PortfolioEngine
from app.portfolio.backtester import BacktestEngine

class TestPortfolioAndBacktester(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.session = SessionLocal()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def test_position_sizing(self):
        print("\n🚀 [Test] PortfolioEngine 포지션 사이징 공식 검증...")
        engine = PortfolioEngine(default_risk_pct=1.0, default_atr_multiplier=2.0, max_allocation_pct=20.0)
        
        capital = 10000000.0  # 1000만 원
        entry_price = 10000.0 # 1만 원
        atr = 500.0           # ATR 500원
        
        result = engine.calculate_position(capital, entry_price, atr)
        
        # 허용 위험액 = 1000만 * 1% = 10만 원
        # 손절 범위 = 500 * 2 = 1000원
        # 매수 수량 = 10만 / 1000 = 100주
        # 포지션 가치 = 100주 * 1만 = 100만 원 (10% 비중)
        # 손절가 = 1만 - 1000 = 9000원
        # 익절가 = 1만 + (1000 * 3) = 13000원
        
        self.assertEqual(result["shares"], 100)
        self.assertEqual(result["stop_loss"], 9000.0)
        self.assertEqual(result["target"], 13000.0)
        self.assertEqual(result["allocation_pct"], 10.0)
        self.assertFalse(result["is_capped"])
        
        print("  → 1000만 원 자산, 1만 원 주가, 500원 ATR 기준 포지션 산출 완료:")
        print(f"    - 매수량: {result['shares']}주, 총 가치: {result['position_value']:,.0f}원 ({result['allocation_pct']:.1f}%)")
        print(f"    - 손절가: {result['stop_loss']:,.0f}원, 익절가: {result['target']:,.0f}원")

    def test_backtest_simulation(self):
        print("\n🚀 [Test] BacktestEngine 시뮬레이션 가동...")
        backtester = BacktestEngine()
        
        start_date = datetime.strptime("2026-06-22", "%Y-%m-%d").date()
        end_date = datetime.strptime("2026-07-03", "%Y-%m-%d").date()
        
        result = backtester.run_backtest(
            session=self.session,
            rule_name="stage2_minervini",
            start_date=start_date,
            end_date=end_date,
            holding_days=5
        )
        
        self.assertIsNotNone(result, "백테스트 결과가 None입니다.")
        summary = result["summary"]
        self.assertIn("total_trades", summary)
        self.assertIn("win_rate", summary)
        
        print(f"  → 백테스트 수행 기간: {summary['start_date']} ~ {summary['end_date']}")
        print(f"  - 총 거래 횟수: {summary['total_trades']}회")
        print(f"  - 평균 수익률: {summary['avg_return_pct']:.2f}%")
        print(f"  - 승률: {summary['win_rate']:.1f}%")
        print(f"  - Profit Factor: {summary['profit_factor']:.2f}")

if __name__ == "__main__":
    unittest.main()
