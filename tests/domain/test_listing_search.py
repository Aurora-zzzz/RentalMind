import asyncio

from rentalmind.app import build_application
from rentalmind.domain.rental.models import ListingSearchRequest
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.tools.spec import ToolExecutionContext


def search(**arguments):
    app = build_application(llm=ScriptedFakeLLM(), memory_mode="none", environment={"RENTALMIND_LISTINGS_PATH": ""})
    return asyncio.run(app.registry.resolve("search_listings").handler(arguments, ToolExecutionContext("run", "call")))


def test_search_filters_and_ranks_demo_listings():
    result = search(city="上海", district="浦东", max_rent=6000, bedrooms=2,
                    near_metro="地铁", tags=["近地铁"])
    assert result["total_matches"] == 1
    assert result["listings"][0]["listing_id"] == "sh-pudong-001"
    assert result["listings"][0]["match_score"] == 1


def test_search_limit_is_applied_after_deterministic_sorting():
    result = search(city="上海", bedrooms=2, limit=1)
    assert result["total_matches"] == 2
    assert len(result["listings"]) == 1
    assert result["listings"][0]["monthly_rent"] == 5600


def test_search_normalizes_common_user_facing_district_and_rent_type_aliases():
    request = ListingSearchRequest.from_arguments({"district": "浦东新区", "rent_type": "整租"})
    assert request.district == "浦东"
    assert request.rent_type == "whole"
    result = search(city="上海", district="浦东新区", max_rent=6000, bedrooms=2, rent_type="whole")
    assert result["total_matches"] == 1
    assert result["listings"][0]["listing_id"] == "sh-pudong-001"


def test_no_result_returns_only_relaxation_facts():
    result = search(city="上海", district="浦东", max_rent=1)
    assert result["total_matches"] == 0 and not result["listings"]
    assert result["relaxation_facts"]["min_available_rent_under_other_filters"] > 1
