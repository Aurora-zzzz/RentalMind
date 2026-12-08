from __future__ import annotations

import asyncio

from rentalmind.domain.rental.decision import (
    DecisionStoreError,
    InMemoryListingDecisionStore,
)
from rentalmind.domain.rental.in_memory import InMemoryListingRepository
from rentalmind.domain.rental.models import ListingRecommendationRequest
from rentalmind.domain.rental.models import RentalListing
from rentalmind.domain.rental.recommendation import RentalListingRecommendationService


def test_recommendation_filters_scores_and_assigns_stable_aliases() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingRecommendationService(repository)

    result = asyncio.run(
        service.recommend(
            ListingRecommendationRequest(
                city="上海",
                district="浦东",
                budget_max=6000,
                bedrooms=2,
                preferences=("采光",),
            )
        )
    )

    assert result.candidate_count == 1
    assert result.recommendations[0].alias == "A"
    assert result.recommendations[0].rank == 1
    assert result.recommendations[0].listing.listing_id == "sh-pudong-001"
    assert result.recommendations[0].score["unavailable_dimensions"]
    assert result.recommendations[0].listing.demo_only is True


def test_recommendation_normalizes_user_facing_aliases_before_filtering() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingRecommendationService(repository)

    request = ListingRecommendationRequest.from_arguments(
        {
            "city": "上海",
            "district": "浦东新区",
            "budget_max": 6000,
            "bedrooms": 2,
            "rent_type": "整租",
            "recommendation_limit": 3,
        }
    )
    result = asyncio.run(service.recommend(request))

    assert request.district == "浦东"
    assert request.rent_type == "whole"
    assert result.candidate_count == 1
    assert result.recommendations[0].listing.listing_id == "sh-pudong-001"


def test_recommendation_excludes_current_case_ids_without_changing_source_data() -> None:
    repository = InMemoryListingRepository.from_json("data/demo/listings.json")
    service = RentalListingRecommendationService(repository)

    result = asyncio.run(
        service.recommend(
            ListingRecommendationRequest(city="上海", bedrooms=2),
            excluded_listing_ids=("sh-pudong-001",),
        )
    )

    assert result.recommendations[0].listing.listing_id == "sh-pudong-002"
    assert result.excluded[0].listing.listing_id == "sh-pudong-001"


def test_decision_store_resolves_alias_only_in_current_session() -> None:
    store = InMemoryListingDecisionStore()
    asyncio.run(
        store.save_candidates(
            "user-1",
            "session-1",
            [{"alias": "A", "listing_id": "listing-1", "title": "A"}],
        )
    )
    state = asyncio.run(
        store.save_decision("user-1", "session-1", "A", "select", "预算合适")
    )

    assert state.selected == {"listing_id": "listing-1", "reason": "预算合适"}
    assert asyncio.run(store.get_context("user-2", "session-1")).last_candidates == ()


def test_listing_model_normalizes_legacy_rentalmind_field_names() -> None:
    listing = RentalListing.from_dict(
        {
            "listing_id": "legacy-1",
            "title": "legacy",
            "city": "上海",
            "district": "浦东",
            "rent_monthly": 5000,
            "area_m2": 60,
            "bedrooms": 1,
            "rent_type": "whole",
            "source_type": "demo_fixture",
            "is_live": False,
            "demo_only": True,
        }
    )

    assert listing.monthly_rent == 5000
    assert listing.area_sqm == 60
    assert listing.rent_type == "whole"


def test_decision_store_rejects_unknown_alias_without_guessing() -> None:
    store = InMemoryListingDecisionStore()
    asyncio.run(
        store.save_candidates(
            "user-1",
            "session-1",
            [{"alias": "A", "listing_id": "listing-1"}],
        )
    )

    try:
        asyncio.run(store.save_decision("user-1", "session-1", "B", "select"))
    except DecisionStoreError as exc:
        assert str(exc) == "listing_context_missing_or_reference_unknown"
    else:
        raise AssertionError("unknown alias must not be selected")
