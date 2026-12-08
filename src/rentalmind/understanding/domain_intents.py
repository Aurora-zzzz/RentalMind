"""Rental-domain intent vocabulary.

Intent names are domain facts, not Tool names. A later capability can satisfy
an intent without changing this vocabulary.
"""

from __future__ import annotations

from enum import StrEnum


class RentalIntentType(StrEnum):
    SEARCH_LISTINGS = "search_listings"
    COMPARE_LISTINGS = "compare_listings"
    RECOMMEND_LISTINGS = "recommend_listings"
    LISTING_RISK = "listing_risk"
    VIEWING_CHECKLIST = "viewing_checklist"
    CONTRACT_REVIEW = "contract_review"
    KNOWLEDGE_QUERY = "knowledge_query"
    LISTING_VERIFICATION = "listing_verification"
    DISPUTE_SUMMARY = "dispute_summary"
    VIEWING_REQUEST = "viewing_request"
    USER_GOAL = "user_goal"
