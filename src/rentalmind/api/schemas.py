"""Stable HTTP request and response models for RentalMindAgentPy."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TextBlock(BaseModel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=8_000)


class ImageURL(BaseModel):
    type: Literal["url"]
    url: str = Field(pattern=r"^https?://", max_length=4096)


class ImageBase64(BaseModel):
    type: Literal["base64"]
    media_type: Literal["image/jpeg", "image/png", "image/gif", "image/webp"]
    data: str = Field(min_length=1, max_length=7_000_000, repr=False)


class ImageBlock(BaseModel):
    type: Literal["image"]
    source: Annotated[ImageURL | ImageBase64, Field(discriminator="type")]


ContentBlock = Annotated[TextBlock | ImageBlock, Field(discriminator="type")]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Annotated[str, Field(min_length=1, max_length=8_000)] | Annotated[
        list[ContentBlock], Field(min_length=1, max_length=16)
    ]
    user_id: str = Field(default="anonymous", min_length=1, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    run_id: str | None = Field(default=None, max_length=128)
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


class RunStatusResponse(ChatResponse):
    """Read-only projection returned by ``GET /v1/runs/{run_id}``."""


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
    "LiveResponse",
    "ReadyResponse",
    "ErrorBody",
    "ErrorResponse",
]
