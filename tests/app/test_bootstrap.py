from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.spec import ToolExecutionContext


def test_bootstrap_registers_domain_tool_and_runs_without_memory() -> None:
    def responder(messages, context, index):
        del context, index
        if not any(message.role == "tool" for message in messages):
            return Message.assistant(tool_calls=(
                ToolCall(
                    id="bootstrap-call",
                    name="search_listings",
                    arguments={"city": "上海", "district": "浦东", "bedrooms": 2},
                ),
            ))
        return Message.assistant("已完成房源搜索")

    llm = ScriptedFakeLLM(responder=responder)
    assembly = build_application(llm=llm, memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="帮我找上海浦东两室",
            user_id="test-user",
            session_id="test-session",
        )
    )

    assert result.status is RunStatus.COMPLETED
    assert result.tool_calls == 1
    assert assembly.registry.resolve("search_listings") is not None


def test_bootstrap_can_select_migrated_rentalmind_fixture() -> None:
    assembly = build_application(
        llm=ScriptedFakeLLM(
            responder=lambda messages, context, index: Message.assistant("ok")
        ),
        memory_mode="none",
        environment={
            "RENTALMIND_LISTINGS_PATH": "data/demo/rentalmind_demo_listings_v1.json"
        },
    )
    tool = assembly.registry.resolve("search_listings")
    result = asyncio.run(
        tool.handler(
            {"district": "浦东", "bedrooms": 2, "max_rent": 6000},
            ToolExecutionContext('run', 'call'),
        )
    )

    assert result["total_matches"] == 2
    assert {item["listing_id"] for item in result["listings"]} == {
        "DEMO-SH-012",
        "DEMO-SH-021",
    }


def test_bootstrap_can_select_normalized_validation_fixture() -> None:
    assembly = build_application(
        llm=ScriptedFakeLLM(
            responder=lambda messages, context, index: Message.assistant("ok")
        ),
        memory_mode="none",
        environment={
            "RENTALMIND_LISTINGS_PATH": "data/demo/rental_real_schema_v1_normalized.json"
        },
    )
    tool = assembly.registry.resolve("search_listings")
    result = asyncio.run(
        tool.handler(
            {"city": "上海", "district": "浦东", "bedrooms": 2, "max_rent": 6000},
            ToolExecutionContext('run', 'call'),
        )
    )

    assert result["total_matches"] > 0
    assert all(item["source_type"] == "external_validation" for item in result["listings"])


def test_local_knowledge_uses_explicit_semantic_provider(monkeypatch):
    from rentalmind.app import bootstrap

    class Embedding:
        provider_name = "openai_compatible"
        dimension = 8
        calls = 0

        async def embed_documents(self, texts):
            self.calls += 1
            assert len(texts) == 20
            return [(1.0,) + (0.0,) * 7 for _ in texts]

        async def embed_query(self, text):
            return (1.0,) + (0.0,) * 7

    provider = Embedding()
    monkeypatch.setattr(bootstrap, "build_embedding_provider", lambda config: provider)

    async def run():
        result = bootstrap.build_application(llm=ScriptedFakeLLM(), memory_mode="local",
            environment={"EMBEDDING_PROVIDER": "openai_compatible"})
        rows = await result.knowledge_store.query(
            query_embedding=(1.0,) + (0.0,) * 7, top_k=1)
        assert rows and rows[0][0].effective_date
        await result.knowledge_store.query(query_embedding=(1.0,) + (0.0,) * 7, top_k=1)
        assert provider.calls == 1

    asyncio.run(run())


def test_auxiliary_model_configuration_keeps_main_adapter_for_agent_turns():
    from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter

    llm = DeepSeekAnthropicAdapter.from_env(
        env={"DEEPSEEK_API_KEY": "fixture", "DEEPSEEK_MODEL": "main", "DEEPSEEK_BASE_URL": "https://example.test"},
        dotenv_path="missing-test-env",
    )
    default = build_application(llm=llm, environment={"RENTALMIND_AUXILIARY_MODEL": ""})
    assert default.runtime.context_compactor.summary_client.llm is llm
    configured = build_application(llm=llm, environment={"RENTALMIND_AUXILIARY_MODEL": "light"})
    runtime = configured.runtime
    auxiliary = runtime.context_compactor.summary_client.llm
    assert runtime.llm is llm
    assert runtime.memory_writer.extractor.llm is auxiliary
    assert runtime.memory_writer.compactor.client.llm is auxiliary
    assert auxiliary.config.model == "light" and auxiliary.config.base_url == llm.config.base_url
