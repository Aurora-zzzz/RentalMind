from __future__ import annotations

import asyncio

from rentalmind.context.summarizer import LLMContextSummaryClient
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message


def test_llm_context_summary_client_accepts_structured_json():
    llm = ScriptedFakeLLM(
        responses=[
            Message.assistant(
                '{"summary":"用户寻找靠近地铁的房源",'
                '"confirmed_constraints":["靠近地铁"]}'
            )
        ]
    )

    result = asyncio.run(
        LLMContextSummaryClient(llm).summarize(
            previous_summary="",
            messages=(Message.user("想找靠近地铁的房子"),),
            covered_event_seq=4,
            max_chars=200,
            timeout_seconds=1,
        )
    )

    assert "用户寻找靠近地铁的房源" in result.summary
    assert "confirmed_constraints:" in result.summary
    assert result.structured == {
        "summary": "用户寻找靠近地铁的房源",
        "confirmed_constraints": ["靠近地铁"],
    }



def test_fenced_summary_includes_all_structure():
    import json

    slots = dict(summary="digest", confirmed_constraints=["budget"], decisions=["compare"],
                 important_observations=["noise"], unresolved_questions=["date"], next_context="ask")
    fence = chr(96) * 3
    llm = ScriptedFakeLLM(responses=[Message.assistant(f"{fence}json\n{json.dumps(slots)}\n{fence}")])
    result = asyncio.run(LLMContextSummaryClient(llm).summarize(
        previous_summary="", messages=(Message.user("plan"),), covered_event_seq=4,
        max_chars=300, timeout_seconds=1))
    assert result.structured == slots
    assert all(text in result.summary for text in ("digest", "budget", "compare", "noise", "date", "ask"))
    assert fence not in result.summary


def test_both_summary_purposes_disable_thinking_and_allow_fallback_budget():
    from rentalmind.llm.protocol import ModelResponse

    class InspectingLLM:
        async def respond(self, *, options, purpose, **kwargs):
            assert options["thinking"] == {"type": "disabled"}
            assert options["max_tokens"] == 8192
            return ModelResponse(Message.assistant('{"summary":"ok"}'), finish_reason="end_turn")

    for purpose in ("context_compaction", "memory_summary"):
        result = asyncio.run(LLMContextSummaryClient(InspectingLLM()).summarize(
            previous_summary="", messages=(Message.user("hello"),), covered_event_seq=1,
            max_chars=300, timeout_seconds=1, purpose=purpose))
        assert result.summary == "ok"
