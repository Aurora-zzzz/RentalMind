"""Run golden conversations through the real Runtime and grade observable outcomes."""

import asyncio
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from statistics import mean

from ..app.bootstrap import build_application
from ..llm.protocol import model_activity
from ..observability.trace import _model_span
from ..capabilities.rental_context import RentalCaseContextProvider
from ..context.compaction_models import ContextBudget
from ..context.compactor import RunContextCompactor
from ..context.summarizer import LLMContextSummaryClient
from ..domain.rental.case import RentalCase
from ..domain.rental.models import RentalListing
from ..memory.backends.in_memory import local_stores
from ..memory.config import MemoryConfig
from ..memory.embeddings import HashEmbeddingProvider
from ..memory.models import EpisodicEvent, ProfileDocument, ProfileItem
from ..observability.metrics import model_usage
from ..observability.trace import TraceProjector
from ..runtime.events import EventType as E
from ..runtime.state import RunLimits
from .assertions import failure_category, grade
from .judge import judge

CATALOG = Path(__file__).resolve().parents[3] / "data/eval/golden_scenarios_v2.json"


def load_catalog(path=CATALOG):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if data["schema_version"] != "2.1":
        raise ValueError("Expected golden catalog schema 2.1")
    return data


class FixtureEvidence:
    def __init__(self, setup):
        self.setup = setup

    async def search(self, query, *, top_k):
        if self.setup["mode"] == "unavailable":
            raise ConnectionError("Fixture unavailable")
        response = next((row for key, row in self.setup["responses"].items() if key in query), {})
        if response.get("timeout"):
            await asyncio.sleep(20)
        return {"items": response.get("items", [])[:top_k]}


async def seed(app, stores, scenario, owner):
    user, session, setup = scenario["user_id"], scenario["session_id"], scenario["setup"]
    if fixture := setup.get("seed_case"):
        case = RentalCase(owner, fixture["title"], constraints=fixture.get("constraints", {}),
                          favorites=list(fixture.get("favorites", [])))
        rows = list(fixture.get("external_listings", []))
        if selected := fixture.get("selected_external_listing"):
            case.selected_listing_id = selected.get("listing_id", "ext-selected")
            rows.append({**selected, "listing_id": case.selected_listing_id})
        for row in rows:
            listing = RentalListing.from_dict({**row, "source_type": "user_provided", "demo_only": False})
            case.external_listings[listing.listing_id] = listing.to_dict()
        await app.case_store.save(case)
        await app.case_store.activate(owner, session, case.case_id)
    if items := setup.get("seed_profile"):
        await stores.profile.upsert(ProfileDocument(user, tuple(
            ProfileItem(f"seed-{i}", **item) for i, item in enumerate(items))))
    for i, event in enumerate(setup.get("seed_episodic", ())):
        data = dict(event)
        await stores.episodic.add(EpisodicEvent(
            f"seed-{i}", user, payload={"summary": data.pop("summary")}, **data))


async def run_scenario(catalog, scenario, llm, *, judge_llm=None):
    setup = scenario["setup"]
    overrides = {}
    compactor = None
    if budget := setup.get("compaction_budget_override"):
        overrides = {"MEMORY_WORKING_COMPACTION_THRESHOLD": "3", "MEMORY_WORKING_KEEP_AFTER_COMPACTION": "1"}
        context_budget = ContextBudget(soft_trigger_ratio=budget["soft_limit_tokens"] / ContextBudget().usable_tokens,
                                       min_recent_messages=1, max_recent_messages=budget["max_recent_messages"],
                                       max_compactions_per_run=budget["max_compactions_per_run"])
        compactor = RunContextCompactor(budget=context_budget, summary_client=LLMContextSummaryClient(llm))
    stores = local_stores(MemoryConfig.from_env(overrides), HashEmbeddingProvider())
    fixture = setup.get("public_evidence_fixture")
    app = build_application(llm=llm, memory_mode=setup["memory_mode"], memory_stores=stores,
                            context_compactor=compactor, environment={"EMBEDDING_PROVIDER": "hash", **overrides, "RENTALMIND_LISTINGS_PATH": ""},
                            public_evidence_provider=FixtureEvidence(fixture) if fixture else None)
    user, session = scenario["user_id"], scenario["session_id"]
    owner = RentalCaseContextProvider.scope(user, session)

    async def case_state():
        active = await app.case_store.active(owner, session)
        return {"active": active.dump() if active else None,
                "cases": [c.dump() for c in await app.case_store.list(owner)]}

    await seed(app, stores, scenario, owner)
    before = await case_state()
    runtime, turns, logs = app.runtime, [], {}
    result = None
    try:
        for index, row in enumerate(scenario["turns"]):
            prompt = row["user_message"]
            if hasattr(llm, "begin_turn"):
                llm.begin_turn(index)
            if result and result.status == "waiting_user":
                offset = result.last_event_seq
                prev_iter = result.iterations
                result = await runtime.resume(run_id=result.run_id, user_message=prompt,
                                              user_id=user, session_id=session)
            else:
                offset = prev_iter = 0
                result = await runtime.run(user_message=prompt, user_id=user, session_id=session,
                                           limits=RunLimits(max_iterations=8, max_tool_calls=8))
            events = runtime.event_log.for_run(result.run_id)
            logs[result.run_id] = events
            new = [e for e in events if e.seq > offset]
            arguments = {e.payload["tool_call_id"]: e.payload["arguments"] for e in new
                         if e.type == E.TOOL_CALL_REQUESTED}
            tools = []
            for event in new:
                if event.type == E.TOOL_RESULT_RECORDED:
                    message = event.payload["message"]
                    content = message["content"]
                    tools.append({"name": message["name"], "output": content.get("output"),
                                  "status": content["status"], "error": content.get("error"),
                                  "arguments": arguments.get(message["tool_call_id"], {})})
            canonical = [m.to_dict() for m in runtime.recovery.restore(result.run_id).messages]
            recorded = [e.payload["message"] for e in events if e.type in {
                E.USER_MESSAGE_APPENDED, E.ASSISTANT_RESPONSE_RECORDED, E.TOOL_RESULT_RECORDED}]
            answers = result.final_message or result.waiting_reason
            turns.append({"user": prompt, "answer": answers, "status": result.status.value, "error": result.error,
                          "iterations": result.iterations - prev_iter, "tools": tools, "active": (await case_state())["active"],
                          "truncated": any(e.type == E.MODEL_CALL_COMPLETED and
                                           e.payload.get("purpose") == "agent_turn" and
                                           e.payload.get("finish_reason") == "max_tokens" for e in new),
                          "compacted": any(e.type == E.CONTEXT_COMPACTION_COMPLETED for e in new),
                          "canonical": recorded == canonical and any(
                              m["role"] == "user" and m["content"] == prompt for m in canonical)})
        profile = await stores.profile.get(user_id=user)
        state = {**await case_state(), "before": before, "profile": profile.items if profile else (),
                 "summary": await stores.summary.get(user_id=user, session_id=session),
                 "episodic": [event.to_dict() for event, _ in stores.episodic.rows.values()]}
        checks = grade(scenario, turns, state)
        if judge_llm is not None:
            checks["model_output_not_truncated"] = not any(turn["truncated"] for turn in turns)
        grading, judge_error, judge_events = None, None, []
        if judge_llm is not None:
            token = model_activity.set(judge_events)
            try:
                grading = await judge(judge_llm, catalog, scenario, turns)
            except Exception as exc:
                judge_error = f"{type(exc).__name__}: {exc}"
            finally:
                model_activity.reset(token)
        spans = {"judge": [_model_span(event, i) for i, event in enumerate(judge_events)]} if judge_events else {}
        projector = TraceProjector()
        traces = [projector.project(events) for events in logs.values()]
        for trace in traces:
            for span in trace.model_spans:
                spans.setdefault(span.kind, []).append(span)
        return {
            "passed": all(checks.values()) and (judge_llm is None or bool(grading and grading["overall_pass"])),
            "hard_checks": checks, "judge": grading, "judge_error": judge_error,
            "failure_category": failure_category(checks) or (grading and grading["error_category"]),
            "turns": turns, "active_latency_ms": sum(trace.duration_ms for trace in traces),
            "model_turns": sum(turn["iterations"] for turn in turns),
            "tool_calls": sum(len(turn["tools"]) for turn in turns), "usage": model_usage(spans),
        }
    finally:
        await app.close()


def summarize(results, mode):
    cases = {}
    for case_id, samples in results.items():
        passes = [row["passed"] for row in samples]
        cases[case_id] = {"pass_at_k": any(passes), "pass_power_k": all(passes), "runs": samples}
    rows = [row for samples in results.values() for row in samples]
    return {"mode": mode, "scenarios": cases, "total": len(cases),
            "failure_categories": dict(Counter(row["failure_category"] or "judge_error" for row in rows if not row["passed"])),
            "pass_at_k": sum(case["pass_at_k"] for case in cases.values()),
            "pass_power_k": sum(case["pass_power_k"] for case in cases.values()),
            "averages": {name: mean(row[name] for row in rows)
                         for name in ("model_turns", "tool_calls", "active_latency_ms")}}


def compare(before, after):
    if before["mode"] != after["mode"]:
        raise ValueError("Compare reports generated in the same mode")
    rows = []
    for key, case in before["scenarios"].items():
        current = after["scenarios"].get(key)
        for measure in ("pass_at_k", "pass_power_k"):
            if case[measure] and (not current or not current[measure]):
                rows.append((key, measure, "PASS", "MISSING" if not current else "FAIL"))
    return rows
