"""Contracts for bounded, per-run context compaction.

The compaction view is deliberately separate from ``RunState.messages``.  A
Run keeps its complete canonical transcript; this module only describes the
smaller projection that is safe to send to the next model turn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..runtime.messages import Message


@dataclass(frozen=True, slots=True)
class ContextBudget:
    """Token and retention limits used by :class:`RunContextCompactor`."""

    context_window_tokens: int = 32_768
    response_reserve_tokens: int = 4_096
    safety_margin_tokens: int = 512
    soft_trigger_ratio: float = 0.75
    hard_trigger_ratio: float = 0.90
    min_recent_messages: int = 6
    max_recent_messages: int = 12
    max_tool_result_chars: int = 6_000
    max_compactions_per_run: int = 4
    summary_max_chars: int = 6_000
    summary_timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.context_window_tokens <= 0:
            raise ValueError("context_window_tokens must be positive")
        if self.response_reserve_tokens < 0:
            raise ValueError("response_reserve_tokens must not be negative")
        if self.safety_margin_tokens < 0:
            raise ValueError("safety_margin_tokens must not be negative")
        if not 0 < self.soft_trigger_ratio <= 1:
            raise ValueError("soft_trigger_ratio must be in (0, 1]")
        if not 0 < self.hard_trigger_ratio <= 1:
            raise ValueError("hard_trigger_ratio must be in (0, 1]")
        if self.soft_trigger_ratio > self.hard_trigger_ratio:
            raise ValueError("soft trigger must not exceed hard trigger")
        if self.min_recent_messages < 1:
            raise ValueError("min_recent_messages must be positive")
        if self.max_recent_messages < self.min_recent_messages:
            raise ValueError("max_recent_messages must cover min_recent_messages")
        if self.max_tool_result_chars < 1:
            raise ValueError("max_tool_result_chars must be positive")
        if self.max_compactions_per_run < 1:
            raise ValueError("max_compactions_per_run must be positive")
        if self.summary_max_chars < 1:
            raise ValueError("summary_max_chars must be positive")
        if self.summary_timeout_seconds <= 0:
            raise ValueError("summary_timeout_seconds must be positive")

    @property
    def usable_tokens(self) -> int:
        return max(
            1,
            self.context_window_tokens
            - self.response_reserve_tokens
            - self.safety_margin_tokens,
        )

    @property
    def soft_limit_tokens(self) -> int:
        return max(1, int(self.usable_tokens * self.soft_trigger_ratio))

    @property
    def hard_limit_tokens(self) -> int:
        return max(1, int(self.usable_tokens * self.hard_trigger_ratio))


@dataclass(frozen=True, slots=True)
class RunContextCompactionState:
    """Rebuildable rolling-summary state for one long-running Run."""

    rolling_summary: str = ""
    summary_version: int = 0
    covered_event_seq: int = 0
    last_compaction_iteration: int = 0
    last_input_hash: str = ""
    compaction_count: int = 0
    covered_message_count: int = 0
    cleared_tool_before: int = 0
    retained_message_start: int = 0
    truncate_recent_tools: bool = False
    failed_summary_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "rolling_summary": self.rolling_summary,
            "summary_version": self.summary_version,
            "covered_event_seq": self.covered_event_seq,
            "last_compaction_iteration": self.last_compaction_iteration,
            "last_input_hash": self.last_input_hash,
            "compaction_count": self.compaction_count,
            "covered_message_count": self.covered_message_count,
            "cleared_tool_before": self.cleared_tool_before,
            "retained_message_start": self.retained_message_start,
            "truncate_recent_tools": self.truncate_recent_tools,
            "failed_summary_count": self.failed_summary_count,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "RunContextCompactionState":
        if not isinstance(value, dict):
            return cls()
        return cls(
            rolling_summary=str(value.get("rolling_summary", "")),
            summary_version=int(value.get("summary_version", 0)),
            covered_event_seq=int(value.get("covered_event_seq", 0)),
            last_compaction_iteration=int(value.get("last_compaction_iteration", 0)),
            last_input_hash=str(value.get("last_input_hash", "")),
            compaction_count=int(value.get("compaction_count", 0)),
            covered_message_count=int(value.get("covered_message_count", 0)),
            cleared_tool_before=int(value.get("cleared_tool_before", 0)),
            retained_message_start=int(value.get("retained_message_start", 0)),
            truncate_recent_tools=bool(value.get("truncate_recent_tools", False)),
            failed_summary_count=int(value.get("failed_summary_count", 0)),
        )


@dataclass(frozen=True, slots=True)
class RunContextProjection:
    """The exact transcript projection used for one model call."""

    messages: tuple[Message, ...]
    estimated_tokens: int
    compacted: bool = False
    rolling_summary: str = ""
    covered_event_seq: int = 0
    dropped_message_count: int = 0
    preserved_tool_call_ids: tuple[str, ...] = ()
    fallback_used: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

