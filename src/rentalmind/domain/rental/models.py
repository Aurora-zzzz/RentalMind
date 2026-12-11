"""Provider-neutral models for the first RentalMind business slice."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RentalListing:
    listing_id: str
    title: str
    city: str | None
    district: str
    monthly_rent: float | None
    bedrooms: int | None
    area_sqm: float | None
    notes: str | None = None
    source_note: str | None = None
    metro_stations: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    rent_type: str | None = None
    orientation: str | None = None
    community: str | None = None
    address: str | None = None
    source_type: str = "demo_fixture"
    is_live: bool = False
    demo_only: bool = True

    def __post_init__(self) -> None:
        if not self.listing_id.strip():
            raise ValueError("listing_id must not be empty")
        if not self.title.strip():
            raise ValueError("listing title and district must not be empty")
        if self.city is not None and not self.city.strip():
            raise ValueError("city must not be empty when provided")
        if self.monthly_rent is not None and self.monthly_rent <= 0:
            raise ValueError("monthly_rent must be positive")
        if self.bedrooms is not None and self.bedrooms < 0:
            raise ValueError("bedrooms must not be negative")
        if self.area_sqm is not None and self.area_sqm <= 0:
            raise ValueError("area_sqm must be positive")
        if not self.source_type.strip():
            raise ValueError("source_type must not be empty")
        if not isinstance(self.is_live, bool) or not isinstance(self.demo_only, bool):
            raise ValueError("is_live and demo_only must be booleans")
        if self.is_live and self.demo_only:
            raise ValueError("a live listing cannot be demo_only")

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "RentalListing":
        metro_stations = value.get("metro_stations", ())
        tags = value.get("tags", ())
        if isinstance(metro_stations, (str, bytes)) or not isinstance(metro_stations, (list, tuple)):
            raise ValueError("metro_stations must be an array")
        if isinstance(tags, (str, bytes)) or not isinstance(tags, (list, tuple)):
            raise ValueError("tags must be an array")
        source_type = str(value.get("source_type", "demo_fixture")).strip()
        is_live = value.get("is_live", False)
        demo_only = value.get("demo_only", not bool(is_live))
        if not isinstance(is_live, bool) or not isinstance(demo_only, bool):
            raise ValueError("is_live and demo_only must be booleans")
        return cls(
            listing_id=str(value.get("listing_id", "")),
            title=str(value.get("title", "")),
            city=_optional_text(value.get("city")),
            district=str(value.get("district", "")),
            # ``rent_monthly`` and ``area_m2`` are accepted only at this
            # boundary so old RentalMind fixtures can be normalized once.
            monthly_rent=_optional_number(value.get("monthly_rent", value.get("rent_monthly")), "monthly_rent"),
            bedrooms=_optional_int(value.get("bedrooms"), "bedrooms"),
            area_sqm=_optional_number(value.get("area_sqm", value.get("area_m2")), "area_sqm"),
            notes=_optional_text(value.get("notes")),
            source_note=_optional_text(value.get("source_note")),
            metro_stations=tuple(str(item) for item in metro_stations),
            tags=tuple(str(item) for item in tags),
            rent_type=_normalize_rent_type(value.get("rent_type")),
            orientation=_optional_text(value.get("orientation")),
            community=_optional_text(value.get("community")),
            address=_optional_text(value.get("address")),
            source_type=source_type,
            is_live=is_live,
            demo_only=demo_only,
        )

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        return {**row, "metro_stations": list(self.metro_stations), "tags": list(self.tags)}


@dataclass(frozen=True, slots=True)
class ListingSearchRequest:
    """Validated search constraints passed from a Tool to the domain service."""

    city: str | None = None
    district: str | None = None
    min_rent: float | None = None
    max_rent: float | None = None
    bedrooms: int | None = None
    near_metro: str | None = None
    tags: tuple[str, ...] = ()
    rent_type: str | None = None
    area_min: float | None = None
    area_max: float | None = None
    listing_ids: tuple[str, ...] = ()
    limit: int = 5

    def __post_init__(self) -> None:
        if self.max_rent is not None and self.max_rent <= 0:
            raise ValueError("max_rent must be positive")
        if self.bedrooms is not None and self.bedrooms < 0:
            raise ValueError("bedrooms must not be negative")
        if self.area_min is not None and self.area_min <= 0:
            raise ValueError("area_min must be positive")
        if self.area_max is not None and self.area_max <= 0:
            raise ValueError("area_max must be positive")
        if (
            self.area_min is not None
            and self.area_max is not None
            and self.area_min > self.area_max
        ):
            raise ValueError("area_min must not exceed area_max")
        if self.limit <= 0 or self.limit > 20:
            raise ValueError("limit must be between 1 and 20")

    @classmethod
    def from_arguments(cls, arguments: Mapping[str, Any]) -> "ListingSearchRequest":
        raw_tags = arguments.get("tags", ())
        if isinstance(raw_tags, (str, bytes)) or not isinstance(raw_tags, (list, tuple)):
            raise ValueError("tags must be an array of strings")
        if not all(isinstance(item, str) for item in raw_tags):
            raise ValueError("tags must be an array of strings")
        return cls(
            city=_optional_text(arguments.get("city")),
            district=_normalize_district(arguments.get("district")),
            min_rent=_optional_number(arguments.get("min_rent"), "min_rent"),
            max_rent=_optional_number(arguments.get("max_rent"), "max_rent"),
            bedrooms=_optional_int(arguments.get("bedrooms"), "bedrooms"),
            near_metro=_optional_text(arguments.get("near_metro")),
            tags=tuple(item.strip() for item in raw_tags if item.strip()),
            rent_type=_normalize_rent_type(arguments.get("rent_type")),
            area_min=_optional_number(arguments.get("area_min"), "area_min"),
            area_max=_optional_number(arguments.get("area_max"), "area_max"),
            listing_ids=_string_tuple(arguments.get("listing_ids", ())),
            limit=int(arguments.get("limit", 5)),
        )

    def to_dict(self) -> dict[str, Any]:
        row = asdict(self)
        return {key: list(value) if isinstance(value, tuple) else value
                for key, value in row.items() if value not in (None, (), [])}


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("text search filters must be strings")
    text = value.strip()
    return text or None


def _normalize_district(value: object) -> str | None:
    """Normalize common Chinese district aliases at the Tool boundary."""

    text = _optional_text(value)
    if text is None:
        return None
    if text.endswith("新区") and len(text) > 2:
        return text[:-2]
    if text.endswith("区") and len(text) > 1:
        return text[:-1]
    return text


def _normalize_rent_type(value: object) -> str | None:
    """Map user-facing Chinese labels to the fixture's canonical values."""

    text = _optional_text(value)
    if text is None:
        return None
    return {
        "整租": "whole",
        "整租房": "whole",
        "whole": "whole",
        "合租": "shared",
        "合租房": "shared",
        "shared": "shared",
    }.get(text.casefold(), text)


def _optional_int(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    return value


def _string_tuple(value: object) -> tuple[str, ...]:
    if value in (None, ""):
        return ()
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError("listing_ids must be an array of strings")
    if not all(isinstance(item, str) for item in value):
        raise ValueError("listing_ids must be an array of strings")
    return tuple(item.strip() for item in value if item.strip())


def _optional_number(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{field_name} must be a number")
    return float(value)
