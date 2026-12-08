from __future__ import annotations

import asyncio

from rentalmind.understanding.domain_understanding import RentalDomainRequestUnderstanding


def test_domain_understanding_names_phase8b_business_intents() -> None:
    result = asyncio.run(
        RentalDomainRequestUnderstanding().understand(
            user_message="检查这个房源风险，并生成看房清单，然后审查合同",
            session_id="phase8b-understanding",
        )
    )

    assert [intent.type for intent in result.intents] == [
        "listing_risk",
        "viewing_checklist",
        "contract_review",
    ]
