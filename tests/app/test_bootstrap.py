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
