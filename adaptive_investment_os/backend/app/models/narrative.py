from sqlalchemy import Column, String, Numeric, Integer, Date, DateTime, JSON, Boolean, Text, ForeignKey, func
from sqlalchemy.orm import relationship
from app.database import Base

class NarrativeSignal(Base):
    __tablename__ = "narrative_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(255), nullable=False)
    source = Column(String(100), nullable=False) # e.g. Semafor, The Information, WSJ, Bloomberg, Reddit
    source_type = Column(String(50), nullable=False) # Independent, Niche, Major, Social
    pub_date = Column(String(20), nullable=False) # YYYY-MM-DD
    ticker = Column(String(20), nullable=True) # e.g. GOOGL, NVDA, 005930
    
    # Raw Article & Analysis
    content_summary = Column(Text, nullable=True)
    
    # 17-Step AI Analysis JSON
    analysis_17steps = Column(JSON, nullable=False)
    
    # Scores
    signal_score = Column(Numeric(5, 2), nullable=False) # 0 ~ 100
    noise_score = Column(Numeric(5, 2), nullable=False)  # 0 ~ 100
    novelty_score = Column(Numeric(5, 2), nullable=False) # max 30
    structural_impact_score = Column(Numeric(5, 2), nullable=False) # max 30
    second_order_effect_score = Column(Numeric(5, 2), nullable=False) # max 20
    lead_time_score = Column(Numeric(5, 2), nullable=False) # max 10
    consensus_score = Column(Numeric(5, 2), nullable=False) # max 10

    is_weak_signal = Column(Boolean, default=True)
    narrative_cluster_id = Column(String(100), nullable=True) # e.g. "AI_SEARCH_REVOLT"
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WeakSignalTrack(Base):
    __tablename__ = "weak_signal_tracks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    narrative_cluster_id = Column(String(100), nullable=False, unique=True, index=True)
    cluster_name = Column(String(200), nullable=False) # e.g. "Publisher Revolt & AI Search Shift"
    initial_detection_date = Column(String(20), nullable=False)
    latest_update_date = Column(String(20), nullable=False)
    
    independent_source_count = Column(Integer, default=1)
    major_source_count = Column(Integer, default=0)
    total_mention_count = Column(Integer, default=1)
    
    narrative_strength_score = Column(Numeric(5, 2), default=30.0) # 0 ~ 100
    status = Column(String(50), default="Emerging") # Emerging, Amplifying, Mainstream, PricedIn
    
    sources_json = Column(JSON, nullable=False) # List of sources
    timeline_json = Column(JSON, nullable=False) # Historical progression timeline
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class NarrativeNode(Base):
    __tablename__ = "narrative_nodes"

    id = Column(String(100), primary_key=True) # e.g. "node_publisher_exit"
    label = Column(String(150), nullable=False) # e.g. "Publisher Exit"
    node_type = Column(String(50), nullable=False) # Event, Industry, Technology, SupplyChain, Ticker
    description = Column(Text, nullable=True)
    cluster_id = Column(String(100), nullable=True)


class NarrativeEdge(Base):
    __tablename__ = "narrative_edges"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_node_id = Column(String(100), nullable=False)
    target_node_id = Column(String(100), nullable=False)
    relation_type = Column(String(100), nullable=False) # e.g. "leads_to", "drives_demand", "requires"
    impact_level = Column(String(20), default="High") # High, Medium, Low
    cluster_id = Column(String(100), nullable=True)
