"""
Bridge between FastAPI/Python application layer and the Rust `aios_core` extension.
Provides deterministic availability flags and runtime status reporting with clean Python fallbacks.
"""
from typing import Any, Dict

try:
    import aios_core  # type: ignore

    HAS_RUST_CORE = True
    RUST_CORE_VERSION = str(aios_core.version())
except Exception as exc:  # pragma: no cover - exercised only when native wheel is absent
    aios_core = None
    HAS_RUST_CORE = False
    RUST_CORE_VERSION = None
    _IMPORT_ERROR = str(exc)
else:
    _IMPORT_ERROR = None


def get_core_status() -> Dict[str, Any]:
    return {
        "rust_core_enabled": HAS_RUST_CORE,
        "engine": "rust" if HAS_RUST_CORE else "python",
        "version": RUST_CORE_VERSION,
        "import_error": _IMPORT_ERROR,
        "accelerated_modules": [
            "indicators (SMA/EMA/WMA/VWAP/RSI/MACD/Bollinger/OBV/FlowSummary)",
            "risk_kernel (PositionSizing/Kelly/VolatilityHarvest/ThesisStateMachine/DrawdownBrake/SectorRiskCap)",
            "backtester (EventSimulation/RayonParallelSweep/BacktestV2Realistic)",
        ]
        if HAS_RUST_CORE
        else [],
    }
