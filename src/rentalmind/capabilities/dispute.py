"""Runtime Tool adapter for fact-only rental dispute summaries."""

from __future__ import annotations

from typing import Any

from ..domain.rental.dispute import RentalDisputeSummaryService
from ..tools.spec import ToolExecutionContext, ToolSpec


def build_rental_dispute_summary_tool() -> ToolSpec:
    service = RentalDisputeSummaryService()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        return service.build(
            reason=arguments.get("reason", ""),
            timeline=arguments.get("timeline", []),
            evidence=arguments.get("evidence", []),
        ).to_dict()

    return ToolSpec(
        name="create_rental_dispute_summary",
        version="1",
        description=(
            "Create a fact-only rental dispute timeline and evidence-gap summary. "
            "It does not create a ticket or make a legal conclusion."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "reason": {"type": "string"},
                "timeline": {"type": "array"},
                "evidence": {"type": "array"},
            },
            "required": ["reason"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "evidence_gaps", "next_steps"]},
        tags=("rental", "dispute", "read_only", "deterministic"),
        side_effect="none",
        timeout_seconds=2.0,
        handler=handler,
    )


__all__ = ["build_rental_dispute_summary_tool"]
