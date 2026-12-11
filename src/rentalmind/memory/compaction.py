"""Reuse the context summary client for incremental session summaries."""

from ..context.summarizer import LLMContextSummaryClient
from ..runtime.messages import Message
from .models import SessionSummary


class IncrementalSummaryCompactor:
    def __init__(self, client, config):
        self.client, self.config = client, config

    async def compact(self, *, session_id, previous, turns, covered_event_seq):
        result = await self.client.summarize(
            previous_summary=previous.summary if previous else "",
            messages=tuple(Message(turn.role, turn.content) for turn in turns),
            covered_event_seq=covered_event_seq, max_chars=self.config.summary_max_chars,
            timeout_seconds=self.config.write_timeout_seconds, purpose="memory_summary",
        )
        if result.structured is None and isinstance(self.client, LLMContextSummaryClient):
            raise ValueError("Memory summary requires structured output")
        ids = tuple(turn.source_event_id for turn in turns if turn.source_event_id)
        return SessionSummary(session_id, result.summary, (previous.version if previous else 0) + 1,
                              covered_event_seq, source_event_ids=tuple(dict.fromkeys((previous.source_event_ids if previous else ()) + ids)))
