from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.reducer import StateReducer
from rentalmind.runtime.state import RunState, RunStatus
from rentalmind.tools.registry import ToolRegistry
from rentalmind.understanding.complexity import (
    ComplexityClass,
    HeuristicComplexityClassifier,
)
from rentalmind.understanding.models import Intent, IntentSet
from rentalmind.understanding.service import (
    LLMRequestUnderstanding,
    RequestUnderstandingError,
    ScriptedRequestUnderstanding,
)


def test_simple_request_does_not_call_request_understanding() -> None:
    intent_set = IntentSet(
        schema_version=1,
        intents=(Intent("i-1", "goal", {"text": "unused"}, confidence=0.5),),
    )
    understanding = ScriptedRequestUnderstanding(result=intent_set)
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("ok")]),
        registry=ToolRegistry(),
        request_understanding=understanding,
    )

    result = asyncio.run(runtime.run(user_message="请问今天是星期几"))

    assert result.status == RunStatus.COMPLETED
    assert understanding.calls == []
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.REQUEST_COMPLEXITY_CLASSIFIED in event_types
    assert EventType.REQUEST_UNDERSTANDING_STARTED not in event_types
    assert EventType.REQUEST_UNDERSTANDING_COMPLETED not in event_types


def test_complex_request_records_intent_set_and_exposes_it_to_next_model() -> None:
    intent_set = IntentSet(
        schema_version=1,
        intents=(
            Intent("i-1", "search", {"city": "北京"}, confidence=0.9),
            Intent("i-2", "compare", {"field": "price"}, confidence=0.8),
        ),
    )
    understanding = ScriptedRequestUnderstanding(result=intent_set)
    llm = ScriptedFakeLLM(responses=[AgentAction.final_answer("done")])
    runtime = Runtime(
        llm=llm,
        registry=ToolRegistry(),
        request_understanding=understanding,
    )

    result = asyncio.run(runtime.run(user_message="查北京房源，并且比较价格"))

    assert result.status == RunStatus.COMPLETED
    assert understanding.calls == [("查北京房源，并且比较价格", "default")]
    assert len(llm.calls) == 1
    assert llm.calls[0].context.provider_names == ("transcript", "request_understanding")
    assert llm.calls[0].messages[0].role == "system"
    assert "search" in str(llm.calls[0].messages[0].content)
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert event_types[3:7] == [
        EventType.REQUEST_COMPLEXITY_CLASSIFIED,
        EventType.REQUEST_UNDERSTANDING_STARTED,
        EventType.REQUEST_UNDERSTANDING_COMPLETED,
        EventType.CONTEXT_SNAPSHOT_CREATED,
    ]
    events = runtime.event_log.for_run(result.run_id)
    replayed = RunState(
        run_id=events[0].run_id,
        session_id=events[0].session_id,
        original_user_message="查北京房源，并且比较价格",
    )
    reducer = StateReducer()
    for event in events:
        replayed = reducer.apply(replayed, event)
    assert replayed.intent_set == intent_set


def test_complexity_gate_is_conservative_and_structured() -> None:
    classifier = HeuristicComplexityClassifier()

    simple = classifier.classify("请告诉我北京天气")
    complex_request = classifier.classify("先查房源，然后比较价格，最后给建议")

    assert simple.primary_class == ComplexityClass.SIMPLE
    assert not simple.needs_understanding
    assert complex_request.primary_class == ComplexityClass.MULTI_STEP
    assert complex_request.needs_understanding
    assert "ordered_steps" in complex_request.reasons


def test_llm_request_understanding_accepts_one_json_response_only() -> None:
    payload = (
        '{"schema_version":1,"intents":[{"intent_id":"i-1",'
        '"type":"search","entities":{"city":"北京"},'
        '"required_inputs":[],"confidence":0.9}],"relations":[],'
        '"ambiguities":[],"missing_information":[]}'
    )
    llm = ScriptedFakeLLM(responses=[AgentAction.final_answer(payload)])
    service = LLMRequestUnderstanding(llm)

    result = asyncio.run(service.understand(user_message="找北京房源", session_id="s-1"))

    assert result.intents[0].type == "search"
    assert len(llm.calls) == 1
    assert llm.calls[0].context.tool_schemas == ()


def test_disabled_understanding_is_explicitly_recorded_and_main_model_can_continue() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("handled")]),
        registry=ToolRegistry(),
        request_understanding=None,
    )

    result = asyncio.run(runtime.run(user_message="先查房源，然后比较价格"))

    assert result.status == RunStatus.COMPLETED
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.REQUEST_UNDERSTANDING_SKIPPED in event_types
    assert EventType.REQUEST_UNDERSTANDING_COMPLETED not in event_types


def test_understanding_failure_is_not_treated_as_an_intent() -> None:
    def fail(_message: str, _session: str) -> IntentSet:
        raise RequestUnderstandingError("invalid json")

    understanding = ScriptedRequestUnderstanding(
        responder=fail
    )
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("must not run")]),
        registry=ToolRegistry(),
        request_understanding=understanding,
    )

    result = asyncio.run(runtime.run(user_message="先查房源，然后比较价格"))

    assert result.status == RunStatus.FAILED
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.REQUEST_UNDERSTANDING_FAILED in event_types
    assert len(understanding.calls or []) == 1
