from __future__ import annotations

from rentalmind.domain.rental.comparison import RentalListingComparisonService
from rentalmind.domain.rental.contract_review import ContractReviewWorkflow
from rentalmind.domain.rental.risk import RentalListingRiskService
from rentalmind.domain.rental.viewing import RentalViewingChecklistService


def test_comparison_ranks_known_cost_and_exposes_missing_fields() -> None:
    result = RentalListingComparisonService().compare(
        [
            {"name": "A", "monthly_rent": "5000元", "recurring_fee": 300},
            {"name": "B", "monthly_rent": 4800, "commute_minutes": 30},
        ],
        criteria=("cost", "commute"),
    )

    assert result.ranking == ("B", "A")
    assert result.has_missing_fields is True
    assert "deposit" in result.comparison[0].missing_fields
    assert result.to_dict()["external_source_checked"] is False


def test_risk_screening_prioritizes_high_signal_and_keeps_boundary() -> None:
    result = RentalListingRiskService().check(
        "看房前先转账，收款人和合同主体不一致，还不提供合同。",
        listing_reference="A",
    ).to_dict()

    assert result["risk_level"] == "high"
    assert len(result["risk_signals"]) >= 2
    assert result["legal_or_ownership_conclusion"] is False
    assert result["external_source_checked"] is False


def test_viewing_checklist_adds_focus_sections_without_claiming_inspection() -> None:
    result = RentalViewingChecklistService().build(
        focus="签约和风险核验",
        property_type="合租",
        listing_reference="B",
    ).to_dict()

    categories = {item["category"] for item in result["checklist"]}
    assert {"签约前", "风险优先"}.issubset(categories)
    assert result["inspection_completed"] is False


def test_contract_review_extracts_fields_and_compares_selected_listing() -> None:
    result = ContractReviewWorkflow().run(
        "月租金5000元，押二付一。租赁期限：2026年1月1日至2026年12月31日。"
        "提前退租需提前30天通知。维修由出租方负责自然损耗。",
        listing={
            "listing_id": "listing-1",
            "monthly_rent": 5200,
            "source_type": "demo_fixture",
        },
        listing_ref="A",
    ).to_dict()

    assert result["success"] is True
    assert result["listing_resolution"] == "matched"
    assert result["contract_fields"]["rent_monthly"]["normalized_value"] == 5000.0
    assert result["listing_comparisons"][0]["status"] == "conflict"
    assert result["contract_text_persisted"] is False
    assert result["limitations"]


def test_contract_review_preserves_followup_rent_conflict_candidates() -> None:
    result = ContractReviewWorkflow().run(
        "合同里租金写了 3000 元，后面又写 3200 元。"
    ).to_dict()

    field = result["contract_fields"]["rent_monthly"]
    assert field["status"] == "ambiguous"
    assert field["normalized_value"] is None
    assert [item["normalized_value"] for item in field["candidates"]] == [3000.0, 3200.0]
    assert all(item["source_text"] for item in field["candidates"])
    assert "rent_monthly" in result["ambiguous_fields"]
