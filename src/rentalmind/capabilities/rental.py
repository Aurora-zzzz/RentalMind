"""Registry adapter for the first rental-domain Tool."""

from __future__ import annotations

from typing import Any

from ..domain.rental.decision import (
    DecisionStoreError,
    ListingDecisionStore,
    resolve_listing_reference,
)
from ..domain.rental.comparison import (
    ListingComparisonError,
    RentalListingComparisonService,
)
from ..domain.rental.contract_review import (
    ContractReviewWorkflow,
    MAX_CONTRACT_CHARS,
    contract_review_error,
)
from ..domain.rental.models import ListingRecommendationRequest, ListingSearchRequest
from ..domain.rental.recommendation import RentalListingRecommendationService
from ..domain.rental.repository import ListingRepository
from ..domain.rental.risk import RentalListingRiskService
from ..domain.rental.search import RentalListingSearchService
from ..domain.rental.viewing import RentalViewingChecklistService
from ..tools.spec import ToolExecutionContext, ToolSpec


def build_search_rental_listings_tool(repository: ListingRepository) -> ToolSpec:
    service = RentalListingSearchService(repository)

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        request = ListingSearchRequest.from_arguments(arguments)
        result = await service.search(request)
        return result.to_dict()

    return ToolSpec(
        name="search_rental_listings",
        version="1",
        description=(
            "Search available rental listings using explicit city, district, "
            "rent, bedroom, metro and tag constraints. This is read-only."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "city": {"type": "string"},
                "district": {"type": "string"},
                "max_rent": {"type": "number"},
                "bedrooms": {"type": "integer"},
                "near_metro": {"type": "string"},
                "tags": {"type": "array"},
                "rent_type": {
                    "type": "string",
                    "enum": ["whole", "shared", "整租", "合租"],
                    "description": "整租/whole 或合租/shared",
                },
                "area_min": {"type": "number"},
                "area_max": {"type": "number"},
                "listing_ids": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer"},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["listings", "total_matches", "applied_filters"],
        },
        tags=("rental", "search", "read_only"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_recommend_rental_listings_tool(
    repository: ListingRepository,
    decision_store: ListingDecisionStore,
) -> ToolSpec:
    """Build the deterministic recommendation entry point.

    The handler only adapts the Tool boundary.  Filtering, scoring and
    explanation remain in the domain service, while current-case persistence
    remains in the dedicated decision store.
    """

    service = RentalListingRecommendationService(repository)

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        request = ListingRecommendationRequest.from_arguments(arguments)
        current = await decision_store.get_context(context.user_id, context.session_id)
        excluded_ids = [
            str(item.get("listing_id"))
            for item in current.excluded
            if item.get("listing_id")
        ]
        result = await service.recommend(
            request,
            excluded_listing_ids=excluded_ids,
        )
        await decision_store.save_candidates(
            context.user_id,
            context.session_id,
            [item.to_snapshot() for item in result.recommendations],
        )
        return result.to_dict()

    return ToolSpec(
        name="recommend_rental_listings",
        version="1",
        description=(
            "Recommend fixed demo rental candidates after hard filtering and "
            "deterministic scoring. Returns reasons, trade-offs, missing fields "
            "and stable A/B/C references; it is not live inventory. "
            "Pass constraints such as budget_max, city, rent_type, bedrooms "
            "or preferences. Do not pass search result objects or a listings "
            "field; listings belongs to compare_rental_listings."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "budget_max": {"type": "number"},
                "max_budget": {
                    "type": "number",
                    "description": "Deprecated alias for budget_max; normalized by the Tool boundary.",
                },
                "city": {"type": "string"},
                "rent_type": {
                    "type": "string",
                    "enum": ["whole", "shared", "整租", "合租"],
                    "description": "整租/whole 或合租/shared",
                },
                "district": {"type": "string"},
                "bedrooms": {"type": "integer"},
                "area_min": {"type": "number"},
                "area_max": {"type": "number"},
                "listing_ids": {"type": "array", "items": {"type": "string"}},
                "candidate_listing_ids": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
                "preferences": {
                    "anyOf": [{"type": "array"}, {"type": "string"}],
                    "description": "A list or one scalar preference; scalar values are normalized to a list.",
                },
                "orientation": {
                    "type": "string",
                    "description": "Optional orientation/lighting preference; normalized into preferences.",
                },
                "query": {
                    "type": "object",
                    "description": "Optional nested recommendation constraints; never a list of listing objects.",
                    "properties": {
                        "budget_max": {"type": "number"},
                        "city": {"type": "string"},
                        "rent_type": {"type": "string"},
                        "district": {"type": "string"},
                        "bedrooms": {"type": "integer"},
                        "area_min": {"type": "number"},
                        "area_max": {"type": "number"},
                        "listing_ids": {"type": "array", "items": {"type": "string"}},
                        "candidate_listing_ids": {"type": "array", "items": {"type": "string"}},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "preferences": {"type": "array", "items": {"type": "string"}},
                        "recommendation_limit": {"type": "integer"},
                        "limit": {"type": "integer"},
                    },
                    "additionalProperties": False,
                },
                "raw_arguments": {
                    "type": "object",
                    "description": "Optional normalized constraint object; never a search result payload.",
                    "properties": {
                        "budget_max": {"type": "number"},
                        "city": {"type": "string"},
                        "rent_type": {"type": "string"},
                        "district": {"type": "string"},
                        "bedrooms": {"type": "integer"},
                        "area_min": {"type": "number"},
                        "area_max": {"type": "number"},
                        "listing_ids": {"type": "array", "items": {"type": "string"}},
                        "candidate_listing_ids": {"type": "array", "items": {"type": "string"}},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "preferences": {"type": "array", "items": {"type": "string"}},
                        "recommendation_limit": {"type": "integer"},
                        "limit": {"type": "integer"},
                    },
                    "additionalProperties": False,
                },
                "recommendation_limit": {"type": "integer"},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": [
                "success",
                "recommendations",
                "candidate_count",
                "data_disclaimer",
            ],
        },
        tags=("rental", "recommendation", "read_only", "deterministic"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_save_rental_listing_decision_tool(
    decision_store: ListingDecisionStore,
) -> ToolSpec:
    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        action = str(arguments.get("action") or "").strip().lower()
        listing_ref = arguments.get("listing_ref")
        reason = str(arguments.get("reason") or "").strip()
        try:
            current = await decision_store.get_context(
                context.user_id,
                context.session_id,
            )
            state = await decision_store.save_decision(
                context.user_id,
                context.session_id,
                str(listing_ref) if listing_ref is not None else None,
                action,
                reason,
            )
            listing_id = None
            if listing_ref is not None and action != "clear_selection":
                listing_id = resolve_listing_reference(current, str(listing_ref))["listing_id"]
        except DecisionStoreError as exc:
            return {
                "success": False,
                "tool_name": "save_rental_listing_decision",
                "decision_saved": False,
                "error_type": str(exc),
                "error": str(exc),
            }
        return {
            "success": True,
            "tool_name": "save_rental_listing_decision",
            "decision_saved": True,
            "action": action,
            "listing_ref": listing_ref,
            "listing_id": listing_id,
            "refresh_recommendations": action in {"exclude", "undo_exclude", "favorite", "remove_favorite", "select"},
            "decision_state": state.to_dict(),
        }

    return ToolSpec(
        name="save_rental_listing_decision",
        version="1",
        description=(
            "Save an explicit favorite, exclusion or selection for a listing "
            "in the current user session. A/B/C resolves only against the last "
            "recommendation result."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "listing_ref": {"type": "string"},
                "action": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "decision_saved"]},
        tags=("rental", "decision", "write", "session_state"),
        side_effect="write",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_get_rental_listing_context_tool(
    decision_store: ListingDecisionStore,
) -> ToolSpec:
    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del arguments
        state = await decision_store.get_context(context.user_id, context.session_id)
        if not state.last_candidates:
            return {
                "success": False,
                "tool_name": "get_rental_listing_context",
                "error_type": "listing_context_missing",
                "error": "当前会话没有上一轮推荐候选，不能解析 A/B/C。",
                "decision_state": state.to_dict(),
            }
        return {
            "success": True,
            "tool_name": "get_rental_listing_context",
            "decision_state": state.to_dict(),
            "data_disclaimer": "候选为当前会话的固定演示数据，不代表实时库存。",
        }

    return ToolSpec(
        name="get_rental_listing_context",
        version="1",
        description=(
            "Read current-session recommendation candidates and explicit listing "
            "decisions only when resolving an explicit A/B/C or previous-result "
            "reference. Never use this as the initial search/recommendation tool, "
            "and never use it to replace contract review or general knowledge. "
            "It never searches external sources."
        ),
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "decision_state"]},
        tags=("rental", "decision", "read", "session_state"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_compare_rental_listings_tool(
    decision_store: ListingDecisionStore,
) -> ToolSpec:
    service = RentalListingComparisonService()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        refs = arguments.get("listing_refs")
        structured = arguments.get("listings")
        if refs is not None and structured is not None:
            raise ValueError("provide listing_refs or listings, not both")
        facts_are_user_provided = structured is not None
        if refs is not None:
            if isinstance(refs, (str, bytes)) or not isinstance(refs, list):
                raise ValueError("listing_refs must be an array of strings")
            if not all(isinstance(item, str) and item.strip() for item in refs):
                raise ValueError("listing_refs must be an array of non-empty strings")
            state = await decision_store.get_context(
                context.user_id,
                context.session_id,
            )
            try:
                listings = [resolve_listing_reference(state, item) for item in refs]
            except DecisionStoreError as exc:
                return {
                    "success": False,
                    "tool_name": "compare_rental_listings",
                    "error_type": str(exc),
                    "error": str(exc),
                    "comparison": [],
                    "ranking_by_known_cost": [],
                }
            facts_are_user_provided = False
        else:
            listings = structured
        if listings is None:
            raise ValueError("provide listing_refs or listings")
        try:
            result = service.compare(
                listings,
                criteria=arguments.get("criteria", ()),
                facts_are_user_provided=facts_are_user_provided,
            )
        except ListingComparisonError as exc:
            raise ValueError(str(exc)) from exc
        return result.to_dict()

    return ToolSpec(
        name="compare_rental_listings",
        version="1",
        description=(
            "Compare two to five structured listings or current-session A/B/C "
            "references. Returns known-cost ranking and explicit missing fields; "
            "it does not fetch external data or make a legal decision."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "listing_refs": {"type": "array"},
                "listings": {"type": "array"},
                "criteria": {"type": "array"},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["success", "comparison", "ranking_by_known_cost"],
        },
        tags=("rental", "comparison", "read_only", "deterministic"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_check_rental_listing_risk_tool() -> ToolSpec:
    service = RentalListingRiskService()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        return service.check(
            arguments["listing_text"],
            listing_reference=arguments.get("listing_reference"),
        ).to_dict()

    return ToolSpec(
        name="check_rental_listing_risk",
        version="1",
        description=(
            "Screen user-provided listing text for explicit payment, identity, "
            "contract and information-consistency risk signals. No web lookup, "
            "ownership conclusion or legal conclusion is performed."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "listing_text": {"type": "string"},
                "listing_reference": {"type": "string"},
            },
            "required": ["listing_text"],
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["success", "risk_level", "risk_signals"],
        },
        tags=("rental", "risk", "read_only", "deterministic"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_rental_viewing_checklist_tool() -> ToolSpec:
    service = RentalViewingChecklistService()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        del context
        return service.build(
            focus=arguments.get("focus", "通用"),
            property_type=arguments.get("property_type", "普通住宅"),
            listing_reference=arguments.get("listing_reference"),
        ).to_dict()

    return ToolSpec(
        name="build_rental_viewing_checklist",
        version="1",
        description=(
            "Build an evidence-oriented viewing checklist by focus. It is a "
            "planning aid and never claims the property was inspected."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "focus": {"type": "string"},
                "property_type": {"type": "string"},
                "listing_reference": {"type": "string"},
            },
            "additionalProperties": False,
        },
        output_schema={"type": "object", "required": ["success", "checklist"]},
        tags=("rental", "viewing", "read_only", "deterministic"),
        side_effect="none",
        timeout_seconds=2.0,
        handler=handler,
    )


def build_review_rental_contract_tool(
    decision_store: ListingDecisionStore,
) -> ToolSpec:
    workflow = ContractReviewWorkflow()

    async def handler(
        arguments: dict[str, Any],
        context: ToolExecutionContext,
    ) -> dict[str, Any]:
        contract_text = arguments.get("contract_text")
        if not isinstance(contract_text, str) or not contract_text.strip():
            raise ValueError("contract_text must be a non-empty string")
        if len(contract_text) > MAX_CONTRACT_CHARS:
            return contract_review_error(
                "contract_too_long",
                f"合同文本超过 {MAX_CONTRACT_CHARS} 个字符，请分段提交；未静默截断。",
                listing_ref=arguments.get("listing_ref"),
            )

        explicit_ref = str(arguments.get("listing_ref") or "").strip() or None
        listing: dict[str, Any] | None = None
        state = await decision_store.get_context(context.user_id, context.session_id)
        inline_snapshot = arguments.get("listing_snapshot")
        if isinstance(inline_snapshot, dict):
            inline_id = str(inline_snapshot.get("listing_id") or explicit_ref or "").strip()
            inline_rent = inline_snapshot.get("monthly_rent", inline_snapshot.get("rent_monthly"))
            if inline_id and isinstance(inline_rent, (int, float)) and not isinstance(inline_rent, bool):
                listing = {
                    **inline_snapshot,
                    "listing_id": inline_id,
                    "monthly_rent": float(inline_rent),
                    "source_type": str(inline_snapshot.get("source_type") or "user_provided_fact"),
                }
        if explicit_ref:
            if listing is None:
                try:
                    listing = resolve_listing_reference(state, explicit_ref)
                except DecisionStoreError as exc:
                    return contract_review_error(
                        "listing_reference_unknown",
                        f"无法将房源引用 {explicit_ref} 解析为当前会话候选；未回退到其他房源。",
                        listing_ref=explicit_ref,
                    )
        else:
            selected_id = str((state.selected or {}).get("listing_id") or "")
            if selected_id:
                listing = next(
                    (
                        dict(item)
                        for item in state.last_candidates
                        if str(item.get("listing_id") or "") == selected_id
                    ),
                    None,
                )

        return workflow.run(
            contract_text,
            listing=listing,
            listing_ref=explicit_ref or (
                str((listing or {}).get("alias") or "") or None
            ),
        ).to_dict()

    return ToolSpec(
        name="review_rental_contract",
        version="1",
        description=(
            "Review user-provided plain-text rental contract clauses and, when "
            "available, compare monthly rent with a current-session listing. "
            "This is a bounded deterministic Workflow exposed through one Tool; "
            "it does not persist contract text or provide legal advice."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "contract_text": {"type": "string"},
                "listing_ref": {"type": "string"},
                "listing_snapshot": {
                    "type": "object",
                    "description": "Only when the user explicitly provides a listing price; include listing_id and monthly_rent.",
                    "properties": {
                        "listing_id": {"type": "string"},
                        "monthly_rent": {"type": "number"},
                        "source_type": {"type": "string"},
                    },
                    "required": ["listing_id", "monthly_rent"],
                    "additionalProperties": False,
                },
            },
            "required": ["contract_text"],
            "additionalProperties": False,
        },
        output_schema={
            "anyOf": [
                {
                    "type": "object",
                    "required": ["success", "contract_fields", "clause_findings"],
                },
                {
                    "type": "object",
                    "required": ["success", "error_type", "error"],
                },
            ],
        },
        tags=("rental", "contract", "workflow", "deterministic"),
        side_effect="read",
        timeout_seconds=2.0,
        handler=handler,
    )
