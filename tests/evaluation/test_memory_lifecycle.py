from __future__ import annotations

import asyncio

from rentalmind.evaluation.memory_lifecycle import run_memory_lifecycle
from rentalmind.memory.extraction import RuleBasedMemoryCandidateExtractor
from rentalmind.memory.models import MemoryWriteRequest, WorkingTurn


def test_s15_runs_through_write_read_context_and_isolation() -> None:
    result = asyncio.run(run_memory_lifecycle(mode="unit"))

    assert result.passed is True
    assert result.evaluation_status == "completed"
    assert all(check.passed for check in result.checks.values())
    assert "离地铁太远" in (result.answer or "")


def test_decision_reason_is_preserved_as_episodic_memory() -> None:
    async def scenario() -> None:
        candidates = await RuleBasedMemoryCandidateExtractor().extract(
            MemoryWriteRequest(
                user_id="u1",
                session_id="s1",
                turns=(WorkingTurn(role="user", content="排除 B，因为离地铁太远"),),
                run_status="completed",
                allow_durable_extraction=True,
            )
        )
        episodic = [item for item in candidates if item.kind.value == "episodic"]
        assert len(episodic) == 1
        assert episodic[0].payload["value"] == "B"
        assert episodic[0].payload["reason"] == "离地铁太远"

    asyncio.run(scenario())
