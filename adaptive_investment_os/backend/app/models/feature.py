from sqlalchemy import Column, String, Numeric, Boolean, Date, JSON, DateTime, ForeignKey, PrimaryKeyConstraint, func
from app.database import Base

class FeatureStore(Base):
    __tablename__ = "feature_store"

    ticker = Column(String(10), nullable=False)
    base_date = Column(Date, nullable=False)

    # Price
    close_price = Column(Numeric(12, 2), nullable=False)
    prev_close = Column(Numeric(12, 2), nullable=False)
    change_pct = Column(Numeric(6, 2), nullable=False)
    market_cap = Column(Numeric(20, 2), nullable=True)
    turnover = Column(Numeric(12, 2), nullable=True)

    # Trend
    ma5 = Column(Numeric(12, 2), nullable=True)
    ma10 = Column(Numeric(12, 2), nullable=True)
    ma20 = Column(Numeric(12, 2), nullable=True)
    ma50 = Column(Numeric(12, 2), nullable=True)
    ma60 = Column(Numeric(12, 2), nullable=True)
    ma120 = Column(Numeric(12, 2), nullable=True)
    ma150 = Column(Numeric(12, 2), nullable=True)
    ma200 = Column(Numeric(12, 2), nullable=True)
    ma240 = Column(Numeric(12, 2), nullable=True)
    trend_score = Column(Numeric(5, 2), nullable=True)
    trend_stage = Column(Numeric(2, 0), nullable=True)  # Stage 1, 2, 3, 4
    ma_alignment = Column(Boolean, nullable=True)       # 정배열 여부

    # Momentum
    rs_score = Column(Numeric(5, 2), nullable=True)     # 상대강도 순위 점수 (예: 95.0)
    rsi14 = Column(Numeric(5, 2), nullable=True)
    roc20 = Column(Numeric(6, 2), nullable=True)
    relative_strength = Column(Numeric(10, 4), nullable=True) # 지수 대비 상대강도 수치

    # Volume
    volume = Column(Numeric(15, 0), nullable=False)
    avg_volume20 = Column(Numeric(15, 0), nullable=True)
    volume_ratio = Column(Numeric(6, 2), nullable=True)
    volume_dryup = Column(Boolean, nullable=True)

    # Volatility
    atr14 = Column(Numeric(12, 2), nullable=True)
    atr_pct = Column(Numeric(6, 2), nullable=True)

    # Flow
    institution_buy_ratio = Column(Numeric(6, 4), nullable=True)
    foreign_buy_ratio = Column(Numeric(6, 4), nullable=True)
    program_score = Column(Numeric(5, 2), nullable=True)

    # Pattern
    vcp_score = Column(Numeric(5, 2), nullable=True)
    vcp_count = Column(Numeric(2, 0), nullable=True)     # 수축 횟수
    vcp_depth = Column(Numeric(5, 2), nullable=True)     # 마지막 수축 깊이 (%)
    vcp_duration = Column(Numeric(4, 0), nullable=True)  # 수축 총 기간 (일)
    pivot_price = Column(Numeric(12, 2), nullable=True)
    breakout_level = Column(Numeric(12, 2), nullable=True)

    # Fundamental
    eps_revision = Column(Numeric(6, 2), nullable=True)
    sales_growth = Column(Numeric(6, 2), nullable=True)
    operating_margin = Column(Numeric(6, 2), nullable=True)

    # Quality
    quality_score = Column(Numeric(5, 2), nullable=True)
    confidence = Column(Numeric(5, 2), nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("ticker", "base_date"),
    )


class FeatureSnapshot(Base):
    __tablename__ = "feature_snapshot"

    snapshot_date = Column(Date, nullable=False)
    ticker = Column(String(10), nullable=False)
    feature_version = Column(String(20), nullable=False, default="v1.0")
    feature_json = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("snapshot_date", "ticker", "feature_version"),
    )
