from sqlalchemy import Column, String, Integer, Numeric, BigInteger, Boolean, Date, ForeignKey, PrimaryKeyConstraint
from app.database import Base

class StockMetadata(Base):
    __tablename__ = "stock_metadata"

    ticker = Column(String(10), primary_key=True, index=True)
    market = Column(String(20), nullable=False)
    company_name = Column(String(100), nullable=False)
    sector = Column(String(100), nullable=True)
    industry = Column(String(255), nullable=True)
    listing_date = Column(Date, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)


class DailyOHLCV(Base):
    __tablename__ = "daily_ohlcv"

    ticker = Column(String(10), nullable=False)
    trade_date = Column(Date, nullable=False)
    open = Column(Numeric(12, 2), nullable=False)
    high = Column(Numeric(12, 2), nullable=False)
    low = Column(Numeric(12, 2), nullable=False)
    close = Column(Numeric(12, 2), nullable=False)
    volume = Column(BigInteger, nullable=False)
    value = Column(BigInteger, nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("ticker", "trade_date"),
    )


class InvestorFlow(Base):
    __tablename__ = "investor_flow"

    ticker = Column(String(10), nullable=False)
    trade_date = Column(Date, nullable=False)
    institution_buy = Column(BigInteger, nullable=False, default=0)
    foreign_buy = Column(BigInteger, nullable=False, default=0)
    individual_buy = Column(BigInteger, nullable=False, default=0)
    foreign_hold_ratio = Column(Numeric(6, 2), nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("ticker", "trade_date"),
    )



class CorporateActions(Base):
    __tablename__ = "corporate_actions"

    ticker = Column(String(10), nullable=False)
    trade_date = Column(Date, nullable=False)
    split = Column(Numeric(6, 2), default=1.0, nullable=False)
    dividend = Column(Numeric(12, 2), default=0.0, nullable=False)
    rights_issue = Column(Numeric(6, 2), default=0.0, nullable=False)
    capital_reduction = Column(Numeric(6, 2), default=0.0, nullable=False)

    __table_args__ = (
        PrimaryKeyConstraint("ticker", "trade_date"),
    )
