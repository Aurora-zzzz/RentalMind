"""Request complexity gating and bounded request understanding."""

from .complexity import (
    ComplexityClass,
    ComplexityDecision,
    ComplexityClassifier,
    HeuristicComplexityClassifier,
)
from .models import Intent, IntentRelation, IntentRelationType, IntentSet
from .domain_intents import RentalIntentType
from .domain_understanding import RentalDomainRequestUnderstanding

_SERVICE_EXPORTS = {
    "LLMRequestUnderstanding",
    "RequestUnderstanding",
    "RequestUnderstandingError",
    "RuleBasedRequestUnderstanding",
    "ScriptedRequestUnderstanding",
}


def __getattr__(name: str):
    # Keep service imports lazy: runtime.state imports this package during
    # startup, while service.py itself depends on context/runtime protocols.
    if name in _SERVICE_EXPORTS:
        from . import service

        return getattr(service, name)
    raise AttributeError(name)

__all__ = [
    "ComplexityClass",
    "ComplexityDecision",
    "ComplexityClassifier",
    "HeuristicComplexityClassifier",
    "Intent",
    "IntentRelation",
    "IntentRelationType",
    "IntentSet",
    "RentalIntentType",
    "RentalDomainRequestUnderstanding",
    "LLMRequestUnderstanding",
    "RequestUnderstanding",
    "RequestUnderstandingError",
    "RuleBasedRequestUnderstanding",
    "ScriptedRequestUnderstanding",
]
