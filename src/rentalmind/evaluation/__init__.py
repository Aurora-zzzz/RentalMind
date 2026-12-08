"""Offline evaluation for the canonical RentalMind Runtime.

The package intentionally evaluates the current ``Runtime`` and its
``EventLog``.  Legacy RentalMindAgent scenarios are imported as data and
normalised at the boundary; the old evaluator and trace protocol are not
executed here.
"""

from .legacy import LEGACY_TOOL_NAME_MAP, load_agent_scenarios, load_legacy_scenarios
from .models import EvaluationReport, Scenario, ScenarioResult
from .runner import RuntimeScenarioRunner
from .memory_lifecycle import InMemoryLifecycleStores, run_memory_lifecycle

__all__ = [
    "EvaluationReport",
    "LEGACY_TOOL_NAME_MAP",
    "load_agent_scenarios",
    "RuntimeScenarioRunner",
    "Scenario",
    "ScenarioResult",
    "load_legacy_scenarios",
    "InMemoryLifecycleStores",
    "run_memory_lifecycle",
]
