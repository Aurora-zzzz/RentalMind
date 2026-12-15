"""DeepSeek adapter using its Anthropic-compatible Messages API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import ssl
from dataclasses import dataclass, field
from http.client import IncompleteRead, RemoteDisconnected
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
from ...configuration import read_dotenv
from ...context.models import ContextSnapshot
from ...runtime.messages import Message, ToolCall


DEFAULT_BASE_URL = "https://api.deepseek.com/anthropic"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TIMEOUT_SECONDS = 60.0
_TRANSPORT_BACKOFF_SECONDS = (1.0, 2.0)
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DeepSeekConfig:
    api_key: str = field(repr=False)
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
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
        if dotenv_path:
            for key, value in read_dotenv(Path(dotenv_path)).items():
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
            or DEFAULT_BASE_URL
        ).strip()
        model = (
            values.get("DEEPSEEK_MODEL")
            or values.get("ANTHROPIC_MODEL")
            or DEFAULT_MODEL
        ).strip()
        return cls(
            api_key=api_key,
            base_url=base_url,
            model=model,
            max_tokens=_positive_int(values.get("DEEPSEEK_MAX_TOKENS"), DEFAULT_MAX_TOKENS),
            timeout_seconds=_positive_float(
                values.get("DEEPSEEK_TIMEOUT_SECONDS"), DEFAULT_TIMEOUT_SECONDS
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
        purpose: str | None = None,
    ) -> ModelResponse:
        options = options or {}
        max_tokens = _positive_int(options.get("max_tokens"), self.config.max_tokens)
        if purpose in {"memory_extract", "memory_summary", "context_compaction"}:
            max_tokens = max(max_tokens, self.config.max_tokens)
        request_payload = serialize_anthropic_request(
            messages=messages,
            context=context,
            model=str(options.get("model", self.config.model)),
            max_tokens=max_tokens,
            system=options.get("system", self.config.system_prompt),
        )
        if options.get("thinking") == {"type": "disabled"}:
            request_payload["thinking"] = {"type": "disabled"}
        try:
            raw = await self._request_with_transport_retry(request_payload, purpose=purpose)
        except ProviderRequestError as exc:
            cause = exc.__cause__
            if ("thinking" not in request_payload or not isinstance(cause, HTTPError)
                    or cause.code not in {400, 422} or "thinking" not in str(exc).lower()):
                raise
            _LOGGER.info("Gateway rejected the thinking option for %s; retrying without it", purpose)
            request_payload.pop("thinking")
            raw = await self._request_with_transport_retry(request_payload, purpose=purpose)
        try:
            return parse_anthropic_response(raw, purpose=purpose)
        except ProviderResponseError as exc:
            # Some DeepSeek reasoning responses can consume the whole output
            # budget with private thinking blocks and return no visible text
            # or tool_use block.  Retry once with a larger bounded response
            # budget; malformed schemas and provider errors are not retried.
            if "no text or tool use" not in str(exc) or max_tokens >= 4096:
                raise
            retry_payload = dict(request_payload)
            retry_payload["max_tokens"] = min(max_tokens * 2, 4096)
            retry_raw = await self._request_with_transport_retry(retry_payload, purpose=purpose)
            return parse_anthropic_response(retry_raw, purpose=purpose)

    async def _request_with_transport_retry(self, payload, *, purpose):
        for attempt in range(len(_TRANSPORT_BACKOFF_SECONDS) + 1):
            try:
                return await asyncio.to_thread(self._request_json, payload)
            except ProviderRequestError as exc:
                cause = exc.__cause__
                if attempt == len(_TRANSPORT_BACKOFF_SECONDS) or not _is_transient_transport(cause):
                    raise
                delay = _TRANSPORT_BACKOFF_SECONDS[attempt]
                reason = cause.reason if isinstance(cause, URLError) else cause
                _LOGGER.warning(
                    "Retrying DeepSeek transport (purpose=%s, error_type=%s, delay=%gs)",
                    purpose, type(reason).__name__, delay,
                )
                await asyncio.sleep(delay)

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
        except (URLError, OSError, IncompleteRead) as exc:
            detail = str(exc).replace(self.config.api_key, "[redacted]")
            raise ProviderRequestError(f"DeepSeek request failed: {detail}") from exc
        except json.JSONDecodeError as exc:
            raise ProviderRequestError("DeepSeek returned invalid JSON") from exc
        if not isinstance(decoded, dict):
            raise ProviderRequestError("DeepSeek response must be a JSON object")
        if decoded.get("type") == "error" or "error" in decoded:
            raise ProviderRequestError(
                f"DeepSeek provider error: {_error_detail(decoded).replace(self.config.api_key, '[redacted]')}"
            )
        return decoded


def _is_transient_transport(error: BaseException | None) -> bool:
    if isinstance(error, HTTPError):
        return False
    if isinstance(error, URLError):
        return _is_transient_transport(error.reason)
    if isinstance(error, socket.gaierror):
        return error.errno == socket.EAI_AGAIN
    return isinstance(error, (ssl.SSLEOFError, RemoteDisconnected, IncompleteRead,
                              ConnectionError, TimeoutError))


def parse_anthropic_response(raw: Mapping[str, Any], *, purpose: str | None = None) -> ModelResponse:
    truncated = raw.get("stop_reason") == "max_tokens"
    if truncated:
        logging.getLogger(__name__).warning("Model output truncated (purpose=%s)", purpose)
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

    usage = raw.get("usage")
    model_usage = None
    if isinstance(usage, Mapping):
        model_usage = ModelUsage(
            input_tokens=_optional_int(usage.get("input_tokens")),
            output_tokens=_optional_int(usage.get("output_tokens")),
        )
    if not tool_calls and not text_parts:
        error = ProviderResponseError("Anthropic response contained no text or tool use")
        error.usage, error.finish_reason = model_usage, raw.get("stop_reason")
        error.provider_metadata = {"provider": "deepseek", "purpose": purpose, "truncated": truncated}
        raise error
    return ModelResponse(
        message=Message.assistant("\n".join(text_parts), tool_calls=tuple(tool_calls)),
        raw=dict(raw),
        finish_reason=(
            str(raw["stop_reason"]) if raw.get("stop_reason") is not None else None
        ),
        usage=model_usage,
        provider_metadata={
            "provider": "deepseek",
            "purpose": purpose,
            "truncated": truncated,
            "id": raw.get("id"),
            "model": raw.get("model"),
            "role": raw.get("role"),
        },
    )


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
