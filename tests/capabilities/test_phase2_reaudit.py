import asyncio
from pathlib import Path

from rentalmind.app import build_application
from rentalmind.capabilities.rental_context import RentalCaseContextProvider
from rentalmind.knowledge.chunking import chunk_document
from rentalmind.knowledge.ingestion import load_markdown_documents
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.llm.protocol import ModelResponse, ModelUsage
from rentalmind.llm.serialization import serialize_anthropic_request
from rentalmind.memory.extraction import _candidate_object
from rentalmind.observability.trace import TraceProjector
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.tools.spec import ToolExecutionContext


def test_no_match_reports_inventory_and_preserves_refs_without_creating_case():
    async def run():
        app = build_application(llm=ScriptedFakeLLM(), memory_mode="none",
                                environment={"RENTALMIND_LISTINGS_PATH": ""})
        handler = app.registry.resolve("search_listings").handler
        ctx = ToolExecutionContext("run", "tool", user_id="u", session_id="s")
        owner = RentalCaseContextProvider.scope("u", "s")
        filters = {"city": "上海", "max_rent": 1, "bedrooms": 12, "rent_type": "whole"}
        miss = await handler(filters, ctx)
        assert not miss["listings"]
        assert "matches_without_bedrooms" in miss["relaxation_facts"]
        assert miss["city_inventory_summary"]["total_listings"] > 0
        assert miss["city_inventory_summary"]["districts"]
        assert (await app.case_store.list(owner)) == []
        await handler({"city": "上海", "limit": 1}, ctx)
        before = (await app.case_store.active(owner, "s")).last_search_refs
        await handler(filters, ctx)
        assert before and (await app.case_store.active(owner, "s")).last_search_refs == before
        schema = app.registry.resolve("manage_rental_case").input_schema["properties"]
        assert "max_rent" in schema["constraints"]["properties"]
        assert schema["external_listing"]["required"] == ["title"]
    asyncio.run(run())


def test_broken_workspace_and_evidence_log_type_and_allow_answer(caplog):
    class BrokenStore:
        async def active(self, *args):
            raise RuntimeError("private diagnostic")

    class BrokenProvider:
        async def search(self, *args, **kwargs):
            raise LookupError("private diagnostic")

    async def run():
        llm = ScriptedFakeLLM(responses=[
            Message.assistant(tool_calls=(ToolCall("call", "search_public_evidence", {"query": "A"}),)),
            Message.assistant("Available facts only"),
        ])
        app = build_application(llm=llm, memory_mode="none", case_store=BrokenStore(),
                                public_evidence_provider=BrokenProvider())
        result = await app.runtime.run(user_message="A")
        assert result.final_message == "Available facts only"
        assert llm.calls[-1].messages[-1].content["output"]["status"] == "provider_unavailable"
    asyncio.run(run())
    assert {r.error_type for r in caplog.records} >= {"RuntimeError", "LookupError"}
    assert "private diagnostic" not in caplog.text


def test_knowledge_matches_spoken_query_and_preserves_corpus_provenance():
    async def run():
        app = build_application(llm=ScriptedFakeLLM(), memory_mode="none")
        result = await app.registry.resolve("search_rental_knowledge").handler({"query": "押金怎么退"}, None)
        assert any(r["doc_id"] == "rental_kb_02" and r["bm25_rank"] for r in result["results"])
    asyncio.run(run())
    docs = load_markdown_documents(Path("data/knowledge/rental"))
    assert len(docs) == 8
    for doc in docs:
        assert doc.effective_date == doc.metadata["updated_at"]
        assert all(chunk.effective_date == doc.effective_date and chunk.metadata["region"]
                   and chunk.metadata["disclaimer"] for chunk in chunk_document(doc))


def test_extraction_can_read_unlabeled_fence_and_prose():
    assert _candidate_object('Result:\n```\n{"profile_candidates":[]}\n``` done') == {"profile_candidates": []}
    assert _candidate_object('Preamble {placeholder} actual {"episodic_candidates":[]} done') == {"episodic_candidates": []}


def test_provider_groups_user_reference_blocks_and_drops_empty_content():
    from rentalmind.context.models import ContextSnapshot

    messages = (Message.user("reference"), Message.user(" "), Message.user("question"))
    request = serialize_anthropic_request(messages=messages, context=ContextSnapshot(messages, (), (), ()),
                                          model="test", max_tokens=100)
    assert request["messages"] == [{"role": "user", "content": [
        {"type": "text", "text": "reference"}, {"type": "text", "text": "question"},
    ]}]


def test_parent_trace_counts_subagent_and_memory_extraction_usage():
    class LLM:
        async def respond(self, *, messages, purpose, **kwargs):
            if purpose == "memory_extract":
                reply = Message.assistant('{"profile_candidates":[]}')
            elif purpose == "agent_turn" and messages[-1].role == "user":
                reply = Message.assistant(tool_calls=(ToolCall(
                    "child", "run_parallel_vetting", {"targets": [{"label": "A"}, {"label": "B"}]}),))
            else:
                reply = Message.assistant("Done")
            return ModelResponse(reply, usage=ModelUsage(3, 2))

    async def run():
        app = build_application(llm=LLM())
        result = await app.runtime.run(user_id="u", user_message="Check")
        spans = TraceProjector().project(app.runtime.event_log.for_run(result.run_id)).model_spans
        assert result.status == "completed"
        assert [span.kind for span in spans] == ["agent_turn", "subagent", "subagent", "agent_turn", "memory_extract"]
        assert all(span.input_tokens == 3 and span.output_tokens == 2 and span.duration_ms >= 0 for span in spans)
    asyncio.run(run())


def test_parallel_workspace_snapshots_remain_scoped():
    from rentalmind.domain.rental.case import RentalCase
    from rentalmind.domain.rental.case_store import InMemoryRentalCaseStore

    async def run():
        store = InMemoryRentalCaseStore()
        provider = RentalCaseContextProvider(store)
        both_started = asyncio.Barrier(2)

        async def collect(session, title):
            scope = provider.scope("anonymous", session)
            case = RentalCase(scope, title)
            await store.save(case)
            await store.activate(scope, session, case.case_id)
            await provider.prepare("anonymous", session)
            await both_started.wait()
            return provider.collect(None).content["messages"][0].content

        a, b = await asyncio.gather(collect("a", "alpha listing"), collect("b", "beta listing"))
        assert "alpha listing" in a and "beta listing" not in a
        assert "beta listing" in b and "alpha listing" not in b

    asyncio.run(run())


def test_memory_summary_emits_duration_and_usage_under_its_own_purpose():
    class LLM:
        async def respond(self, *, purpose, **kwargs):
            text = {
                "agent_turn": "Done",
                "memory_summary": '{"summary":"Earlier preference"}',
                "memory_extract": '{"profile_candidates":[]}',
            }[purpose]
            return ModelResponse(Message.assistant(text), usage=ModelUsage(7, 3))

    async def run():
        app = build_application(llm=LLM(), environment={
            "MEMORY_WORKING_MAX_ITEMS": "10",
            "MEMORY_WORKING_COMPACTION_THRESHOLD": "2",
            "MEMORY_WORKING_KEEP_AFTER_COMPACTION": "1",
        })
        result = await app.runtime.run(user_id="u", user_message="Check")
        spans = TraceProjector().project(app.runtime.event_log.for_run(result.run_id)).model_spans
        assert [span.kind for span in spans] == ["agent_turn", "memory_summary", "memory_extract"]
        assert all(span.input_tokens == 7 and span.duration_ms >= 0 for span in spans)
    asyncio.run(run())


def test_answerless_truncated_summary_preserves_provider_usage_in_parent_log():
    from rentalmind.context.compaction_models import ContextBudget
    from rentalmind.context.compactor import RunContextCompactor
    from rentalmind.context.summarizer import LLMContextSummaryClient
    from rentalmind.llm.providers.deepseek import parse_anthropic_response

    class LLM:
        async def respond(self, *, purpose, **kwargs):
            if purpose == "context_compaction":
                return parse_anthropic_response({
                    "content": [{"type": "thinking", "thinking": "private"}],
                    "stop_reason": "max_tokens",
                    "usage": {"input_tokens": 10, "output_tokens": 20},
                }, purpose=purpose)
            return ModelResponse(Message.assistant("done"))

    async def run():
        llm = LLM()
        budget = ContextBudget(soft_trigger_ratio=.01)
        app = build_application(llm=llm, memory_mode="none",
                                context_compactor=RunContextCompactor(
                                    budget=budget, summary_client=LLMContextSummaryClient(llm)))
        result = await app.runtime.run(user_message="long input " * 1000)
        spans = TraceProjector().project(app.runtime.event_log.for_run(result.run_id)).model_spans
        summary = next(span for span in spans if span.kind == "context_compaction")
        assert result.status == "completed"
        assert (summary.input_tokens, summary.output_tokens, summary.finish_reason) == (10, 20, "max_tokens")

    asyncio.run(run())
