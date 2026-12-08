"""DeepSeek adapter using its Anthropic-compatible Messages API."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..errors import (
    LLMConfigurationError,
    ProviderRequestError,
    ProviderResponseError,
)
from ..protocol import ModelResponse, ModelUsage
from ..serialization import serialize_anthropic_request
from ...context.models import ContextSnapshot
from ...runtime.actions import AgentAction
from ...runtime.messages import Message, ToolCall


@dataclass(frozen=True, slots=True)
class DeepSeekConfig:
    api_key: str = field(repr=False)
    base_url: str = "https://api.deepseek.com/anthropic"
    model: str = "deepseek-flash"
    max_tokens: int = 1024
    timeout_seconds: float = 30.0
    system_prompt: str | None = None
    anthropic_version: str = "2023-06-01"

    @classmethod
    def from_env(
        cls,
        *,
        env: Mapping[str, str] | None = None,
        dotenv_path: str | Path | None = None,
    ) -> "DeepSeekConfig":
        values = dict(os.environ if env is None else env)
        if dotenv_path is None:
            dotenv_path = Path.cwd() / ".env"
        if dotenv_path and Path(dotenv_path).exists():
            for key, value in _read_dotenv(Path(dotenv_path)).items():
                values.setdefault(key, value)

        api_key = (
            values.get("DEEPSEEK_API_KEY")
            or values.get("ANTHROPIC_API_KEY")
            or values.get("ANTHROPIC_AUTH_TOKEN")
            or ""
        ).strip()
        if not api_key:
            raise LLMConfigurationError(
                "missing DEEPSEEK_API_KEY/ANTHROPIC_API_KEY configuration"
            )
        base_url = (
            values.get("DEEPSEEK_BASE_URL")
            or values.get("ANTHROPIC_BASE_URL")
            or cls.base_url
        ).strip()
        model = (
            values.get("DEEPSEEK_MODEL")
            or values.get("ANTHROPIC_MODEL")
            or cls.model
        ).strip()
        return cls(
            api_key=api_key,
            base_url=base_url,
            model=model,
            max_tokens=_positive_int(values.get("DEEPSEEK_MAX_TOKENS"), 1024),
            timeout_seconds=_positive_float(
                values.get("DEEPSEEK_TIMEOUT_SECONDS"), 30.0
            ),
            system_prompt=values.get("DEEPSEEK_SYSTEM_PROMPT"),
        )


class DeepSeekAnthropicAdapter:
    """Async LLM client for DeepSeek's Anthropic-compatible endpoint."""

    def __init__(self, config: DeepSeekConfig) -> None:
        self.config = config

    @classmethod
    def from_env(
        cls,
        *,
        env: Mapping[str, str] | None = None,
        dotenv_path: str | Path | None = None,
    ) -> "DeepSeekAnthropicAdapter":
        return cls(DeepSeekConfig.from_env(env=env, dotenv_path=dotenv_path))

    async def respond(
        self,
        *,
        messages: tuple[Message, ...],
        context: ContextSnapshot,
        options: dict[str, Any] | None = None,
    ) -> ModelResponse:
        options = options or {}
        max_tokens = _positive_int(options.get("max_tokens"), self.config.max_tokens)
        request_payload = serialize_anthropic_request(
            messages=messages,
            context=context,
            model=str(options.get("model", self.config.model)),
            max_tokens=max_tokens,
            system=options.get("system", self.config.system_prompt),
        )
        raw = await asyncio.to_thread(self._request_json, request_payload)
        try:
            return parse_anthropic_response(raw)
        except ProviderResponseError as exc:
            # Some DeepSeek reasoning responses can consume the whole output
            # budget with private thinking blocks and return no visible text
            # or tool_use block.  Retry once with a larger bounded response
            # budget; malformed schemas and provider errors are not retried.
            if "no text or tool use" not in str(exc) or max_tokens >= 4096:
                raise
            retry_payload = dict(request_payload)
            retry_payload["max_tokens"] = min(max_tokens * 2, 4096)
            retry_raw = await asyncio.to_thread(self._request_json, retry_payload)
            return parse_anthropic_response(retry_raw)

    def _request_json(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = self.config.base_url.rstrip("/") + "/v1/messages"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            url,
            data=body,
            method="POST",
            headers={
                "content-type": "application/json",
                "x-api-key": self.config.api_key,
                "anthropic-version": self.config.anthropic_version,
            },
        )
        try:
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = _read_http_error(exc).replace(self.config.api_key, "[redacted]")
            raise ProviderRequestError(
                f"DeepSeek request failed with HTTP {exc.code}: {detail}"
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderRequestError(f"DeepSeek request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ProviderRequestError("DeepSeek returned invalid JSON") from exc
        if not isinstance(decoded, dict):
            raise ProviderRequestError("DeepSeek response must be a JSON object")
        if decoded.get("type") == "error" or "error" in decoded:
            raise ProviderRequestError(
                f"DeepSeek provider error: {_error_detail(decoded)}"
            )
        return decoded


def parse_anthropic_response(raw: Mapping[str, Any]) -> ModelResponse:
    content = raw.get("content")
    if not isinstance(content, list):
        raise ProviderResponseError("Anthropic response content must be a list")

    text_parts: list[str] = []
    tool_calls: list[ToolCall] = []
    for block in content:
        if not isinstance(block, Mapping):
            raise ProviderResponseError("Anthropic content block must be an object")
        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if not isinstance(text, str):
                raise ProviderResponseError("Anthropic text block requires text")
            text_parts.append(text)
        elif block_type in {"thinking", "redacted_thinking"}:
            # DeepSeek may return internal reasoning blocks. They are not
            # canonical assistant content and must never be shown to users or
            # written into the Runtime transcript.
            continue
        elif block_type == "tool_use":
            tool_id = block.get("id")
            name = block.get("name")
            arguments = block.get("input")
            if not isinstance(tool_id, str) or not tool_id:
                raise ProviderResponseError("tool_use requires a non-empty id")
            if not isinstance(name, str) or not name:
                raise ProviderResponseError("tool_use requires a non-empty name")
            if not isinstance(arguments, dict):
                raise ProviderResponseError("tool_use input must be an object")
            tool_calls.append(
                ToolCall(id=tool_id, name=name, arguments=dict(arguments))
            )
        else:
            raise ProviderResponseError(
                f"unsupported Anthropic content block type: {block_type}"
            )

    if tool_calls:
        action = AgentAction.call_capability(*tool_calls)
    elif text_parts:
        text = "\n".join(text_parts)
        action = _parse_structured_action(text) or AgentAction.final_answer(text)
    else:
        raise ProviderResponseError("Anthropic response contained no text or tool use")

    usage = raw.get("usage")
    model_usage = None
    if isinstance(usage, Mapping):
        model_usage = ModelUsage(
            input_tokens=_optional_int(usage.get("input_tokens")),
            output_tokens=_optional_int(usage.get("output_tokens")),
        )
    return ModelResponse(
        action=action,
        raw=dict(raw),
        finish_reason=(
            str(raw["stop_reason"]) if raw.get("stop_reason") is not None else None
        ),
        usage=model_usage,
        provider_metadata={
            "provider": "deepseek",
            "id": raw.get("id"),
            "model": raw.get("model"),
            "role": raw.get("role"),
        },
    )


def _parse_structured_action(text: str) -> AgentAction | None:
    """Accept the one bounded non-tool action needed by Agentic Tasks.

    Anthropic-compatible providers expose capabilities as tool calls, but an
    adaptive task update is a Runtime state action rather than a Tool.  The
    adapter therefore accepts an exact JSON action object and leaves ordinary
    prose untouched.
    """

    candidate = text.strip()
    if not candidate.startswith("{") or not candidate.endswith("}"):
        return None
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict):
        return None
    action_type = value.get("type") or value.get("action")
    if action_type != "update_task":
        return None
    patch = value.get("task_patch", value.get("patch"))
    if not isinstance(patch, dict) or not patch:
        raise ProviderResponseError("update_task JSON requires a non-empty task_patch")
    return AgentAction.update_task(
        patch,
        reason=str(value.get("reason") or "model proposed a task adaptation"),
    )


def _read_dotenv(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key:
            result[key] = value
    return result


def _read_http_error(exc: HTTPError) -> str:
    try:
        return exc.read().decode("utf-8")[:500]
    except OSError:
        return str(exc.reason)


def _error_detail(payload: Mapping[str, Any]) -> str:
    error = payload.get("error")
    if isinstance(error, Mapping):
        return str(error.get("message") or error)
    return str(error or payload.get("message") or payload)


def _positive_int(value: object, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise LLMConfigurationError(f"invalid integer configuration: {value}") from exc
    if parsed <= 0:
        raise LLMConfigurationError("integer configuration must be positive")
    return parsed


def _positive_float(value: object, default: float) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise LLMConfigurationError(f"invalid float configuration: {value}") from exc
    if parsed <= 0:
        raise LLMConfigurationError("float configuration must be positive")
    return parsed


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
