from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.runtime.messages import ToolCall


def test_runtime_searches_rental_knowledge_on_demand() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(
                    id="knowledge-call",
                    name="search_rental_knowledge",
                    arguments={"query": "押金退还", "top_k": 2},
                ),
            ))
        observed["tool_message"] = messages[-1].content
        return Message.assistant("已根据知识库结果回答")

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
    assert output["knowledge_status"] == "ok"
    assert output["results"][0]["citation"]


def test_knowledge_query_can_return_no_match_without_fabricating_content() -> None:
    observed: dict[str, object] = {}

    def responder(messages, context, index):
        del context
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(
                    id="knowledge-no-match",
                    name="search_rental_knowledge",
                    arguments={"query": "量子物理黑洞", "top_k": 3},
                ),
            ))
        observed["tool_message"] = messages[-1].content
        return Message.assistant("知识库没有命中")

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
