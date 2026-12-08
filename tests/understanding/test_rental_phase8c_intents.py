from __future__ import annotations

import asyncio

from rentalmind.understanding.domain_understanding import RentalDomainRequestUnderstanding


def test_phase8c_intents_are_mapped_to_domain_facts() -> None:
    result = asyncio.run(
        RentalDomainRequestUnderstanding().understand(
            user_message="核验房源A的公开投诉，并解释提前退租的一般规则，整理押金纠纷",
            session_id="phase8c-intents",
        )
    )

    assert [intent.type for intent in result.intents] == [
        "listing_verification",
        "knowledge_query",
        "dispute_summary",
    ]
