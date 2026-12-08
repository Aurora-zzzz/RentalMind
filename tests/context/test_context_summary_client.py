from __future__ import annotations

import asyncio

from rentalmind.context.summarizer import LLMContextSummaryClient
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.messages import Message


def test_llm_context_summary_client_accepts_structured_json():
    llm = ScriptedFakeLLM(
        responses=[
            AgentAction.final_answer(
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

    assert result.summary == "用户寻找靠近地铁的房源"
    assert result.structured == {
        "summary": "用户寻找靠近地铁的房源",
        "confirmed_constraints": ["靠近地铁"],
    }

