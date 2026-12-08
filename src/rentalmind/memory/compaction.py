"""Bounded summary compaction for the current session.

The default implementation is deliberately deterministic.  It provides a
working end-to-end write path without creating a second model loop.  A later
implementation may replace it with one constrained LLM call while preserving
the ``SummaryCompactor`` contract.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from .models import SessionSummary, WorkingTurn


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, sort_keys=True)


class DeterministicSummaryCompactor:
    """Create a bounded, versioned summary without an additional agent loop."""

    def __init__(self, *, max_chars: int = 800) -> None:
        if max_chars <= 0:
            raise ValueError("max_chars must be positive")
        self.max_chars = max_chars

    async def compact(
        self,
        *,
        session_id: str,
        previous: SessionSummary | None,
        turns: Sequence[WorkingTurn],
        covered_event_seq: int,
    ) -> SessionSummary:
        lines: list[str] = []
        if previous is not None and previous.summary.strip():
            lines.append("Previous summary: " + previous.summary.strip())
        for turn in turns:
            content = _content_text(turn.content).strip()
            if content:
                lines.append(f"{turn.role}: {content}")

        summary = "\n".join(lines).strip() or "No substantive conversation recorded."
        if len(summary) > self.max_chars:
            summary = "…" if self.max_chars == 1 else "…" + summary[-(self.max_chars - 1) :]

        source_event_ids: list[str] = []
        if previous is not None:
            source_event_ids.extend(previous.source_event_ids)
        source_event_ids.extend(
            turn.source_event_id
            for turn in turns
            if turn.source_event_id is not None
        )
        deduplicated_ids = tuple(dict.fromkeys(source_event_ids))
        return SessionSummary(
            session_id=session_id,
            summary=summary,
            version=(previous.version + 1 if previous is not None else 1),
            covered_event_seq=covered_event_seq,
            source_event_ids=deduplicated_ids,
        )

