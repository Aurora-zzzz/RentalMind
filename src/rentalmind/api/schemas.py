"""Stable HTTP request and response models for RentalMindAgentPy."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8_000)
    user_id: str = Field(default="anonymous", min_length=1, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    run_id: str | None = Field(default=None, max_length=128)
    task_id: str | None = Field(default=None, max_length=128)
    request_id: str | None = Field(default=None, max_length=128)


class ChatResponse(BaseModel):
    run_id: str
    session_id: str
    status: str
    answer: str | None = None
    error: str | None = None
    waiting_reason: str | None = None
    iterations: int
    tool_calls: int
    failed_tool_calls: int
    last_event_seq: int
    task_id: str | None = None
    task_status: str | None = None


class RunStatusResponse(ChatResponse):
    """Read-only projection returned by ``GET /v1/runs/{run_id}``."""


class TaskStatusResponse(BaseModel):
    task_id: str
    task_type: str
    session_id: str
    status: str
    goal: str
    current_constraints: dict[str, Any]
    candidate_refs: list[str]
    adaptation_count: int
    search_round: int
    workflow_options: list[dict[str, Any]]
    version: int


class LiveResponse(BaseModel):
    status: str = "ok"


class ReadyResponse(BaseModel):
    status: str
    runtime: str
    redis: str
    chroma: str
    memory_mode: str
    mcp: str = "disabled"
    build_id: str = "unknown"


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


__all__ = [
    "ChatRequest",
    "ChatResponse",
    "RunStatusResponse",
    "TaskStatusResponse",
    "LiveResponse",
    "ReadyResponse",
    "ErrorBody",
    "ErrorResponse",
]
