import os
import polars as pl
from config import DATA_DIR

def print_section(title):
    print("\n" + "="*50)
    print(f" {title}")
    print("="*50)

def verify_sectors():
    path = os.path.join(DATA_DIR, "krx_sectors.parquet")
    if not os.path.exists(path):
        print("❌ krx_sectors.parquet 파일이 존재하지 않습니다.")
        return
    
    df = pl.read_parquet(path)
    print_section(f"krx_sectors.parquet (종목 및 섹터 매핑)")
    print(f"총 종목 수: {df.height:,} 개")
    
    null_counts = df.null_count().to_dicts()[0]
    print("\n[결측치(Null) 현황]")
    for col, count in null_counts.items():
        if count > 0:
            print(f"- {col}: {count:,} 개 ({count/df.height*100:.1f}%) 누락")
    
    if "Industry" in df.columns:
        industries = df["Industry"].n_unique()
        print(f"\n[고유 섹터(Industry) 수]: {industries:,} 개")

def verify_market_data():
    path = os.path.join(DATA_DIR, "krx_market_3years.parquet")
    if not os.path.exists(path):
        print("❌ krx_market_3years.parquet 파일이 존재하지 않습니다.")
        return
    
    df = pl.read_parquet(path)
    print_section(f"krx_market_3years.parquet (3년치 시계열 데이터)")
    print(f"총 행 수: {df.height:,} 개")
    
    print("\n[날짜 범위]")
    print(f"- 최소 날짜: {df['Date'].min()}")
    print(f"- 최대 날짜: {df['Date'].max()}")
    
    null_counts = df.null_count().to_dicts()[0]
    print("\n[결측치(Null) 현황]")
    for col, count in null_counts.items():
        if count > 0:
            print(f"- {col}: {count:,} 개 ({count/df.height*100:.1f}%) 누락")
            
    # Check for 0 volume or 0 close which implies trading halt or delisted
    zero_vol = df.filter(pl.col("Volume") == 0).height
    print(f"\n[거래정지/상장폐지 의심 데이터]")
    print(f"- 거래량 0인 날: {zero_vol:,} 개")

def verify_fundamentals():
    path = os.path.join(DATA_DIR, "naver_fundamentals.parquet")
    if not os.path.exists(path):
        print("❌ naver_fundamentals.parquet 파일이 존재하지 않습니다. (아직 전체 크롤링을 수행하지 않았습니다)")
        return
    
    df = pl.read_parquet(path)
    print_section(f"naver_fundamentals.parquet (네이버 재무제표 봇)")
    print(f"현재 수집된 종목 수: {df.height:,} 개")
    print(df.head())
    
    null_counts = df.null_count().to_dicts()[0]
    print("\n[결측치(Null) 현황]")
    for col, count in null_counts.items():
        if count > 0:
            print(f"- {col}: {count:,} 개 ({count/df.height*100:.1f}%) 누락")

if __name__ == "__main__":
    verify_sectors()
    verify_market_data()
    verify_fundamentals()
