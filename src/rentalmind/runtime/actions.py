"""Structured actions accepted by the runtime."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .messages import ToolCall


class ActionType(StrEnum):
    FINAL_ANSWER = "final_answer"
    CALL_CAPABILITY = "call_capability"
    ASK_USER = "ask_user"
    UPDATE_PLAN = "update_plan"
    UPDATE_TASK = "update_task"
    RETRY = "retry"
    STOP = "stop"


@dataclass(frozen=True, slots=True)
class AgentAction:
    """A model decision after provider-specific parsing."""

    type: ActionType
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    question: str | None = None
    reason: str | None = None
    plan_patch: dict[str, object] | None = None
    task_patch: dict[str, object] | None = None

    @classmethod
    def final_answer(cls, content: str) -> "AgentAction":
        return cls(type=ActionType.FINAL_ANSWER, content=content)

    @classmethod
    def call_capability(cls, *tool_calls: ToolCall) -> "AgentAction":
        if not tool_calls:
            raise ValueError("call_capability requires at least one tool call")
        return cls(type=ActionType.CALL_CAPABILITY, tool_calls=tuple(tool_calls))

    @classmethod
    def ask_user(cls, question: str) -> "AgentAction":
        return cls(type=ActionType.ASK_USER, question=question)

    @classmethod
    def stop(cls, reason: str) -> "AgentAction":
        return cls(type=ActionType.STOP, reason=reason)

    @classmethod
    def update_plan(
        cls,
        plan_patch: dict[str, object],
        *,
        reason: str = "model proposed a plan update",
    ) -> "AgentAction":
        return cls(
            type=ActionType.UPDATE_PLAN,
            plan_patch=dict(plan_patch),
            reason=reason,
        )

    @classmethod
    def update_task(
        cls,
        task_patch: dict[str, object],
        *,
        reason: str = "model proposed a task adaptation",
    ) -> "AgentAction":
        return cls(
            type=ActionType.UPDATE_TASK,
            task_patch=dict(task_patch),
            reason=reason,
        )

