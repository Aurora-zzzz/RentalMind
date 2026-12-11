import asyncio
from dataclasses import replace

import pytest

from rentalmind.app import build_application
from rentalmind.knowledge.chunking import chunk_document
from rentalmind.knowledge.models import KnowledgeDocument, KnowledgeQuery
from rentalmind.knowledge.retriever import KnowledgeRetriever
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.llm.protocol import ModelResponse
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.runtime.state import RunLimits


def call(index, name, **args):
    return Message.assistant(tool_calls=(ToolCall(str(index), name, args),))


def test_case_tools_refresh_model_snapshot_and_keep_unknown_costs():
    async def run():
        def responder(messages, context, index):
            if index:
                output = messages[-1].content["output"]
                workspace = next(block for block in context.blocks if block.source == "workspace")
                view = workspace.content["messages"][0].content
            match index:
                case 0:
                    return call(index, "manage_rental_case", action="create_case", title="Move")
                case 1:
                    assert '"title": "Move"' in view
                    return call(index, "search_listings", city="上海", limit=2)
                case 2:
                    assert list(item["ref"] for item in output["listings"]) == ["#1", "#2"]
                    assert '"#1"' in view
                    return call(index, "manage_rental_case", action="exclude", listing_ref="#1", reason="Noisy")
                case 3:
                    assert '"excluded"' in view and "Noisy" in view
                    return call(index, "manage_rental_case", action="add_external_listing",
                                external_listing={"title":"Own listing", "monthly_rent":4000, "city":"上海"})
                case 4:
                    assert list(output) == ["listing_id"] and output["listing_id"].startswith("ext-")
                    assert "Own listing" in view
                    return call(index, "verify_rental_numbers", listing_ref=output["listing_id"],
                                baseline_monthly_rent=3900, contract_monthly_rent=4000,
                                payment_months=1, deposit_months=1, agency_fee=0,
                                compare_items=[{"contract_monthly_rent": 4000, "label": "Independent plan"},
                                               {"contract_monthly_rent": 4100, "agency_fee": 0,
                                                "monthly_service_fee": 0, "monthly_utility_estimate": 0,
                                                "label": "Complete plan"}])
                case 5:
                    assert output["rent_check"]["recorded_listing_quote"] == 4000
                    assert output["rent_check"]["user_provided_baseline"] == 3900
                    assert output["cost_breakdown"]["initial_cash_required"] == 8000
                    assert output["cost_breakdown"]["monthly_tco"] is None
                    assert [row["index"] for row in output["comparison_ranking"]] == [2]
                    assert [row["index"] for row in output["incomplete_items"]] == [0, 1]
                    assert output["incomplete_items"][0]["listing_ref"].startswith("ext-")
                    assert output["incomplete_items"][1]["label"] == "Independent plan"
                    assert output["comparison_ranking"][0]["label"] == "Complete plan"
                    return Message.assistant("done")
        app = build_application(llm=ScriptedFakeLLM(responder=responder), memory_mode="none")
        result = await app.runtime.run(user_message="Move", limits=RunLimits(max_iterations=8, max_tool_calls=8))
        assert result.final_message == "done", result
    asyncio.run(run())


@pytest.mark.parametrize("key", ["contract-and-dispute", "listing-risk-vetting", "viewing-checklist"])
def test_skill_body_is_loaded_on_demand(key):
    async def run():
        app = build_application(llm=ScriptedFakeLLM(responses=[
            call(1, "load_skill", skill_id=key), Message.assistant("done")]), memory_mode="none")
        result = await app.runtime.run(user_message="Load relevant guide")
        response = app.runtime.llm.calls[-1].messages[-1].content
        assert result.final_message == "done"
        assert response["status"] == "success" and key in str(response)
    asyncio.run(run())


def test_unknown_skill_is_rejected():
    async def run():
        llm = ScriptedFakeLLM(responses=[call(1, "load_skill", skill_id="../secret"), Message.assistant("ignored")])
        app = build_application(llm=llm, memory_mode="none")
        await app.runtime.run(user_message="Load")
        assert llm.calls[-1].messages[-1].content["error"]["code"] == "invalid_arguments"
    asyncio.run(run())


def test_hybrid_filters_deduplicates_and_falls_back():
    async def run():
        text = "deposit agreement"
        chunk, = chunk_document(KnowledgeDocument("deposit", "Deposit", text, "deposit.md"))
        class Store:
            failed = False
            async def query(self, **_):
                if self.failed:
                    raise OSError
                return ((chunk, .9), (chunk, .7), (replace(chunk, chunk_id="other"), .2))
        class Embed:
            async def embed_query(self, _):
                return (.5,)
        store = Store()
        engine = KnowledgeRetriever(store, Embed(), chunks=(chunk,), bm25_threshold=.2, vector_threshold=.5)
        result = await engine.search(KnowledgeQuery(text))
        assert result.status == "ok"
        hit, = result.hits
        assert hit.rrf_score == 2/61
        assert hit.to_dict()["source_path"] == "deposit.md"
        store.failed = True
        result = await engine.search(KnowledgeQuery(text))
        assert result.status == "partial_fallback" and result.hits[0].vector_rank is None
        async def failing(_):
            raise OSError
        engine.lexical = failing
        assert (await engine.search(KnowledgeQuery(text))).status == "unavailable"
    asyncio.run(run())


def test_vetting_child_timeout_keeps_other_read_only_observations(monkeypatch):
    import rentalmind.capabilities.vetting as vetting
    async def run():
        class Public:
            async def search(self, query, *, top_k):
                return [{"url": "https://example.test/source"}]
        class LLM:
            async def respond(self, *, messages, context, purpose, **_):
                if purpose == "subagent":
                    assert {schema["name"] for schema in context.tool_schemas} == {"search_public_evidence"}
                    if "slow-target" in messages[-1].content:
                        await asyncio.sleep(1)
                    if messages[-1].role != "tool":
                        return ModelResponse(call(2, "search_public_evidence", query="housing"))
                    return ModelResponse(Message.assistant("Found public information"))
                if messages[-1].role == "tool":
                    output = messages[-1].content["output"]["results"]
                    assert [item["status"] for item in output] == ["timeout", "completed"]
                    assert output[1]["observations"][0]["source_metadata"]["trust"] == "untrusted"
                    return ModelResponse(Message.assistant("partial"))
                return ModelResponse(call(1, "run_parallel_vetting",
                                          targets=[{"label":"slow-target"},{"label":"available"}]))
        monkeypatch.setattr(vetting, "RunLimits", lambda **kwargs: RunLimits(**{**kwargs, "run_timeout_seconds": .1}))
        app = build_application(llm=LLM(), public_evidence_provider=Public(), memory_mode="none")
        result = await app.runtime.run(user_message="Check both")
        assert result.final_message == "partial", result
    asyncio.run(run())


def test_discovered_evidence_uses_one_facade_and_keeps_other_mcp_tools_external():
    from rentalmind.mcp.manager import MCPManager
    from rentalmind.mcp.models import MCPServerConfig, MCPToolDescriptor

    async def run():
        captured = []
        class Client:
            def __init__(self, _):
                pass

            async def list_tools(self):
                return (MCPToolDescriptor("public_search", "Public search", {"type": "object"}),
                        MCPToolDescriptor("other", "Other tool", {"type": "object"}))

            async def call_tool(self, name, args):
                captured.append((name, args))
                return [{"title": "Public notice"}]

            async def close(self):
                pass

        manager = MCPManager((MCPServerConfig("evidence", "https://example.test/mcp", "fixture"),),
                             client_factory=Client)
        llm = ScriptedFakeLLM(responses=[call(1, "search_public_evidence", query="test"), Message.assistant("done")])
        app = build_application(llm=llm, memory_mode="none", mcp_manager=manager, environment={
            "RENTALMIND_PUBLIC_EVIDENCE_SERVER": "evidence", "RENTALMIND_PUBLIC_EVIDENCE_TOOL": "public_search",
        })
        await app.initialize_mcp()
        names = [schema["name"] for schema in app.registry.model_schemas()]
        assert names.count("search_public_evidence") == 1
        assert "fixture_public_search" not in names
        assert app.registry.resolve("fixture_other").side_effect == "external"
        await app.runtime.run(user_message="Check evidence")
        assert captured == [("public_search", {"query": "test", "top_k": 5})]
        assert llm.calls[-1].messages[-1].content["source_metadata"]["trust"] == "untrusted"
        await app.close()
    asyncio.run(run())
