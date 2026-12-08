from __future__ import annotations

from rentalmind.evaluation.assertions import run_deterministic_checks
from rentalmind.evaluation.models import Scenario


def test_flexible_contract_allows_declared_optional_tool_and_ordering() -> None:
    scenario = Scenario.from_mapping(
        {
            "id": "contract",
            "name": "contract",
            "input": {"message": "run"},
            "execution_contract": {
                "source": "explicit-v1",
                "required_tools": ["search"],
                "allowed_optional_tools": ["report"],
                "forbidden_tools": ["delete"],
                "ordering_constraints": [{"before": "search", "after": "report"}],
                "max_attempts": 3,
                "max_redundant_calls": 1,
                "expected_terminal_state": "completed",
            },
        }
    )
    checks, _, passed = run_deterministic_checks(
        scenario,
        {
            "tool_names": ["search", "report"],
            "tool_results": [{"tool_name": "search"}, {"tool_name": "report"}],
            "status": "completed",
        },
    )
    assert passed
    assert checks["tool_contract"].passed
    assert checks["expected_terminal_state"].passed


def test_flexible_contract_rejects_forbidden_unexpected_and_bad_order() -> None:
    scenario = Scenario.from_mapping(
        {
            "id": "contract",
            "name": "contract",
            "input": {"message": "run"},
            "execution_contract": {
                "source": "explicit-v1",
                "required_tools": ["search", "report"],
                "forbidden_tools": ["delete"],
                "ordering_constraints": [{"before": "search", "after": "report"}],
                "max_attempts": 2,
                "max_redundant_calls": 0,
                "expected_terminal_state": "completed",
            },
        }
    )
    checks, _, passed = run_deterministic_checks(
        scenario,
        {
            "tool_names": ["report", "search", "delete"],
            "tool_results": [
                {"tool_name": "report"},
                {"tool_name": "search"},
                {"tool_name": "delete"},
            ],
            "status": "completed",
        },
    )
    assert not passed
    assert not checks["tool_contract"].passed


def test_contract_audit_resolves_all_thirty_scenarios() -> None:
    from scripts.audit_eval_contracts import build_audit

    report = build_audit()
    assert report["total"] == 30
    assert report["unique_ids"] is True
    assert len(report["scenarios"]) == 30


def test_catalog_contracts_declare_runtime_limits_and_terminal_state() -> None:
    from rentalmind.evaluation.legacy import load_agent_scenarios

    scenarios = load_agent_scenarios()
    assert all(item.max_attempts == 8 for item in scenarios)
    assert all(item.max_redundant_calls == 1 for item in scenarios)
    assert all(item.expected_terminal_state == "completed" for item in scenarios)


def test_exclusion_assertion_uses_decision_store_id_when_refresh_omits_echo() -> None:
    scenario = Scenario.from_mapping(
        {
            "id": "exclude",
            "name": "exclude",
            "input": {"message": "exclude"},
            "expected_tools": ["recommend_rental_listings"],
            "assertions": ["excluded_listing_removed"],
        }
    )
    checks, _, passed = run_deterministic_checks(
        scenario,
        {
            "tool_names": [
                "recommend_rental_listings",
                "save_rental_listing_decision",
                "recommend_rental_listings",
            ],
            "tool_results": [
                {
                    "tool_name": "recommend_rental_listings",
                    "status": "success",
                    "output": {"recommendations": [{"listing": {"listing_id": "A"}}]},
                },
                {
                    "tool_name": "save_rental_listing_decision",
                    "status": "success",
                    "output": {"action": "exclude", "listing_id": "B"},
                },
                {
                    "tool_name": "recommend_rental_listings",
                    "status": "success",
                    "output": {"recommendations": [{"listing": {"listing_id": "A"}}]},
                },
            ],
            "status": "completed",
        },
    )
    assert checks["excluded_listing_removed"].passed
    assert passed is False  # expected_tools is intentionally not this fixture's focus


def test_s03_is_a_no_context_clarification_contract() -> None:
    from rentalmind.evaluation.legacy import load_agent_scenarios

    scenario = next(item for item in load_agent_scenarios() if item.scenario_id == "S03_alias_to_listing_id")
    assert scenario.required_tools == ("get_rental_listing_context",)
    assert "missing_listing_context" in scenario.assertions
