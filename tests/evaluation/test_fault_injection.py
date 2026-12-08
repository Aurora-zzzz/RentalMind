from __future__ import annotations

import asyncio

from rentalmind.capabilities.knowledge import build_search_rental_knowledge_tool
from rentalmind.evaluation.legacy import load_agent_scenarios


class _Retriever:
    async def search(self, query):
        raise AssertionError("the injected query must not reach the retriever")


def test_failure_scenarios_declare_stable_fault_injection_contracts() -> None:
    scenarios = {item.scenario_id: item for item in load_agent_scenarios()}

    assert scenarios["S09_search_failure_partial"].fault_injection == {
        "target": "search_public_evidence",
        "mode": "return_failure",
        "error_type": "timeout",
        "provider": "eval-fixture",
    }
    assert scenarios["S14_rag_failure_partial"].fault_injection["target"] == "search_rental_knowledge"
    assert scenarios["S14_rag_failure_partial"].fault_injection["match"] == "any"
    assert scenarios["S16_timeout_degradation"].fault_injection["mode"] == "raise_timeout"


def test_knowledge_fault_injector_returns_explicit_no_match_without_retriever_call() -> None:
    tool = build_search_rental_knowledge_tool(
        _Retriever(),
        fault_injector=lambda query: {
            "target": "search_rental_knowledge",
            "mode": "no_match",
            "query_marker": "forced",
        }
        if "forced" in query
        else None,
    )
    result = asyncio.run(
        tool.handler(
            {"query": "forced", "top_k": 3},
            None,
        )
    )
    assert result["knowledge_status"] == "no_match"
    assert result["fault_injected"] is True
