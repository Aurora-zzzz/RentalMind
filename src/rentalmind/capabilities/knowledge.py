"""Runtime Tool adapter for on-demand rental knowledge retrieval."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..knowledge.models import KnowledgeQuery
from ..knowledge.retriever import KnowledgeRetriever
from ..tools.spec import ToolExecutionContext, ToolSpec


def build_search_rental_knowledge_tool(
    retriever: KnowledgeRetriever,
    *,
    fault_injector: Callable[[str], Mapping[str, Any] | None] | None = None,
) -> ToolSpec:
    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string")
        top_k = arguments.get("top_k", 5)
        if not isinstance(top_k, int) or isinstance(top_k, bool):
            raise ValueError("top_k must be an integer")
        injected = fault_injector(query.strip()) if fault_injector is not None else None
        if isinstance(injected, Mapping) and str(injected.get("mode") or "") == "no_match":
            return {
                "success": True,
                "tool_name": "search_rental_knowledge",
                "query": query.strip(),
                "top_k": top_k,
                "results": [],
                "knowledge_status": "no_match",
                "knowledge_base_version": "rental-v1",
                "external_source_checked": False,
                "legal_conclusion": False,
                "fault_injected": True,
                "fault_injection": dict(injected),
                "limitations": [
                    "本次结果由评测故障注入产生，不代表知识库为空。",
                    "结果来自项目维护的租房知识文档，不代表对具体合同或当地政策作出结论。",
                ],
            }
        results = await retriever.search(
            KnowledgeQuery(
                query=query.strip(),
                top_k=top_k,
                domain=str(arguments.get("domain") or "rental").strip() or "rental",
            )
        )
        return {
            "success": True,
            "tool_name": "search_rental_knowledge",
            "query": query.strip(),
            "top_k": top_k,
            "results": [item.to_dict() for item in results],
            "knowledge_status": "matched" if results else "no_match",
            "knowledge_base_version": "rental-v1",
            "external_source_checked": False,
            "legal_conclusion": False,
            "limitations": [
                "结果来自项目维护的租房知识文档，不代表对具体合同或当地政策作出结论。",
                "回答时应保留结果中的 citation，不应把未命中内容补写成事实。",
            ],
        }

    return ToolSpec(
        name="search_rental_knowledge",
        version="1",
        description=(
            "Search the curated rental knowledge base on demand. It returns "
            "source-bearing snippets and never checks live listings or gives legal advice."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer"},
                "domain": {"type": "string"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["success", "results", "knowledge_status"],
        },
        tags=("rental", "knowledge", "rag", "read_only"),
        side_effect="read",
        timeout_seconds=5.0,
        handler=handler,
    )


__all__ = ["build_search_rental_knowledge_tool"]
