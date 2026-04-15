import FinanceDataReader as fdr
import polars as pl
import os
from config import DATA_DIR, SAVE_FORMAT

def fetch_and_save_sectors():
    print("🚀 [Sector Fetcher] KRX 전 종목 매핑 정보 수집 시작...")
    
    try:
        # 최근 KRX 서버 업데이트로 인해 KOSPI/KOSDAQ 개별 조회시 에러가 발생하므로, 
        # KRX-DESC(상장회사 상세정보)를 사용하여 전체를 한번에 가져옵니다.
        df_krx = fdr.StockListing("KRX-DESC")
        df_all = pl.from_pandas(df_krx)
    except Exception as e:
        print(f"❌ [Sector Fetcher] 데이터 수집 실패: {e}")
        return None
    
    # FinanceDataReader 컬럼 중 필수적인 내용만 선택
    cols_to_keep = ["Code", "Name", "Market", "Sector", "Industry"]
    available_cols = [c for c in cols_to_keep if c in df_all.columns]
    
    df_final = df_all.select(available_cols)
    
    # 저장
    save_path = os.path.join(DATA_DIR, f"krx_sectors.{SAVE_FORMAT}")
    if SAVE_FORMAT == "parquet":
        df_final.write_parquet(save_path)
    else:
        df_final.write_csv(save_path)
        
    print(f"✅ 섹터/테마 정보 수집 완료. 총 {len(df_final)}개 종목 확인.")
    print(f"👉 저장 위치: {save_path}")
    
    return df_final

if __name__ == "__main__":
    fetch_and_save_sectors()
