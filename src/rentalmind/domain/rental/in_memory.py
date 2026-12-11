"""Deterministic demo repository used before a database or external API."""

from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Iterable, Sequence

from .models import ListingSearchRequest, RentalListing


class InMemoryListingRepository:
    def __init__(self, listings: Iterable[RentalListing]) -> None:
        self._listings = tuple(listings)

    @classmethod
    def from_json(cls, path: str | Path) -> "InMemoryListingRepository":
        values = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(values, dict):
            values = values.get("listings")
        if not isinstance(values, list):
            raise ValueError("listing fixture must be an array or contain a listings array")
        return cls(RentalListing.from_dict(item) for item in values)

    async def search(self, request: ListingSearchRequest) -> Sequence[RentalListing]:
        return tuple(listing for listing in self._listings if _matches(listing, request))


def _matches(listing: RentalListing, request: ListingSearchRequest) -> bool:
    if request.listing_ids and listing.listing_id not in set(request.listing_ids):
        return False
    if request.city and (listing.city or "").casefold() != request.city.casefold():
        return False
    if request.district and listing.district.casefold() != request.district.casefold():
        return False
    if request.min_rent is not None and (listing.monthly_rent is None or listing.monthly_rent < request.min_rent):
        return False
    if request.max_rent is not None and (listing.monthly_rent is None or listing.monthly_rent > request.max_rent):
        return False
    if request.rent_type and listing.rent_type != request.rent_type:
        return False
    if request.bedrooms is not None and listing.bedrooms != request.bedrooms:
        return False
    if request.area_min is not None and (listing.area_sqm is None or listing.area_sqm < request.area_min):
        return False
    if request.area_max is not None and (listing.area_sqm is None or listing.area_sqm > request.area_max):
        return False
    if request.near_metro:
        needle = request.near_metro.casefold()
        if not any(needle in value.casefold() for value in (*listing.metro_stations, *listing.tags)):
            return False
    requested_tags = {tag.casefold() for tag in request.tags}
    listing_tags = {tag.casefold() for tag in listing.tags}
    return requested_tags.issubset(listing_tags)
