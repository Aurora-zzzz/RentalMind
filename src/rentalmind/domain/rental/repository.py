"""Repository boundary for rental listing sources."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .models import ListingSearchRequest, RentalListing


class ListingRepository(Protocol):
    async def search(self, request: ListingSearchRequest) -> Sequence[RentalListing]:
        """Return normalized listings matching the request constraints."""
