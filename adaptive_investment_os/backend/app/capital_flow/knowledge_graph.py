"""
Knowledge Graph & Bottleneck Engine for AIOS vNext
Expands value chain connections (CAPEX -> Supply Chain -> Components -> Materials -> Tickers)
and calculates Supply Bottleneck Scores.
"""
from typing import Dict, Any, List

class BottleneckEngine:
    def __init__(self):
        # Sample value chain graph mapping
        self.value_chain_map = {
            "AI_CAPEX": ["Data Center", "Power Grid", "Semiconductors"],
            "Data Center": ["Liquid Cooling", "High-Voltage Transformers", "Optics"],
            "Power Grid": ["Transformer", "Copper Cable", "Substation Equipment"],
            "High-Voltage Transformers": ["HD Hyundai Electric", "LS Electric", "Hyosung Heavy Industries"],
            "Liquid Cooling": ["GST", "3M Suppliers", "Cooling Modules"],
            "Semiconductors": ["HBM Packaging", "EUVS Process", "Test Sockets"]
        }

    def expand_knowledge_graph(self, root_theme: str) -> Dict[str, Any]:
        """
        Traces downstream value chain elements from a root CAPEX / Macro theme.
        """
        connections = self.value_chain_map.get(root_theme, ["Supply Chain Components", "Equipment", "Materials"])
        return {
            "root_theme": root_theme,
            "connected_nodes": connections,
            "depth": len(connections)
        }

    def calculate_bottleneck_score(self, item: str, metrics: Dict[str, float]) -> Dict[str, Any]:
        """
        Scores supply bottleneck based on:
        - Demand Growth (0~100)
        - Supply Growth (0~100)
        - Lead Time (months)
        - Entry Barrier (0~10)
        - Replacement Difficulty (0~10)
        """
        demand_growth = metrics.get("demand_growth", 30.0)
        supply_growth = metrics.get("supply_growth", 5.0)
        lead_time_months = metrics.get("lead_time_months", 18.0)
        entry_barrier = metrics.get("entry_barrier", 8.5)
        replacement_diff = metrics.get("replacement_difficulty", 9.0)

        gap = max(0.0, demand_growth - supply_growth)
        score = (gap * 1.5) + (lead_time_months * 2.0) + (entry_barrier * 3.0) + (replacement_diff * 3.0)
        bottleneck_score = max(0.0, min(100.0, score))

        return {
            "item": item,
            "bottleneck_score": round(bottleneck_score, 2),
            "demand_supply_gap": f"+{gap:.1f}%",
            "lead_time": f"{lead_time_months:.1f} Months",
            "ranking_reason": "수요 대비 공급 증설 지연 및 높은 기술적 진입장벽으로 장기 병목 지속"
        }
