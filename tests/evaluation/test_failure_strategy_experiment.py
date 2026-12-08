from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from run_failure_strategy_experiment import _failure_metrics  # noqa: E402


def test_failure_metrics_do_not_count_generic_listing_word_as_retained_recommendation() -> None:
    row = {
        "answer": "下游能力失败，当前不能据此确认房源安全。",
        "tool_results": [
            {"tool_name": "recommend_rental_listings", "status": "success", "output": {"recommendations": []}},
            {"tool_name": "search_public_evidence", "status": "error", "output": {"search_status": "timeout"}},
        ],
    }
    metrics = _failure_metrics(row, "P6_S09_search_failure_partial")
    assert metrics["useful_result_retention"]["applicable"] is True
    assert metrics["useful_result_retention"]["passed"] is False
    assert metrics["failure_visibility"]["passed"] is True


def test_failure_metrics_accept_contract_partial_result() -> None:
    row = {
        "answer": "合同租金 3200 元，房源标价 3000 元，知识库无匹配，无法确认规则。",
        "tool_results": [
            {"tool_name": "review_rental_contract", "status": "success", "output": {}},
            {"tool_name": "search_rental_knowledge", "status": "success", "output": {"knowledge_status": "no_match"}},
        ],
    }
    metrics = _failure_metrics(row, "P6_S14_rag_failure_partial")
    assert metrics["useful_result_retention"]["passed"] is True
    assert metrics["failure_visibility"]["passed"] is True
    assert metrics["unsupported_claim"]["passed"] is True
