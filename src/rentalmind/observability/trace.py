"""Project canonical Runtime events into a read-only run trace."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Iterable, Mapping

from ..runtime.events import Event, EventType


@dataclass(frozen=True, slots=True)
class ToolSpan:
    tool_name: str
    tool_call_id: str | None
    status: str
    duration_ms: int = 0
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ModelSpan:
    iteration: int
    input_tokens: int = 0
    output_tokens: int = 0
    provider: str | None = None
    finish_reason: str | None = None
    kind: str = "agent"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RunTrace:
    run_id: str
    session_id: str
    status: str
    started_at: str | None
    ended_at: str | None
    duration_ms: float
    tool_spans: tuple[ToolSpan, ...] = ()
    model_spans: tuple[ModelSpan, ...] = ()
    error: str | None = None
    budget_exceeded: bool = False
    final_message: str | None = None

    @property
    def total_input_tokens(self) -> int:
        return sum(item.input_tokens for item in self.model_spans)

    @property
    def total_output_tokens(self) -> int:
        return sum(item.output_tokens for item in self.model_spans)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "tool_spans": [item.to_dict() for item in self.tool_spans],
            "model_spans": [item.to_dict() for item in self.model_spans],
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "error": self.error,
            "budget_exceeded": self.budget_exceeded,
            "final_message": self.final_message,
        }


class TraceProjector:
    """Pure projection; it does not append events or store another trace."""

    def project(self, events: Iterable[Event | Mapping[str, Any]]) -> RunTrace:
        items = list(events)
        if not items:
            raise ValueError("cannot project an empty event sequence")
        first = _event_dict(items[0])
        last = _event_dict(items[-1])
        tool_spans: dict[str, dict[str, Any]] = {}
        model_spans: list[ModelSpan] = []
        status = "running"
        error: str | None = None
        final_message: str | None = None
        budget_exceeded = False
        for raw_item in items:
            item = _event_dict(raw_item)
            event_type = str(item.get("type"))
            payload = item.get("payload") if isinstance(item.get("payload"), Mapping) else {}
            if event_type == EventType.TOOL_CALL_REQUESTED:
                call_id = str(payload.get("tool_call_id") or "")
                tool_spans[call_id] = {
                    "tool_name": str(payload.get("tool_name") or "unknown"),
                    "tool_call_id": call_id or None,
                    "status": "requested",
                    "duration_ms": 0,
                    "error_code": None,
                }
            elif event_type in {EventType.TOOL_CALL_COMPLETED, EventType.TOOL_CALL_FAILED, EventType.TOOL_CALL_REJECTED}:
                call_id = str(payload.get("tool_call_id") or "")
                span = tool_spans.setdefault(call_id, {"tool_name": str(payload.get("tool_name") or "unknown"), "tool_call_id": call_id or None})
                span["status"] = "success" if event_type == EventType.TOOL_CALL_COMPLETED else "failed" if event_type == EventType.TOOL_CALL_FAILED else "rejected"
                span["duration_ms"] = int(payload.get("duration_ms") or 0)
                span["error_code"] = payload.get("error_code") or payload.get("error")
            elif event_type == EventType.MODEL_CALL_COMPLETED:
                usage = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else {}
                metadata = payload.get("provider_metadata") if isinstance(payload.get("provider_metadata"), Mapping) else {}
                model_spans.append(ModelSpan(
                    iteration=int(payload.get("iteration") or len(model_spans) + 1),
                    input_tokens=int(usage.get("input_tokens") or 0),
                    output_tokens=int(usage.get("output_tokens") or 0),
                    provider=str(metadata.get("provider")) if metadata.get("provider") else None,
                    finish_reason=str(payload.get("finish_reason")) if payload.get("finish_reason") else None,
                    kind="agent",
                ))
            elif event_type == EventType.CONTEXT_COMPACTION_COMPLETED:
                usage = payload.get("summary_usage") if isinstance(payload.get("summary_usage"), Mapping) else None
                if usage is not None:
                    metadata = payload.get("summary_provider_metadata") if isinstance(payload.get("summary_provider_metadata"), Mapping) else {}
                    model_spans.append(ModelSpan(
                        iteration=int(payload.get("iteration") or len(model_spans) + 1),
                        input_tokens=int(usage.get("input_tokens") or 0),
                        output_tokens=int(usage.get("output_tokens") or 0),
                        provider=str(metadata.get("provider")) if metadata.get("provider") else None,
                        finish_reason="context_summary",
                        kind="context_summary",
                    ))
            elif event_type == EventType.RUN_COMPLETED:
                status = "completed"
                final_message = str(payload.get("final_message") or "")
            elif event_type == EventType.RUN_WAITING_FOR_USER:
                status = "waiting_user"
            elif event_type == EventType.RUN_FAILED:
                status = "failed"
                error = str(payload.get("error") or "run failed")
            elif event_type == EventType.RUN_TERMINATED:
                status = "terminated"
                error = str(payload.get("reason") or "run terminated")
            elif event_type == EventType.BUDGET_EXCEEDED:
                budget_exceeded = True
                error = str(payload.get("reason") or error or "budget exceeded")
        started = _occurred_at(first)
        ended = _occurred_at(last)
        duration_ms = max(0.0, (ended - started).total_seconds() * 1000.0)
        return RunTrace(
            run_id=str(first.get("run_id")),
            session_id=str(first.get("session_id")),
            status=status,
            started_at=started.isoformat(),
            ended_at=ended.isoformat(),
            duration_ms=round(duration_ms, 3),
            tool_spans=tuple(ToolSpan(**value) for value in tool_spans.values()),
            model_spans=tuple(model_spans),
            error=error,
            budget_exceeded=budget_exceeded,
            final_message=final_message,
        )


def _event_dict(event: Event | Mapping[str, Any]) -> Mapping[str, Any]:
    return event.to_dict() if isinstance(event, Event) else event


def _occurred_at(event: Mapping[str, Any]) -> datetime:
    value = event.get("occurred_at")
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


__all__ = ["ModelSpan", "RunTrace", "ToolSpan", "TraceProjector"]
