"""Conservative request complexity gate.

The gate is intentionally deterministic. It decides whether a bounded
understanding call is justified; it does not attempt to interpret the domain
or select a capability.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class ComplexityClass(StrEnum):
    SIMPLE = "simple"
    MULTI_INTENT = "multi_intent"
    MULTI_STEP = "multi_step"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True, slots=True)
class ComplexityDecision:
    primary_class: ComplexityClass
    needs_understanding: bool
    reasons: tuple[str, ...] = ()
    signals: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "primary_class": self.primary_class.value,
            "needs_understanding": self.needs_understanding,
            "reasons": list(self.reasons),
            "signals": list(self.signals),
        }


class ComplexityClassifier(Protocol):
    def classify(self, user_message: str) -> ComplexityDecision:
        """Classify a request without calling tools or changing runtime state."""


class HeuristicComplexityClassifier:
    """Conservative multilingual baseline for deciding when to understand."""

    _multi_intent = re.compile(
        r"(?:并且|同时|另外|还要|以及|此外|顺便|并帮我|\band also\b|\balso\b)",
        re.IGNORECASE,
    )
    _multi_step = re.compile(
        r"(?:先.{0,40}(?:再|然后|之后)|首先.{0,40}(?:其次|然后|再)|\bthen\b|\bafter that\b)",
        re.IGNORECASE,
    )
    _ambiguous = re.compile(
        r"(?:或者|还是|哪个|哪一个|不确定|不清楚|\beither\b|\bor\b)",
        re.IGNORECASE,
    )
    _numbered = re.compile(r"(?:^|[\n；;])\s*(?:\d+[.)、]|[-*])\s*", re.MULTILINE)

    def classify(self, user_message: str) -> ComplexityDecision:
        text = " ".join(user_message.split())
        signals: list[str] = []
        reasons: list[str] = []
        classes: list[ComplexityClass] = []

        if self._multi_intent.search(text) or len(self._numbered.findall(user_message)) >= 2:
            classes.append(ComplexityClass.MULTI_INTENT)
            reasons.append("multiple_goal_connectors")
            signals.append("multi_intent_connector")
        if self._multi_step.search(text):
            classes.append(ComplexityClass.MULTI_STEP)
            reasons.append("ordered_steps")
            signals.append("step_order_marker")
        if self._ambiguous.search(text) or text.count("?") + text.count("？") > 1:
            classes.append(ComplexityClass.AMBIGUOUS)
            reasons.append("alternative_or_ambiguous_request")
            signals.append("ambiguity_marker")

        if not classes:
            return ComplexityDecision(
                primary_class=ComplexityClass.SIMPLE,
                needs_understanding=False,
            )

        # Multi-step is the strongest signal because it implies ordering even
        # when there is only one visible conjunction.
        primary = (
            ComplexityClass.MULTI_STEP
            if ComplexityClass.MULTI_STEP in classes
            else classes[0]
        )
        return ComplexityDecision(
            primary_class=primary,
            needs_understanding=True,
            reasons=tuple(dict.fromkeys(reasons)),
            signals=tuple(dict.fromkeys(signals)),
        )
