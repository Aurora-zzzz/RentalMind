import asyncio
import io
import ssl
from http.client import RemoteDisconnected
from unittest.mock import AsyncMock, Mock
from urllib.error import HTTPError, URLError

import pytest

from rentalmind.context.models import ContextSnapshot
from rentalmind.llm.errors import LLMConfigurationError, ProviderRequestError, ProviderResponseError
from rentalmind.llm.providers import deepseek
from rentalmind.llm.providers.deepseek import (
    DeepSeekConfig,
    parse_anthropic_response,
)


def _empty_context() -> ContextSnapshot:
    return ContextSnapshot(
        messages=(),
        tool_schemas=(),
        blocks=(),
        provider_names=(),
    )


def test_deepseek_config_reads_anthropic_compatible_environment_without_exposing_key() -> None:
    config = DeepSeekConfig.from_env(
        env={
            "ANTHROPIC_API_KEY": "secret-value",
            "ANTHROPIC_BASE_URL": "https://example.test/anthropic",
            "ANTHROPIC_MODEL": "deepseek-flash",
            "DEEPSEEK_MAX_TOKENS": "512",
        },
        dotenv_path="D:/path/that/does/not/exist/.env",
    )

    assert config.base_url == "https://example.test/anthropic"
    assert config.model == "deepseek-flash"
    assert config.max_tokens == 512
    assert "secret-value" not in repr(config)


def test_deepseek_config_requires_api_key() -> None:
    with pytest.raises(LLMConfigurationError):
        DeepSeekConfig.from_env(
            env={},
            dotenv_path="D:/path/that/does/not/exist/.env",
        )


def test_parse_text_response_to_final_answer() -> None:
    response = parse_anthropic_response(
        {
            "id": "msg-1",
            "model": "deepseek-flash",
            "role": "assistant",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "hello"}],
            "usage": {"input_tokens": 3, "output_tokens": 2},
        }
    )

    assert response.message.content == "hello"
    assert response.finish_reason == "end_turn"
    assert response.usage is not None
    assert response.usage.input_tokens == 3


def test_parse_tool_use_response_to_call_capability() -> None:
    response = parse_anthropic_response(
        {
            "id": "msg-2",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu-1",
                    "name": "echo",
                    "input": {"text": "hello"},
                }
            ],
            "stop_reason": "tool_use",
        }
    )

    assert response.message.tool_calls[0].id == "toolu-1"
    assert response.message.tool_calls[0].arguments == {"text": "hello"}


def test_parse_ignores_provider_thinking_blocks() -> None:
    response = parse_anthropic_response(
        {
            "content": [
                {"type": "thinking", "thinking": "private reasoning"},
                {"type": "text", "text": "visible answer"},
            ]
        }
    )

    assert response.message.content == "visible answer"


def test_parse_rejects_malformed_provider_response() -> None:
    with pytest.raises(ProviderResponseError):
        parse_anthropic_response({"content": [{"type": "tool_use", "id": "x"}]})


def test_adapter_responds_through_a_mocked_http_method() -> None:
    from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter

    adapter = DeepSeekAnthropicAdapter(
        DeepSeekConfig(api_key="secret", base_url="https://example.test")
    )

    adapter._request_json = lambda payload: {
        "content": [{"type": "text", "text": "mocked"}],
        "stop_reason": "end_turn",
    }
    response = asyncio.run(
        adapter.respond(messages=(), context=_empty_context())
    )

    assert response.message.content == "mocked"


def test_adapter_retries_thinking_only_response_with_bounded_budget() -> None:
    from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter

    adapter = DeepSeekAnthropicAdapter(
        DeepSeekConfig(api_key="secret", base_url="https://example.test", max_tokens=1024)
    )
    payloads = []

    def request(payload):
        payloads.append(payload)
        if len(payloads) == 1:
            return {"content": [{"type": "thinking", "thinking": "private"}]}
        return {"content": [{"type": "text", "text": "recovered"}]}

    adapter._request_json = request
    response = asyncio.run(adapter.respond(messages=(), context=_empty_context()))

    assert response.message.content == "recovered"
    assert [item["max_tokens"] for item in payloads] == [1024, 2048]

def test_json_text_stays_text_alongside_native_tool_call():
    text = '{"type":"update_task","task_patch":{"ignored":true}}'
    response = parse_anthropic_response({
        "content": [
            {"type": "text", "text": text},
            {"type": "tool_use", "id": "native", "name": "echo", "input": {}},
        ],
    }, purpose="subagent")
    assert response.message.content == text
    assert [call.id for call in response.message.tool_calls] == ["native"]
    assert response.provider_metadata["purpose"] == "subagent"


def test_default_limits_and_truncation_marker(caplog):
    config = DeepSeekConfig.from_env(env={"DEEPSEEK_API_KEY": "fixture"},
                                    dotenv_path="D:/path/that/does/not/exist/.env")
    assert config.max_tokens == 4096
    assert config.timeout_seconds == 60.0
    response = parse_anthropic_response({
        "content": [{"type": "text", "text": "partial"}], "stop_reason": "max_tokens",
    }, purpose="judge")
    assert response.finish_reason == "max_tokens"
    assert response.provider_metadata["truncated"] is True
    assert "truncated" in caplog.text


def test_retries_transient_transport_with_short_backoff(monkeypatch):
    payload = b'{"content":[{"type":"text","text":"recovered"}]}'
    open_http = Mock(side_effect=[URLError(ssl.SSLEOFError()), RemoteDisconnected(), io.BytesIO(payload)])
    sleep = AsyncMock()
    monkeypatch.setattr(deepseek, "urlopen", open_http)
    monkeypatch.setattr(deepseek.asyncio, "sleep", sleep)
    adapter = deepseek.DeepSeekAnthropicAdapter(DeepSeekConfig(api_key="key"))

    response = asyncio.run(adapter.respond(messages=(), context=_empty_context()))

    assert response.message.content == "recovered"
    assert open_http.call_count == 3
    assert [call.args for call in sleep.await_args_list] == [(1.0,), (2.0,)]
    assert len({call.args[0].data for call in open_http.call_args_list}) == 1


@pytest.mark.parametrize(("error", "attempts"), [
    (ConnectionResetError(), 3),
    (TimeoutError(), 3),
    (URLError(ssl.SSLCertVerificationError()), 1),
    (HTTPError("https://example.test", 400, "Bad request", {}, io.BytesIO()), 1),
    (HTTPError("https://example.test", 401, "Unauthorized", {}, io.BytesIO()), 1),
])
def test_transport_retry_exhaustion_and_permanent_errors(monkeypatch, error, attempts):
    open_http = Mock(side_effect=error)
    sleep = AsyncMock()
    monkeypatch.setattr(deepseek, "urlopen", open_http)
    monkeypatch.setattr(deepseek.asyncio, "sleep", sleep)
    adapter = deepseek.DeepSeekAnthropicAdapter(DeepSeekConfig(api_key="key"))

    with pytest.raises(ProviderRequestError):
        asyncio.run(adapter.respond(messages=(), context=_empty_context()))

    assert open_http.call_count == attempts
    assert sleep.await_count == attempts - 1


def test_auxiliary_thinking_option_falls_back_without_changing_primary_requests():
    adapter = deepseek.DeepSeekAnthropicAdapter(DeepSeekConfig(api_key="test", max_tokens=9216))
    payloads = []

    def request(payload):
        payloads.append(dict(payload))
        if "thinking" in payload:
            cause = HTTPError("https://example.test", 400, "invalid", {}, None)
            raise ProviderRequestError("unsupported field thinking") from cause
        return {"content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn"}

    adapter._request_json = request
    asyncio.run(adapter.respond(messages=(), context=_empty_context(), purpose="memory_extract",
                               options={"thinking": {"type": "disabled"}, "max_tokens": 8192}))
    asyncio.run(adapter.respond(messages=(), context=_empty_context(), purpose="agent_turn"))
    assert payloads[0]["thinking"] == {"type": "disabled"}
    assert "thinking" not in payloads[1] and "thinking" not in payloads[2]
    assert [payload["max_tokens"] for payload in payloads] == [9216] * 3
