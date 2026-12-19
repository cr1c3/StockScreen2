import uuid
from sqlalchemy import Boolean, Column, String, Numeric, Date, DateTime, ForeignKey, func
from sqlalchemy.types import TypeDecorator, CHAR
from sqlalchemy.dialects.postgresql import UUID
from app.database import Base

class GUID(TypeDecorator):
    """Platform-independent GUID type.
    Uses PostgreSQL's UUID type, otherwise CHAR(36), storing as string.
    """
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == 'postgresql':
            return dialect.type_descriptor(UUID(as_uuid=True))
        else:
            return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        elif dialect.name == 'postgresql':
            return str(value)
        else:
            if not isinstance(value, uuid.UUID):
                return str(uuid.UUID(value))
            else:
                return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        else:
            if not isinstance(value, uuid.UUID):
                return uuid.UUID(value)
            return value


class DecisionWeights(Base):
    __tablename__ = "decision_weights"

    policy_id = Column(GUID, primary_key=True, default=uuid.uuid4)
    policy_name = Column(String(100), nullable=False, unique=True)
    version = Column(String(10), nullable=False, default="6.0")
    min_rs_rating = Column(Numeric(5, 2), nullable=False, default=90.0)
    volume_dryup_required = Column(Numeric(5, 2), nullable=False, default=1.0) # 1.0 (True) / 0.0 (False)
    fundamental_weight = Column(Numeric(3, 2), nullable=False, default=0.30)
    technical_weight = Column(Numeric(3, 2), nullable=False, default=0.35)
    flow_weight = Column(Numeric(3, 2), nullable=False, default=0.35)
    max_position_size = Column(Numeric(3, 2), nullable=False, default=0.20)
    atr_multiplier = Column(Numeric(3, 2), nullable=False, default=1.5)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class TradeJournal(Base):
    __tablename__ = "trade_journal"

    journal_id = Column(GUID, primary_key=True, default=uuid.uuid4)
    ticker = Column(String(10), nullable=False, index=True)
    policy_id = Column(GUID, ForeignKey("decision_weights.policy_id"), nullable=True)
    entry_date = Column(Date, nullable=False)
    exit_date = Column(Date, nullable=True)
    entry_price = Column(Numeric(12, 2), nullable=False)
    exit_price = Column(Numeric(12, 2), nullable=True)
    position_size_pct = Column(Numeric(5, 2), nullable=False)
    realized_return = Column(Numeric(6, 2), nullable=True) # 수익률 (%)
    technical_score_at_buy = Column(Numeric(5, 2), nullable=False)
    fundamental_score_at_buy = Column(Numeric(5, 2), nullable=False)
    flow_score_at_buy = Column(Numeric(5, 2), nullable=False)
    user_notes = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PortfolioState(Base):
    __tablename__ = "portfolio_state"

    ticker = Column(String(10), primary_key=True)
    quantity = Column(Numeric(12, 2), nullable=False, default=0.0)
    average_price = Column(Numeric(12, 2), nullable=False, default=0.0)
    current_price = Column(Numeric(12, 2), nullable=False, default=0.0)
    target_weight = Column(Numeric(5, 2), nullable=False, default=0.0)
    actual_weight = Column(Numeric(5, 2), nullable=False, default=0.0)
    stop_loss = Column(Numeric(12, 2), nullable=True)
    entry_date = Column(Date, nullable=True)
    initial_quantity = Column(Numeric(12, 2), nullable=True)
    partial_taken = Column(Boolean, nullable=False, default=False)
    first_target = Column(Numeric(12, 2), nullable=True)
    sector = Column(String(100), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

