from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.messages import ToolCall


def test_runtime_searches_rental_knowledge_on_demand() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="knowledge-call",
                    name="search_rental_knowledge",
                    arguments={"query": "押金退还", "top_k": 2},
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("已根据知识库结果回答")

    assembly = build_application(llm=ScriptedFakeLLM(responder=responder), memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="解释押金退还的一般注意事项",
            user_id="phase8c-knowledge-user",
            session_id="phase8c-knowledge-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "已根据知识库结果回答"
    assert content["status"] == "success"
    output = content["output"]
    assert output["tool_name"] == "search_rental_knowledge"
    assert output["knowledge_status"] == "matched"
    assert output["results"][0]["citation"]


def test_knowledge_query_can_return_no_match_without_fabricating_content() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="knowledge-no-match",
                    name="search_rental_knowledge",
                    arguments={"query": "量子物理黑洞", "top_k": 3},
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("知识库没有命中")

    assembly = build_application(llm=ScriptedFakeLLM(responder=responder), memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="查询一个不在租房知识库中的问题",
            user_id="phase8c-no-match-user",
            session_id="phase8c-no-match-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "知识库没有命中"
    assert content["output"]["knowledge_status"] == "no_match"
    assert content["output"]["results"] == []


def test_public_search_failure_is_visible_and_report_can_degrade() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="public-search",
                    name="search_public_evidence",
                    arguments={"query": "房源A公开投诉"},
                )
            )
        if index == 1:
            return AgentAction.call_capability(
                ToolCall(
                    id="verification-report",
                    name="build_listing_verification_report",
                    arguments={
                        "listing": {"listing_id": "A", "community": "幸福小区"},
                        "evidence": [],
                        "search_status": "failed",
                        "searches_performed": 1,
                    },
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("公开核验未完成")

    assembly = build_application(llm=ScriptedFakeLLM(responder=responder), memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="核验房源A的公开投诉",
            user_id="phase8c-evidence-user",
            session_id="phase8c-evidence-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "公开核验未完成"
    assert content["status"] == "success"
    assert content["output"]["overall_status"] == "search_failed"


def test_injected_public_evidence_provider_round_trips_results() -> None:
    class Provider:
        async def search(self, query: str, *, top_k: int):
            return {
                "success": True,
                "provider": "fake-public",
                "query": query,
                "top_k": top_k,
                "results": [{"title": "A", "snippet": "listing A", "listing_id": "A"}],
                "search_status": "success",
                "upstream_success": True,
            }

    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="public-provider",
                    name="search_public_evidence",
                    arguments={"query": "A投诉"},
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("已取得公开证据候选")

    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
        public_evidence_provider=Provider(),
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message="搜索A的公开信息",
            user_id="phase8c-provider-user",
            session_id="phase8c-provider-session",
        )
    )

    assert result.final_message == "已取得公开证据候选"
    assert observed["tool_message"]["output"]["provider"] == "fake-public"


def test_runtime_creates_fact_only_dispute_summary() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="dispute-call",
                    name="create_rental_dispute_summary",
                    arguments={"reason": "押金未退", "timeline": [], "evidence": []},
                )
            )
        observed["tool_message"] = messages[-1].content
        return AgentAction.final_answer("已整理争议事实")

    assembly = build_application(llm=ScriptedFakeLLM(responder=responder), memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="整理押金争议",
            user_id="phase8c-dispute-user",
            session_id="phase8c-dispute-session",
        )
    )

    content = observed["tool_message"]
    assert result.final_message == "已整理争议事实"
    assert content["output"]["legal_conclusion"] is False
    assert content["output"]["evidence_gaps"]
