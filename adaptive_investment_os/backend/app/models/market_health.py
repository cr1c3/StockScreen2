from sqlalchemy import Column, String, Numeric, Integer, Date, DateTime, JSON, func
from app.database import Base

class MarketHealthHistory(Base):
    __tablename__ = "market_health_history"

    base_date = Column(Date, primary_key=True, index=True)
    setup_density_score = Column(Numeric(5, 2), nullable=False)
    breakout_quality_score = Column(Numeric(5, 2), nullable=False)
    strategy_stress_score = Column(Numeric(5, 2), nullable=False)
    edge_confidence_score = Column(Numeric(5, 2), nullable=False)
    leadership_breadth_score = Column(Numeric(5, 2), nullable=False)
    
    market_regime = Column(String(50), nullable=False) # Bull, Constructive, Neutral, Weakening, Risk Off
    
    max_position_size = Column(Numeric(5, 2), nullable=False)  # e.g. 20.0 (%)
    max_new_entries = Column(Integer, nullable=False)          # e.g. 5
    cash_ratio = Column(Numeric(5, 2), nullable=False)        # e.g. 20.0 (%)
    risk_budget = Column(Numeric(5, 2), nullable=False)       # e.g. 1.0 (%)
    
    sector_weight = Column(Numeric(5, 2), nullable=False)     # e.g. 70.0 (%)
    individual_weight = Column(Numeric(5, 2), nullable=False) # e.g. 30.0 (%)
    
    details_json = Column(JSON, nullable=False)                # Raw calculation stats
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
