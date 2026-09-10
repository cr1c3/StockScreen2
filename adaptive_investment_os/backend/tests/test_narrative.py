import pytest
from app.narrative.narrative_analyzer import NarrativeSignalAnalyzer
from app.narrative.weak_signal_detector import WeakSignalDetector
from app.narrative.narrative_graph import NarrativeGraphBuilder
from app.narrative.fusion_engine import NarrativeDataFusionEngine

class TestNarrativeEngine:
    def test_narrative_analyzer_signal(self):
        analyzer = NarrativeSignalAnalyzer()
        res = analyzer.analyze_article(
            title="Major Publishers Withdraw Content Agreements with Google Search",
            content="Leading digital publishers consortium terminating content distribution...",
            source="Semafor",
            ticker="GOOGL"
        )
        assert "article_summary" in res
        assert "missed_meaning" in res
        assert "signal_score_detail" in res
        assert res["signal_score_detail"]["total_signal_score"] >= 80.0

    def test_narrative_analyzer_noise(self):
        analyzer = NarrativeSignalAnalyzer()
        res = analyzer.analyze_article(
            title="Alphabet Q2 EPS Beats Estimates by 2%",
            content="Revenue reached $84.7B up 14%",
            source="CNBC",
            ticker="GOOGL"
        )
        assert res["noise_score"] >= 70.0

    def test_weak_signal_detector(self):
        detector = WeakSignalDetector()
        signals = detector.get_sample_weak_signals()
        assert len(signals) >= 2
        cluster = signals[0]
        assert cluster["evaluation"]["strength_score"] > 0

    def test_narrative_graph_builder(self):
        builder = NarrativeGraphBuilder()
        graph = builder.build_narrative_graph("AI_SEARCH_REVOLT")
        assert "nodes" in graph
        assert len(graph["nodes"]) >= 5
        assert len(graph["edges"]) >= 4

    def test_fusion_engine(self):
        fusion = NarrativeDataFusionEngine()
        res = fusion.evaluate_fusion(
            signal_score=92.0,
            weak_signal_strength=75.0,
            market_health_score=60.0,
            market_regime="Constructive",
            target_ticker="GOOGL"
        )
        assert res["fusion_score"] >= 70.0
        assert res["recommended_position_size_pct"] > 0
