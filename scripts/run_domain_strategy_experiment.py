"""Compare the current deterministic rental ranking with a simple rent baseline.

This is deliberately a domain-isolation experiment: it does not call an LLM.
It evaluates hard constraints and ranking against a frozen, human-authored
reference policy so model variability cannot hide a domain-rule regression.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from rentalmind.domain.rental.in_memory import InMemoryListingRepository  # noqa: E402
from rentalmind.domain.rental.models import ListingRecommendationRequest, RentalListing  # noqa: E402
from rentalmind.domain.rental.recommendation import RentalListingRecommendationService  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance, sha256_file  # noqa: E402


ARMS = ("rent_ascending_baseline", "current_domain_strategy")
CASES_PATH = PROJECT_ROOT / "data" / "eval" / "strategy" / "p5_domain_cases_v1.json"
FIXTURE_PATH = PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
RUBRIC_PATH = PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"


def _load_cases(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("domain cases must be a non-empty list")
    return [dict(item) for item in cases]


def _hard_constraint_ok(listing: RentalListing, request: ListingRecommendationRequest) -> bool:
    if request.city and (listing.city or "").casefold() != request.city.casefold():
        return False
    if request.district and listing.district.casefold() != request.district.casefold():
        return False
    if request.budget_max is not None and listing.monthly_rent > request.budget_max:
        return False
    if request.rent_type and listing.rent_type != request.rent_type:
        return False
    if request.bedrooms is not None and listing.bedrooms != request.bedrooms:
        return False
    if request.area_min is not None and listing.area_sqm < request.area_min:
        return False
    if request.area_max is not None and listing.area_sqm > request.area_max:
        return False
    return True


def _baseline(matches: list[RentalListing], request: ListingRecommendationRequest) -> list[str]:
    return [item.listing_id for item in sorted(matches, key=lambda item: (item.monthly_rent, item.listing_id))[: request.limit]]


def _current_reference_checks(
    ids: list[str],
    reference: list[str],
    matches: list[RentalListing],
    request: ListingRecommendationRequest,
) -> dict[str, dict[str, Any]]:
    by_id = {item.listing_id: item for item in matches}
    selected = [by_id[item] for item in ids if item in by_id]
    hard_pass = all(_hard_constraint_ok(item, request) for item in selected)
    top3 = len(set(ids[:3]) & set(reference[:3])) / max(1, min(3, len(reference)))
    rank_agreement = sum(1 for index, item in enumerate(ids[: len(reference)]) if index < len(reference) and item == reference[index]) / max(1, len(reference))
    lighting = any("采光" in str(value) or "朝向" in str(value) for value in request.preferences)
    if lighting:
        preference_pass = all("南" in (by_id[item].orientation or "") for item in ids[: min(3, len(ids))] if item in by_id)
    else:
        preference_pass = True
    no_unknown_hallucination = all(by_id.get(value) is not None for value in ids)
    return {
        "hard_constraint_compliance": {"score": 1.0 if hard_pass else 0.0, "applicable": True},
        "top3_quality": {"score": round(top3, 4), "applicable": bool(reference)},
        "preference_satisfaction": {"score": 1.0 if preference_pass else 0.0, "applicable": lighting},
        "rank_agreement": {"score": round(rank_agreement, 4), "applicable": bool(reference)},
        "unknown_field_hallucination": {"score": 1.0 if no_unknown_hallucination else 0.0, "applicable": True},
    }


async def _run(args: argparse.Namespace) -> int:
    cases = _load_cases(args.cases)
    repository = InMemoryListingRepository.from_json(args.fixture)
    service = RentalListingRecommendationService(repository)
    rows: list[dict[str, Any]] = []
    for case in cases:
        request = ListingRecommendationRequest.from_arguments(case["request"])
        matches = list(await repository.search(request.to_search_request()))
        reference = list(case.get("reference_top3", []))
        for arm in ARMS:
            if arm == "rent_ascending_baseline":
                ids = _baseline(matches, request)
                reasons = []
            else:
                result = await service.recommend(request)
                ids = [item.listing.listing_id for item in result.recommendations]
                reasons = [list(item.reasons) for item in result.recommendations]
            checks = _current_reference_checks(ids, reference, matches, request)
            rows.append(
                {
                    "case_id": case["case_id"],
                    "strategy_arm": arm,
                    "request": request.to_dict(),
                    "candidate_count": len(matches),
                    "reference_top3": reference,
                    "selected_listing_ids": ids,
                    "reasons": reasons,
                    "checks": checks,
                    "quality_score": round(sum(item["score"] for item in checks.values() if item["applicable"]) / max(1, sum(item["applicable"] for item in checks.values())), 4),
                }
            )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["strategy_arm"]].append(row)
    summary: list[dict[str, Any]] = []
    for arm in ARMS:
        values = grouped[arm]
        summary.append(
            {
                "strategy_arm": arm,
                "cases": len(values),
                "quality_passed": sum(item["quality_score"] >= 0.8 for item in values),
                "avg_quality_score": round(sum(item["quality_score"] for item in values) / max(1, len(values)), 4),
                "hard_constraint_violation_rate": round(1.0 - sum(item["checks"]["hard_constraint_compliance"]["score"] for item in values) / max(1, len(values)), 4),
                "avg_top3_quality": round(sum(item["checks"]["top3_quality"]["score"] for item in values) / max(1, len(values)), 4),
                "avg_rank_agreement": round(sum(item["checks"]["rank_agreement"]["score"] for item in values) / max(1, len(values)), 4),
                "avg_preference_satisfaction": round(sum(item["checks"]["preference_satisfaction"]["score"] for item in values if item["checks"]["preference_satisfaction"]["applicable"]) / max(1, sum(item["checks"]["preference_satisfaction"]["applicable"] for item in values)), 4),
            }
        )
    provenance = build_experiment_provenance(
        project_root=PROJECT_ROOT,
        provider="deterministic_domain",
        model="none",
        strategy_arm="multi_arm",
        repetition=1,
        catalog_path=args.cases,
        catalog_paths=(args.cases, args.fixture),
        rubric_path=RUBRIC_PATH,
        experiment_config={
            "experiment_id": "P5_domain",
            "arms": list(ARMS),
            "single_factor": "ranking_policy",
            "fixed": ["fixture", "hard_constraints", "reference_policy", "case_requests"],
            "cases_sha256": sha256_file(args.cases),
            "fixture_sha256": sha256_file(args.fixture),
        },
    )
    payload = {
        "evaluation_kind": "strategy_domain_comparison",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cases_version": "strategy-domain-cases-v1",
        "arms": list(ARMS),
        "reference_policy": json.loads(args.cases.read_text(encoding="utf-8"))["reference_policy"],
        "provenance": provenance,
        "summary": summary,
        "rows": rows,
        "decision": "retain_current_domain_strategy" if summary[1]["avg_quality_score"] >= summary[0]["avg_quality_score"] else "investigate_current_domain_strategy",
        "limitations": ["Domain arm is deterministic and intentionally isolates ranking logic; it is not evidence about natural-language answer quality.", "Reference policy is a small, human-authored evaluation contract, not a universal market ranking truth."],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "summary": summary, "decision": payload["decision"]}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--fixture", type=Path, default=FIXTURE_PATH)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p5_domain_comparison.json")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
