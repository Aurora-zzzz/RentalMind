"""Evaluation-only Planning strategy controls.

These classifiers deliberately sit outside the Runtime implementation.  The
Runtime still owns the execution loop; an experiment only changes the
decision of whether the bounded request-understanding/plan pre-pass is
entered.  The default application graph is not changed by this module.
"""

from __future__ import annotations

from ..understanding.complexity import ComplexityClass, ComplexityDecision


class AlwaysUnderstandClassifier:
    """Force the bounded understanding pass for every request."""

    def classify(self, user_message: str) -> ComplexityDecision:
        del user_message
        return ComplexityDecision(
            primary_class=ComplexityClass.MULTI_STEP,
            needs_understanding=True,
            reasons=("forced_experiment_arm",),
            signals=("always_understand",),
        )


class DirectNoPlanClassifier:
    """Skip the optional understanding/plan pre-pass for every request."""

    def classify(self, user_message: str) -> ComplexityDecision:
        del user_message
        return ComplexityDecision(
            primary_class=ComplexityClass.SIMPLE,
            needs_understanding=False,
            reasons=("forced_experiment_arm",),
            signals=("direct_no_plan",),
        )


def apply_planning_arm(runtime, arm: str) -> None:
    """Apply one bounded evaluation arm to an assembled Runtime.

    ``complexity_gate`` leaves the application defaults untouched.  The two
    controls replace only the injected classifier, so there is no duplicate
    loop, provider, tool registry, or domain policy.
    """

    if arm == "complexity_gate":
        return
    if arm == "always_understand":
        runtime.complexity_classifier = AlwaysUnderstandClassifier()
        return
    if arm == "direct_no_plan":
        runtime.complexity_classifier = DirectNoPlanClassifier()
        return
    raise ValueError(f"unknown planning experiment arm: {arm}")


__all__ = [
    "AlwaysUnderstandClassifier",
    "DirectNoPlanClassifier",
    "apply_planning_arm",
]
