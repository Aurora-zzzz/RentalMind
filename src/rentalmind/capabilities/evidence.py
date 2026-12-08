"""Public-evidence Tools with an injectable provider boundary."""

from __future__ import annotations

import inspect
from typing import Any, Protocol

from ..domain.rental.verification import ListingVerificationWorkflow
from ..tools.spec import ToolExecutionContext, ToolSpec


class PublicEvidenceProvider(Protocol):
    async def search(self, query: str, *, top_k: int) -> dict[str, Any]:
        ...


class UnavailablePublicEvidenceProvider:
    async def search(self, query: str, *, top_k: int) -> dict[str, Any]:
        return {
            "success": False,
            "provider": "unavailable",
            "query": query,
            "top_k": top_k,
            "results": [],
            "error_type": "provider_unavailable",
            "search_status": "failed",
            "upstream_success": False,
            "source_note": "当前未配置公开网页搜索 Provider。",
        }


def build_search_public_evidence_tool(
    provider: PublicEvidenceProvider | None = None,
) -> ToolSpec:
    active_provider = provider or UnavailablePublicEvidenceProvider()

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
        if top_k < 1 or top_k > 10:
            raise ValueError("top_k must be between 1 and 10")
        result = active_provider.search(query.strip(), top_k=top_k)
        if inspect.isawaitable(result):
            result = await result
        if not isinstance(result, dict):
            raise ValueError("public evidence provider returned an invalid result")
        value = dict(result)
        value.setdefault("success", False)
        value.setdefault("tool_name", "search_public_evidence")
        value.setdefault("query", query.strip())
        value.setdefault("top_k", top_k)
        value.setdefault("results", [])
        value.setdefault("search_status", "success" if value.get("success") else "failed")
        value.setdefault("listing_verified", False)
        value.setdefault(
            "source_note",
            "公开网页证据不代表房源已被平台验证、产权已确认或投诉事实已成立。",
        )
        return value

    return ToolSpec(
        name="search_public_evidence",
        version="1",
        description=(
            "Search injectable public evidence for a specified rental question. "
            "Results are evidence candidates, not a listing verification conclusion."
        ),
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "results", "search_status"]},
        tags=("rental", "evidence", "external", "read_only"),
        side_effect="external",
        timeout_seconds=10.0,
        handler=handler,
    )


def build_listing_verification_report_tool() -> ToolSpec:
    workflow = ListingVerificationWorkflow()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        listing = arguments.get("listing")
        evidence = arguments.get("evidence", [])
        if not isinstance(listing, dict):
            raise ValueError("listing must be an object")
        if not isinstance(evidence, list):
            raise ValueError("evidence must be an array")
        # A search result can carry the stable listing identity even when a
        # provider omits the redundant ``listing`` envelope in its follow-up
        # tool call.  Infer only when exactly one evidence item identifies the
        # same listing; never guess from a community name or arbitrary text.
        if not listing.get("listing_id"):
            evidence_ids = {
                str(item.get("listing_id") or "").strip()
                for item in evidence
                if isinstance(item, dict) and str(item.get("listing_id") or "").strip()
            }
            if len(evidence_ids) == 1:
                listing = {**listing, "listing_id": next(iter(evidence_ids))}
        return workflow.run(
            listing,
            evidence,
            search_status=str(arguments.get("search_status") or "success"),
            searches_performed=int(arguments.get("searches_performed", 0)),
        ).to_dict()

    return ToolSpec(
        name="build_listing_verification_report",
        version="1",
        description=(
            "Associate supplied public evidence with one listing using deterministic "
            "identity/address/source checks; it never asserts ownership or truth."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "listing": {"type": "object"},
                "evidence": {"type": "array"},
                "search_status": {"type": "string"},
                "searches_performed": {"type": "integer"},
            },
            "required": ["listing", "evidence"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "overall_status", "evidence"]},
        tags=("rental", "evidence", "verification", "deterministic"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


__all__ = [
    "PublicEvidenceProvider",
    "UnavailablePublicEvidenceProvider",
    "build_listing_verification_report_tool",
    "build_search_public_evidence_tool",
]
