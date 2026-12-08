from __future__ import annotations

import asyncio

from rentalmind.domain.rental.in_memory import InMemoryListingRepository
from rentalmind.domain.rental.models import ListingSearchRequest
from rentalmind.domain.rental.search import RentalListingSearchService


def test_search_filters_and_ranks_demo_listings() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingSearchService(repository)

    result = asyncio.run(
        service.search(
            ListingSearchRequest(
                city="上海",
                district="浦东",
                max_rent=6000,
                bedrooms=2,
                near_metro="地铁",
                tags=("近地铁",),
            )
        )
    )

    assert result.total_matches == 1
    assert result.listings[0].listing_id == "sh-pudong-001"
    assert result.applied_filters["max_rent"] == 6000


def test_search_limit_is_applied_after_deterministic_sorting() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingSearchService(repository)

    result = asyncio.run(
        service.search(ListingSearchRequest(city="上海", bedrooms=2, limit=1))
    )

    assert result.total_matches == 2
    assert len(result.listings) == 1
    assert result.listings[0].monthly_rent == 5600


def test_search_normalizes_common_user_facing_district_and_rent_type_aliases() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingSearchService(repository)

    request = ListingSearchRequest.from_arguments(
        {
            "city": "上海",
            "district": "浦东新区",
            "max_rent": 6000,
            "bedrooms": 2,
            "rent_type": "整租",
        }
    )
    result = asyncio.run(service.search(request))

    assert request.district == "浦东"
    assert request.rent_type == "whole"
    assert result.total_matches == 1
    assert result.listings[0].listing_id == "sh-pudong-001"
