"""Deterministic comparison of rental listing facts.

The service compares only values supplied by the caller or the current-case
candidate snapshot.  It never fetches external data and never turns missing
fields into a confident recommendation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence


class ListingComparisonError(ValueError):
    """Raised when comparison input is structurally invalid."""


@dataclass(frozen=True, slots=True)
class ComparableListing:
    name: str
    listing_id: str | None
    monthly_rent: float | None
    recurring_fee: float | None
    total_monthly_cost: float | None
    deposit: float | None
    commute_minutes: float | None
    bedrooms: int | None
    area_sqm: float | None
    missing_fields: tuple[str, ...]
    source_type: str | None = None
    is_live: bool | None = None
    demo_only: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "listing_id": self.listing_id,
            "monthly_rent": self.monthly_rent,
            "recurring_fee": self.recurring_fee,
            "total_monthly_cost": self.total_monthly_cost,
            "deposit": self.deposit,
            "commute_minutes": self.commute_minutes,
            "bedrooms": self.bedrooms,
            "area_sqm": self.area_sqm,
            "missing_fields": list(self.missing_fields),
            "source_type": self.source_type,
            "is_live": self.is_live,
            "demo_only": self.demo_only,
        }


@dataclass(frozen=True, slots=True)
class ListingComparisonResult:
    comparison: tuple[ComparableListing, ...]
    ranking: tuple[str, ...]
    criteria: tuple[str, ...]
    has_missing_fields: bool
    facts_are_user_provided: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "compare_rental_listings",
            "comparison": [item.to_dict() for item in self.comparison],
            "ranking_by_known_cost": list(self.ranking),
            "criteria": list(self.criteria),
            "recommendation": (
                "数据不完整，先补齐缺失字段，再结合用户偏好做决定。"
                if self.has_missing_fields
                else "已按已知月度成本提供保守排序，仍需现场核验房屋条件和合同。"
            ),
            "ranking_basis": (
                "total_monthly_cost asc, commute_minutes asc when available, name asc"
            ),
            "external_source_checked": False,
            "facts_are_user_provided": self.facts_are_user_provided,
            "legal_or_ownership_conclusion": False,
        }


class RentalListingComparisonService:
    """Normalize and conservatively rank two to five listing records."""

    def compare(
        self,
        listings: Sequence[Mapping[str, Any]],
        *,
        criteria: Sequence[str] = (),
        facts_are_user_provided: bool = True,
    ) -> ListingComparisonResult:
        if len(listings) < 2:
            raise ListingComparisonError("listings must contain at least two objects")
        if len(listings) > 5:
            raise ListingComparisonError("listings supports at most five objects")
        if not all(isinstance(item, Mapping) for item in listings):
            raise ListingComparisonError("each listing must be an object")
        if not all(isinstance(item, str) for item in criteria):
            raise ListingComparisonError("criteria must be an array of strings")

        rows = tuple(_normalize_listing(item, index) for index, item in enumerate(listings, start=1))
        complete = tuple(item for item in rows if item.total_monthly_cost is not None)
        ranked = sorted(
            complete,
            key=lambda item: (
                item.total_monthly_cost,
                item.commute_minutes is None,
                item.commute_minutes if item.commute_minutes is not None else float("inf"),
                item.name,
            ),
        )
        return ListingComparisonResult(
            comparison=rows,
            ranking=tuple(item.name for item in ranked),
            criteria=tuple(criteria[:8]) or (
                "total_monthly_cost",
                "deposit",
                "commute_minutes",
            ),
            has_missing_fields=any(item.missing_fields for item in rows),
            facts_are_user_provided=facts_are_user_provided,
        )


def _normalize_listing(value: Mapping[str, Any], index: int) -> ComparableListing:
    listing_id = _optional_text(value.get("listing_id") or value.get("id"))
    name = _optional_text(value.get("name") or value.get("title") or listing_id)
    name = (name or f"listing_{index}")[:80]
    monthly_rent = _number(value.get("monthly_rent", value.get("rent_monthly")))
    recurring_raw = value.get("recurring_fee")
    recurring_fee = _number(recurring_raw) if recurring_raw is not None else None
    deposit = _number(value.get("deposit"))
    commute = _number(value.get("commute_minutes"))
    area = _number(value.get("area_sqm", value.get("area_m2")))
    bedrooms = _integer(value.get("bedrooms"))
    missing: list[str] = []
    for field_name, field_value in (
        ("monthly_rent", monthly_rent),
        ("recurring_fee", recurring_fee),
        ("deposit", deposit),
        ("commute_minutes", commute),
    ):
        if field_value is None:
            missing.append(field_name)
    total_monthly_cost = (
        round(monthly_rent + (recurring_fee or 0.0), 2)
        if monthly_rent is not None
        else None
    )
    return ComparableListing(
        name=name,
        listing_id=listing_id,
        monthly_rent=monthly_rent,
        recurring_fee=recurring_fee,
        total_monthly_cost=total_monthly_cost,
        deposit=deposit,
        commute_minutes=commute,
        bedrooms=bedrooms,
        area_sqm=area,
        missing_fields=tuple(missing),
        source_type=_optional_text(value.get("source_type")),
        is_live=value.get("is_live") if isinstance(value.get("is_live"), bool) else None,
        demo_only=value.get("demo_only") if isinstance(value.get("demo_only"), bool) else None,
    )


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower().replace(",", "").replace("，", "")
    match = re.search(r"\d+(?:\.\d+)?", text)
    if match is None:
        return None
    result = float(match.group(0))
    if "万" in text:
        result *= 10000
    return result


def _integer(value: Any) -> int | None:
    number = _number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


__all__ = [
    "ComparableListing",
    "ListingComparisonError",
    "ListingComparisonResult",
    "RentalListingComparisonService",
]
