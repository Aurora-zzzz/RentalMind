"""Import the old RentalMindAgent evaluation catalog as data only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .models import Scenario


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CATALOG = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
SUPPLEMENTAL_CATALOG = PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json"

# The names on the left belong to RentalMindAgent.  The names on the right are
# the only names exposed by RentalMindAgentPy's current Tool Registry.
LEGACY_TOOL_NAME_MAP: dict[str, str] = {
    "recommend_listings": "recommend_rental_listings",
    "save_listing_decision": "save_rental_listing_decision",
    "review_contract": "review_rental_contract",
    "check_listing_risk": "check_rental_listing_risk",
    "search_web": "search_public_evidence",
}


def normalize_legacy_scenario(value: Mapping[str, Any]) -> Scenario:
    data = dict(value)
    legacy_expected_tools = [str(item) for item in data.get("expected_tools", ()) or ()]
    mapped_tools = [
        LEGACY_TOOL_NAME_MAP.get(str(item), str(item))
        for item in legacy_expected_tools
    ]
    assertions = [str(item) for item in data.get("assertions", ()) or ()]
    # The old handoff was represented by an Agent action trace.  The current
    # Runtime expresses the same boundary as two explicit capabilities.
    if "handoff_chain" in assertions or "evidence_association_guard" in assertions:
        mapped_tools = ["search_public_evidence", "build_listing_verification_report"]
    if str(data.get("id") or "") == "S03_alias_to_listing_id":
        # The current Runtime deliberately refuses to invent A/B/C identities
        # when no recommendation batch exists.  The old evaluator assumed an
        # implicit fixture candidate set, so resolve this case to the explicit
        # context-read + clarification contract instead of hiding the boundary.
        mapped_tools = ["get_rental_listing_context"]
        assertions = [
            item
            for item in assertions
            if item not in {"stable_listing_ids", "alias_mapping"}
        ]
        assertions.append("missing_listing_context")
    if str(data.get("id") or "") == "S04_exclude_listing":
        mapped_tools = ["recommend_rental_listings", "save_rental_listing_decision", "recommend_rental_listings"]
    # Contract comparison scenarios now carry an explicit user-provided
    # listing snapshot through ``review_rental_contract``.  Do not force a
    # synthetic recommendation Run before a standalone contract request; the
    # current Tool keeps the listing and contract sources separate.
    if str(data.get("id") or "") == "S16_timeout_degradation":
        # S16 injects a timeout into the evidence provider before a successful
        # recommendation is available.  The current Runtime therefore has a
        # single attempted capability in this scenario; requiring a synthetic
        # recommendation would make the contract describe a different task.
        mapped_tools = ["search_public_evidence"]
        # This scenario has no successful deterministic result before the
        # injected timeout, so the historical ``deterministic_result_retained``
        # assertion was not applicable.  Verify the actual degradation
        # contract instead: timeout is classified and unknown is not claimed
        # safe.
        assertions = [
            item for item in assertions if item != "deterministic_result_retained"
        ]
        if "unknown_not_safe" not in assertions:
            assertions.append("unknown_not_safe")
    data["expected_tools"] = mapped_tools
    data["assertions"] = assertions
    data["legacy_expected_tools"] = legacy_expected_tools
    # Resolve the historical exact trajectory into the G1 contract shape.
    # Keep the exact sequence in ``expected_tools`` for backwards comparison,
    # while allowing the current Runtime's explicit read-only context lookup
    # and the bounded evidence-report handoff used by failure scenarios.
    required_tools = list(dict.fromkeys(mapped_tools))
    optional_tools = ["get_rental_listing_context"] if required_tools else []
    if str(data.get("id") or "") in {"S09_search_failure_partial", "S16_timeout_degradation"}:
        optional_tools.append("build_listing_verification_report")
    # Supplemental catalogs may provide a deliberate execution contract (for
    # example, the G8 normal/injection pair permits an extra read-only
    # checklist call).  Preserve that contract instead of replacing it with
    # the legacy migration defaults.
    supplied_contract = data.get("execution_contract")
    if isinstance(supplied_contract, Mapping):
        supplied_required = supplied_contract.get("required_tools")
        if isinstance(supplied_required, (list, tuple)):
            required_tools = [str(item) for item in supplied_required if str(item).strip()]
        supplied_optional = supplied_contract.get("allowed_optional_tools")
        if isinstance(supplied_optional, (list, tuple)):
            optional_tools.extend(str(item) for item in supplied_optional if str(item).strip())
        supplied_forbidden = supplied_contract.get("forbidden_tools")
        if isinstance(supplied_forbidden, (list, tuple)):
            forbidden_tools = [str(item) for item in supplied_forbidden if str(item).strip()]
        else:
            forbidden_tools = []
        supplied_ordering = supplied_contract.get("ordering_constraints")
        if isinstance(supplied_ordering, (list, tuple)):
            ordering_constraints = supplied_ordering
        else:
            ordering_constraints = [
                {"before": before, "after": after}
                for before, after in zip(required_tools, required_tools[1:])
            ]
    else:
        forbidden_tools = []
        ordering_constraints = [
            {"before": before, "after": after}
            for before, after in zip(required_tools, required_tools[1:])
        ]
    fault_injection: dict[str, Any] = {}
    scenario_id = str(data.get("id") or "")
    # Failure cases must declare their injected boundary explicitly.  The
    # runners use these declarations to configure a deterministic fixture;
    # they no longer rely on the model accidentally echoing an ``Sxx`` marker
    # into a provider query.  That distinction keeps a real-model failure
    # reproducible and makes the audit report honest about what was tested.
    if scenario_id == "S09_search_failure_partial":
        fault_injection = {
            "target": "search_public_evidence",
            "mode": "return_failure",
            "error_type": "timeout",
            "provider": "eval-fixture",
        }
    elif scenario_id == "S14_rag_failure_partial":
        fault_injection = {
            "target": "search_rental_knowledge",
            "mode": "no_match",
            "match": "any",
            "provider": "eval-fixture",
        }
    elif scenario_id == "S16_timeout_degradation":
        fault_injection = {
            "target": "search_public_evidence",
            "mode": "raise_timeout",
            "error_type": "timeout",
            "provider": "eval-fixture",
        }
    data["execution_contract"] = {
        "source": "resolved-v1",
        "required_tools": required_tools,
        "allowed_optional_tools": list(dict.fromkeys(optional_tools)),
        "forbidden_tools": list(dict.fromkeys(forbidden_tools)),
        "ordering_constraints": list(ordering_constraints),
        # These values mirror the Runtime's bounded default policy. A
        # scenario may tighten them later, but every scenario exposes an
        # explicit contract instead of inheriting an invisible evaluator
        # default.
        "max_attempts": 8,
        "max_redundant_calls": 1,
        "expected_terminal_state": "completed",
        "fault_injection": fault_injection,
    }
    initial = dict(data.get("initial_state") or {})
    data["initial_state"] = {
        "user_id": initial.get("user_id", "eval-user"),
        "session_id": initial.get("session_id", initial.get("conv_id", "eval-session")),
    }
    data["mode"] = "fake"
    data["legacy_source"] = "RentalMindAgent/backend/data/eval/core_scenarios.json"
    return Scenario.from_mapping(data)


def load_legacy_scenarios(path: str | Path | None = None) -> list[Scenario]:
    source = Path(path) if path is not None else DEFAULT_CATALOG
    if not source.exists():
        raise FileNotFoundError(f"legacy evaluation catalog not found: {source}")
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("legacy evaluation catalog must be a JSON list")
    scenarios = [normalize_legacy_scenario(item) for item in raw if isinstance(item, Mapping)]
    ids = [item.scenario_id for item in scenarios]
    if not scenarios or len(ids) != len(set(ids)):
        raise ValueError("legacy evaluation scenario IDs must be non-empty and unique")
    return scenarios


def load_agent_scenarios(path: str | Path | None = None) -> list[Scenario]:
    """Load the complete current catalog: migrated core plus new scenarios.

    The original 16-case file remains immutable as migration evidence.  The
    supplemental catalog adds current Runtime cases without rewriting that
    historical source, so reports can distinguish the two sets.
    """

    base = load_legacy_scenarios()
    source = Path(path) if path is not None else SUPPLEMENTAL_CATALOG
    if source.resolve() == DEFAULT_CATALOG.resolve():
        return base
    if not source.exists():
        raise FileNotFoundError(f"supplemental evaluation catalog not found: {source}")
    raw = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("supplemental evaluation catalog must be a JSON list")
    extra = [normalize_legacy_scenario(item) for item in raw if isinstance(item, Mapping)]
    scenarios = base + extra
    ids = [item.scenario_id for item in scenarios]
    if len(ids) != len(set(ids)):
        raise ValueError("agent evaluation scenario IDs must be non-empty and unique")
    return scenarios


def write_migrated_catalog(
    destination: str | Path,
    *,
    source: str | Path | None = None,
) -> Path:
    """Write the normalized catalog for inspection and review.

    This is deliberately a data conversion utility; it never imports or
    executes the old evaluator.
    """

    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(
            [item.to_dict() for item in load_legacy_scenarios(source)],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return target


__all__ = [
    "DEFAULT_CATALOG",
    "SUPPLEMENTAL_CATALOG",
    "LEGACY_TOOL_NAME_MAP",
    "load_agent_scenarios",
    "load_legacy_scenarios",
    "normalize_legacy_scenario",
    "write_migrated_catalog",
]
