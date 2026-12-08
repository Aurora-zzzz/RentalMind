"""Provider-neutral token cost calculation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Pricing:
    input_per_1k: float = 0.0
    output_per_1k: float = 0.0


class CostCalculator:
    def __init__(self, pricing_by_provider: dict[str, Pricing] | None = None, *, default: Pricing | None = None) -> None:
        self.pricing_by_provider = dict(pricing_by_provider or {})
        self.default = default or Pricing()

    @property
    def configured(self) -> bool:
        """Whether at least one non-zero price was explicitly supplied.

        A missing price must not be presented as a measured zero-cost run.
        The API exposes this flag alongside ``estimated_cost`` so dashboards
        can distinguish an unavailable estimate from a genuine zero.
        """

        if self.pricing_by_provider:
            return any(
                pricing.input_per_1k > 0 or pricing.output_per_1k > 0
                for pricing in self.pricing_by_provider.values()
            )
        return self.default.input_per_1k > 0 or self.default.output_per_1k > 0

    def trace_cost(self, trace: Any) -> float:
        total = 0.0
        for span in trace.model_spans:
            pricing = self.pricing_by_provider.get(span.provider or "", self.default)
            total += span.input_tokens / 1000 * pricing.input_per_1k
            total += span.output_tokens / 1000 * pricing.output_per_1k
        return total


__all__ = ["CostCalculator", "Pricing"]
