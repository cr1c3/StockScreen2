"""
Investment Thesis Lifecycle Engine for AIOS vNext
Manages investment ideas through 5 stages:
1. Hypothesis
2. Leading Indicators
3. Confirmation
4. Position Scaling
5. Invalidation (Automatic risk-off / exit trigger)
"""
from enum import Enum
from typing import Dict, Any, List, Optional
from datetime import datetime

from app.core_bridge import HAS_RUST_CORE, aios_core

class ThesisStage(str, Enum):
    HYPOTHESIS = "Hypothesis"
    LEADING_INDICATORS = "Leading Indicators"
    CONFIRMATION = "Confirmation"
    POSITION_SCALING = "Position Scaling"
    INVALIDATION = "Invalidation"

_ALLOWED_TRANSITIONS = {
    ThesisStage.HYPOTHESIS: {ThesisStage.HYPOTHESIS, ThesisStage.LEADING_INDICATORS, ThesisStage.INVALIDATION},
    ThesisStage.LEADING_INDICATORS: {
        ThesisStage.HYPOTHESIS,
        ThesisStage.LEADING_INDICATORS,
        ThesisStage.CONFIRMATION,
        ThesisStage.INVALIDATION,
    },
    ThesisStage.CONFIRMATION: {
        ThesisStage.LEADING_INDICATORS,
        ThesisStage.CONFIRMATION,
        ThesisStage.POSITION_SCALING,
        ThesisStage.INVALIDATION,
    },
    ThesisStage.POSITION_SCALING: {
        ThesisStage.CONFIRMATION,
        ThesisStage.POSITION_SCALING,
        ThesisStage.INVALIDATION,
    },
    ThesisStage.INVALIDATION: {ThesisStage.INVALIDATION},
}

_STAGE_KELLY_SCALE = {
    ThesisStage.HYPOTHESIS: 0.0,
    ThesisStage.LEADING_INDICATORS: 0.25,
    ThesisStage.CONFIRMATION: 0.50,
    ThesisStage.POSITION_SCALING: 1.00,
    ThesisStage.INVALIDATION: 0.00,
}

class InvestmentThesis:
    def __init__(self, thesis_id: str, ticker: str, title: str, core_hypothesis: str):
        self.thesis_id = thesis_id
        self.ticker = ticker
        self.title = title
        self.core_hypothesis = core_hypothesis
        self.stage = ThesisStage.HYPOTHESIS
        self.leading_indicators: List[str] = []
        self.confirmation_criteria: List[str] = []
        self.invalidation_rules: List[str] = []
        self.current_kelly_scale: float = 0.0 # 0.0 to 1.0 (Quarter, Half, Full Kelly)
        self.created_at = datetime.now().isoformat()
        self.updated_at = datetime.now().isoformat()

    def update_stage(self, new_stage: ThesisStage, reason: str) -> Dict[str, Any]:
        old_stage = self.stage
        if HAS_RUST_CORE:
            kelly_scale = float(aios_core.validate_thesis_transition(old_stage.value, new_stage.value))
        else:
            if new_stage not in _ALLOWED_TRANSITIONS.get(old_stage, set()):
                raise ValueError(f"Illegal thesis stage transition: '{old_stage.value}' -> '{new_stage.value}'")
            kelly_scale = _STAGE_KELLY_SCALE[new_stage]

        self.stage = new_stage
        self.current_kelly_scale = kelly_scale
        self.updated_at = datetime.now().isoformat()

        return {
            "thesis_id": self.thesis_id,
            "ticker": self.ticker,
            "previous_stage": old_stage.value,
            "current_stage": self.stage.value,
            "kelly_scale": self.current_kelly_scale,
            "reason": reason,
            "updated_at": self.updated_at
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "thesis_id": self.thesis_id,
            "ticker": self.ticker,
            "title": self.title,
            "core_hypothesis": self.core_hypothesis,
            "stage": self.stage.value,
            "leading_indicators": self.leading_indicators,
            "confirmation_criteria": self.confirmation_criteria,
            "invalidation_rules": self.invalidation_rules,
            "kelly_scale": self.current_kelly_scale,
            "created_at": self.created_at,
            "updated_at": self.updated_at
        }

class ThesisLifecycleManager:
    def __init__(self):
        self._theses: Dict[str, InvestmentThesis] = {}

    def create_thesis(self, thesis_id: str, ticker: str, title: str, hypothesis: str,
                      indicators: List[str], confirmation: List[str], invalidation: List[str]) -> Dict[str, Any]:
        thesis = InvestmentThesis(thesis_id, ticker, title, hypothesis)
        thesis.leading_indicators = indicators
        thesis.confirmation_criteria = confirmation
        thesis.invalidation_rules = invalidation
        self._theses[thesis_id] = thesis
        return thesis.to_dict()

    def get_thesis(self, thesis_id: str) -> Optional[Dict[str, Any]]:
        thesis = self._theses.get(thesis_id)
        return thesis.to_dict() if thesis else None

    def list_all(self) -> List[Dict[str, Any]]:
        return [t.to_dict() for t in self._theses.values()]
