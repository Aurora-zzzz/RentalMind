import asyncio

import pytest

from rentalmind.context.models import ContextSnapshot
from rentalmind.llm.errors import LLMConfigurationError, ProviderResponseError
from rentalmind.llm.providers.deepseek import (
    DeepSeekConfig,
    parse_anthropic_response,
)
from rentalmind.runtime.actions import ActionType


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

    assert response.action.type == ActionType.FINAL_ANSWER
    assert response.action.content == "hello"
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

    assert response.action.type == ActionType.CALL_CAPABILITY
    assert response.action.tool_calls[0].id == "toolu-1"
    assert response.action.tool_calls[0].arguments == {"text": "hello"}


def test_parse_structured_task_update_response() -> None:
    response = parse_anthropic_response(
        {
            "content": [
                {
                    "type": "text",
                    "text": '{"type":"update_task","task_patch":{"current_constraints":{"district":null}},"reason":"expand area"}',
                }
            ]
        }
    )

    assert response.action.type == ActionType.UPDATE_TASK
    assert response.action.task_patch == {
        "current_constraints": {"district": None}
    }


def test_parse_ignores_provider_thinking_blocks() -> None:
    response = parse_anthropic_response(
        {
            "content": [
                {"type": "thinking", "thinking": "private reasoning"},
                {"type": "text", "text": "visible answer"},
            ]
        }
    )

    assert response.action.content == "visible answer"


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

    assert response.action.content == "mocked"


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

    assert response.action.content == "recovered"
    assert [item["max_tokens"] for item in payloads] == [1024, 2048]
