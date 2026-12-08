"""Deterministic rental recommendation service.

This is the phase 8A migration of RentalMind's M1 business rules.  It only
filters and ranks normalized, non-live demo records.  It never calls an LLM,
network provider, Runtime, EventLog or Memory store.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .models import ListingRecommendationRequest, RentalListing
from .repository import ListingRepository


DIMENSION_LABELS = {
    "budget_fit": "预算匹配",
    "lighting_proxy": "采光代理",
    "flexibility": "灵活性",
    "risk": "风险",
    "commute": "通勤",
}


@dataclass(frozen=True, slots=True)
class RecommendationCandidate:
    listing: RentalListing
    score: dict[str, Any]
    reasons: tuple[str, ...] = ()
    trade_offs: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    excluded_by_decision: bool = False
    rank: int | None = None
    alias: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "listing": self.listing.to_dict(),
            "score": dict(self.score),
            "reasons": list(self.reasons),
            "trade_offs": list(self.trade_offs),
            "missing_fields": list(self.missing_fields),
            "source_type": self.listing.source_type,
            "is_live": self.listing.is_live,
            "demo_only": self.listing.demo_only,
            "excluded_by_decision": self.excluded_by_decision,
            "rank": self.rank,
            "alias": self.alias,
        }

    def to_snapshot(self) -> dict[str, Any]:
        """Return the small stable reference stored for the current case."""

        return {
            "alias": self.alias,
            "listing_id": self.listing.listing_id,
            "title": self.listing.title,
            "rank": self.rank,
            "score": self.score.get("total_score_5"),
            "monthly_rent": self.listing.monthly_rent,
            "district": self.listing.district,
            "rent_type": self.listing.rent_type,
            "orientation": self.listing.orientation,
            "source_type": self.listing.source_type,
            "is_live": self.listing.is_live,
            "demo_only": self.listing.demo_only,
            "missing_fields": list(self.missing_fields),
        }


@dataclass(frozen=True, slots=True)
class ListingRecommendationResult:
    recommendations: tuple[RecommendationCandidate, ...]
    excluded: tuple[RecommendationCandidate, ...]
    candidate_count: int
    query: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "recommend_rental_listings",
            "action": "listing_recommendation",
            "recommendations": [item.to_dict() for item in self.recommendations],
            "excluded": [item.to_dict() for item in self.excluded],
            "candidate_count": self.candidate_count,
            "recommendation_count": len(self.recommendations),
            "query": dict(self.query),
            "source_type": "demo_fixture",
            "is_live": False,
            "demo_only": True,
            "score_scale": "1-5",
            "data_disclaimer": (
                "固定演示候选，不代表当前平台实时在租房源；"
                "评分由确定性代码生成，仍需现场核验。"
            ),
        }


class RentalListingRecommendationService:
    """Search, score, rank and explain candidates deterministically."""

    def __init__(self, repository: ListingRepository) -> None:
        self.repository = repository

    async def recommend(
        self,
        request: ListingRecommendationRequest,
        *,
        excluded_listing_ids: Iterable[str] = (),
    ) -> ListingRecommendationResult:
        matches = tuple(await self.repository.search(request.to_search_request()))
        excluded_ids = {str(value).strip() for value in excluded_listing_ids if str(value).strip()}
        lighting_priority = _has_lighting_preference(request.preferences)
        candidates = [
            RecommendationCandidate(
                listing=listing,
                score=_score_listing(
                    listing,
                    budget_max=request.budget_max,
                    lighting_priority=lighting_priority,
                ),
                reasons=_reasons(
                    listing,
                    budget_max=request.budget_max,
                    lighting_priority=lighting_priority,
                ),
                trade_offs=(
                    "朝向代理评分不等于实地采光结论",
                    "没有真实通勤时间，不能据此判断通勤便利性",
                ),
                missing_fields=_missing_fields(listing),
                excluded_by_decision=listing.listing_id in excluded_ids,
            )
            for listing in matches
        ]
        candidates.sort(key=_sort_key)
        active = [item for item in candidates if not item.excluded_by_decision]
        recommendations = tuple(
            RecommendationCandidate(
                listing=item.listing,
                score=item.score,
                reasons=item.reasons,
                trade_offs=item.trade_offs,
                missing_fields=item.missing_fields,
                excluded_by_decision=False,
                rank=rank,
                alias=chr(64 + rank),
            )
            for rank, item in enumerate(active[: request.limit], start=1)
        )
        excluded = tuple(
            item for item in candidates if item.excluded_by_decision
        )
        return ListingRecommendationResult(
            recommendations=recommendations,
            excluded=excluded,
            candidate_count=len(candidates),
            query=request.to_dict(),
        )


def _score_listing(
    listing: RentalListing,
    *,
    budget_max: float | None,
    lighting_priority: bool,
) -> dict[str, Any]:
    scores: dict[str, int | None] = {
        "budget_fit": _budget_score(listing.monthly_rent, budget_max),
        "lighting_proxy": _lighting_score(listing.orientation),
        # Phase 8A has no verified contract, risk or commute source.
        "flexibility": None,
        "risk": None,
        "commute": None,
    }
    weights = {
        "budget_fit": 1,
        "lighting_proxy": 2 if lighting_priority else 1,
        "flexibility": 1,
        "risk": 1,
        "commute": 1,
    }
    usable = [(name, score) for name, score in scores.items() if score is not None]
    denominator = sum(weights[name] for name, _ in usable)
    total = (
        round(sum(float(score) * weights[name] for name, score in usable) / denominator, 2)
        if denominator
        else None
    )
    return {
        "total_score_5": total,
        "dimension_scores": scores,
        "dimension_weights": weights,
        "scored_dimensions": len(usable),
        "total_dimensions": len(scores),
        "unavailable_dimensions": [name for name, score in scores.items() if score is None],
        "formula": "Σ(score_i × weight_i) / Σ(weight_i)，不可用维度不进入分母",
    }


def _budget_score(rent: float, budget_max: float | None) -> int | None:
    if budget_max is None or budget_max <= 0 or rent < 0:
        return None
    ratio = rent / budget_max
    if ratio <= 0.70:
        return 5
    if ratio <= 0.85:
        return 4
    if ratio <= 1.00:
        return 3
    if ratio <= 1.15:
        return 2
    return 1


def _lighting_score(orientation: str | None) -> int | None:
    text = (orientation or "").strip()
    if not text:
        return None
    if "南" in text:
        return 5
    if "东" in text or "西" in text:
        return 4
    if "北" in text:
        return 2
    return None


def _has_lighting_preference(preferences: Iterable[str]) -> bool:
    markers = ("lighting", "采光", "朝向")
    return any(
        any(marker in value.casefold() for marker in markers)
        for value in preferences
    )


def _reasons(
    listing: RentalListing,
    *,
    budget_max: float | None,
    lighting_priority: bool,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if budget_max is not None and listing.monthly_rent <= budget_max:
        reasons.append("月租不超过预算上限")
    if lighting_priority:
        lighting_score = _lighting_score(listing.orientation)
        if lighting_score == 5:
            reasons.append("朝向包含南，与采光优先偏好一致")
        elif lighting_score is not None:
            reasons.append("朝向代理分已纳入采光优先排序")
        else:
            reasons.append("缺少朝向，采光代理维度不可用")
    if listing.metro_stations:
        reasons.append("提供了地铁站字段，可用于后续人工核验通勤")
    return tuple(reasons)


def _missing_fields(listing: RentalListing) -> tuple[str, ...]:
    missing: list[str] = []
    for field_name, value in (
        ("city", listing.city),
        ("orientation", listing.orientation),
        ("address", listing.address),
        ("floor", None),
        ("bathrooms", None),
        ("deposit_terms", None),
        ("commute_minutes_estimate", None),
    ):
        if value in (None, ""):
            missing.append(field_name)
    return tuple(missing)


def _sort_key(item: RecommendationCandidate) -> tuple[Any, ...]:
    total = item.score.get("total_score_5")
    return (
        -(float(total) if total is not None else -1.0),
        -int(item.score.get("scored_dimensions") or 0),
        item.listing.monthly_rent,
        item.listing.listing_id,
    )


__all__ = [
    "DIMENSION_LABELS",
    "ListingRecommendationResult",
    "RecommendationCandidate",
    "RentalListingRecommendationService",
]
