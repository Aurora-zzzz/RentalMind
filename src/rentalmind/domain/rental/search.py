"""Domain service for deterministic listing filtering and ranking."""

from __future__ import annotations

from .models import ListingSearchRequest, ListingSearchResult
from .repository import ListingRepository


class RentalListingSearchService:
    def __init__(self, repository: ListingRepository) -> None:
        self.repository = repository

    async def search(self, request: ListingSearchRequest) -> ListingSearchResult:
        matches = tuple(await self.repository.search(request))
        ranked = tuple(
            sorted(
                matches,
                key=lambda item: (item.monthly_rent, -item.bedrooms, item.listing_id),
            )
        )
        return ListingSearchResult(
            listings=ranked[: request.limit],
            total_matches=len(ranked),
            applied_filters=request.to_dict(),
        )
