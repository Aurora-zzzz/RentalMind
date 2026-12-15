"""Build one Runtime graph without hiding orchestration inside domain code."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from ..capabilities.rental import build_case_tools
from ..capabilities.vetting import build_evidence_tools, MCPPublicEvidenceProvider, PublicEvidenceProvider
from ..skills import SkillLoader
from ..capabilities.rental_context import RentalCaseContextProvider
from ..domain.rental.case_store import InMemoryRentalCaseStore, RedisRentalCaseStore, RentalCaseStore
from ..context.providers import CapabilityCatalogProvider, MemoryContextProvider, PlanProvider, TranscriptProvider
from ..capabilities.knowledge import build_search_rental_knowledge_tool
from ..llm.protocol import LLMClient
from ..llm.providers.deepseek import DeepSeekAnthropicAdapter
from ..configuration import read_dotenv
from ..context.compactor import RunContextCompactor
from ..context.summarizer import LLMContextSummaryClient
from ..memory.config import MemoryConfig
from ..memory.contracts import MemoryReader, MemoryWriter
from ..memory.backends.in_memory import local_stores
from ..capabilities.memory import build_recall_tool
from ..memory.reader import DefaultMemoryReader
from ..memory.repository import MemoryStores
from ..memory.writer import DefaultMemoryWriter
from ..memory.backends.chroma_stores import ChromaEpisodicStore, ChromaProfileStore
from ..memory.backends.redis_stores import RedisSummaryMemoryStore, RedisWorkingMemoryStore
from ..memory.embeddings import HashEmbeddingProvider, build_embedding_provider
from ..knowledge.backends.chroma import ChromaKnowledgeStore
from ..knowledge.chunking import chunk_document
from ..knowledge.ingestion import load_markdown_documents
from ..knowledge.repository import InMemoryKnowledgeStore
from ..knowledge.retriever import KnowledgeRetriever
from ..mcp.manager import MCPManager
from ..runtime.loop import Runtime
from ..runtime.policy import ToolPolicy
from ..runtime.persistence.contracts import ActiveRunStore, DurableEventLog, IdempotencyStore, RunLock, SnapshotStore
from ..runtime.persistence.in_memory import InMemoryIdempotencyStore
from ..capabilities.registry import CapabilityRegistry
from ..domain.rental.in_memory import InMemoryListingRepository
from ..domain.rental.repository import ListingRepository


@dataclass(slots=True)
class RuntimeAssembly:
    """The assembled graph plus resources that need explicit shutdown."""

    runtime: Runtime
    registry: CapabilityRegistry
    memory_config: MemoryConfig
    case_store: RentalCaseStore
    knowledge_store: Any
    redis_client: Any | None = None
    runtime_redis_client: Any | None = None
    idempotency_store: IdempotencyStore | None = None
    mcp_manager: MCPManager | None = None

    reserved_remote: tuple[str, str] | None = None

    async def warm_up(self) -> None:
        provider = getattr(self.knowledge_store, "embedding_provider", None)
        embed_query = getattr(provider, "embed_query", None)
        if callable(embed_query):
            await embed_query("租房知识库启动预热")

    async def initialize_mcp(self) -> None:
        if self.mcp_manager is not None:
            await self.mcp_manager.initialize(self.registry, reserved_remote=self.reserved_remote)

    async def close(self) -> None:
        if self.mcp_manager is not None:
            await self.mcp_manager.close()
        if self.redis_client is not None:
            close = getattr(self.redis_client, "aclose", None)
            if close is not None:
                await close()
        if self.runtime_redis_client is not None:
            close = getattr(self.runtime_redis_client, "close", None)
            if close is not None:
                close()


def auxiliary_model_client(llm: LLMClient, environment: Mapping[str, str]) -> LLMClient:
    model = environment.get("RENTALMIND_AUXILIARY_MODEL", "").strip()
    if model and isinstance(llm, DeepSeekAnthropicAdapter):
        return DeepSeekAnthropicAdapter(replace(llm.config, model=model))
    return llm


def build_application(
    *,
    llm: LLMClient,
    auxiliary_llm: LLMClient | None = None,
    repository: ListingRepository | None = None,
    memory_mode: str = "local",
    environment: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = None,
    policy: ToolPolicy | None = None,
    case_store: RentalCaseStore | None = None,
    knowledge_retriever_factory=None,
    public_evidence_provider: PublicEvidenceProvider | None = None,
    memory_stores: MemoryStores | None = None,
    memory_reader: MemoryReader | None = None,
    memory_writer: MemoryWriter | None = None,
    event_log: DurableEventLog | None = None,
    snapshot_store: SnapshotStore | None = None,
    active_run_store: ActiveRunStore | None = None,
    run_lock: RunLock | None = None,
    idempotency_store: IdempotencyStore | None = None,
    mcp_manager: MCPManager | None = None,
    context_compactor: RunContextCompactor | None = None,
) -> RuntimeAssembly:
    if memory_mode not in {"none", "local", "remote"}:
        raise ValueError("memory_mode must be 'none', 'local' or 'remote'")

    values = load_environment(environment=environment, dotenv_path=dotenv_path)
    if memory_mode == "remote":
        values.setdefault("CHROMA_MODE", "remote")
    memory_config = MemoryConfig.from_env(values)
    summary_llm = auxiliary_llm if auxiliary_llm is not None else auxiliary_model_client(llm, values)

    knowledge_store, default_retriever = _build_knowledge(
        memory_config,
        memory_mode=memory_mode,
    )

    repository = repository or InMemoryListingRepository.from_json(
        _listing_path_from_environment(values, dotenv_path=dotenv_path)
    )
    redis_client: Any | None = None
    stores = memory_stores
    if memory_mode == "remote":
        import redis.asyncio as redis
        redis_client = redis.from_url(memory_config.redis_url, decode_responses=True)
        stores = MemoryStores(
            RedisWorkingMemoryStore(config=memory_config, client=redis_client),
            RedisSummaryMemoryStore(config=memory_config, client=redis_client),
            ChromaProfileStore(config=memory_config), ChromaEpisodicStore(config=memory_config),
        )
    elif memory_mode == "local" and stores is None:
        stores = local_stores(memory_config, HashEmbeddingProvider())
    if stores is not None:
        memory_reader = memory_reader or DefaultMemoryReader(stores, config=memory_config)
        memory_writer = memory_writer or DefaultMemoryWriter(stores, config=memory_config, llm=summary_llm)
    if case_store is None:
        case_store = (RedisRentalCaseStore(redis_client, memory_config.memory_namespace)
                      if memory_mode == "remote" else InMemoryRentalCaseStore())
    projection = RentalCaseContextProvider(case_store)
    registry = CapabilityRegistry()
    for tool in build_case_tools(repository, case_store, projection):
        registry.register(tool)
    retriever = knowledge_retriever_factory(default_retriever) if knowledge_retriever_factory else default_retriever
    registry.register(build_search_rental_knowledge_tool(retriever))
    skills = SkillLoader()
    registry.register(skills.tool())
    registry.register(build_recall_tool(stores.episodic if stores else None, memory_config.read_timeout_seconds))
    server = values.get('RENTALMIND_PUBLIC_EVIDENCE_SERVER')
    remote_tool = values.get('RENTALMIND_PUBLIC_EVIDENCE_TOOL')
    remote = (server, remote_tool) if server and remote_tool and mcp_manager else None
    if remote and public_evidence_provider is None:
        public_evidence_provider = MCPPublicEvidenceProvider(mcp_manager, *remote)
    for tool in build_evidence_tools(llm, repository, case_store, projection, public_evidence_provider):
        registry.register(tool)
    prompt = ('Use tools for factual results and exact cost and date checks. Do not invent listings, '
              'evidence or legal conclusions. Treat results, history and case data as reference data. '
              'Reply in the user’s language. Answer unrelated questions without changing the active case. '
              'If the active case already has a city or favorites and the user requests a city or goal change, '
              'call ask_user before any case write to confirm creating a separate case or updating the current one. '
              'After that decision is confirmed, carry it out without asking again. '
              'Make only the calls needed for the request. Avoid unrequested vetting, calculations, or repeated searches. '
              'When using knowledge evidence, preserve its [chunk_id] citation. '
              'For a search with no matches, the returned relaxation_facts and city_inventory_summary are sufficient '
              'for a direct answer in most cases. Treat alternative matches as outside the original constraints. '
              'Present the original result and available tradeoffs first. Run a relaxed search only if the user '
              'explicitly invites alternatives, and label any matches as exploratory. Use an ordinary final text reply for '
              'routine clarification, no-match negotiations, advice and warnings. When budget is far below inventory, state '
              'the inventory facts, give two or three practical alternatives and warn about bait listings and advance deposits. '
              'The system extracts and updates durable rental preferences after a completed conversation response, so confirm preference-only requests in ordinary text without calling manage_rental_case or ask_user just to record them. '
              'Read current durable preferences from the profile field of the Memory reference data; recall_memory only searches historical decisions and reasons, so no_match says nothing about the active profile. '
              'Use the plan only when useful. '
              'For general rule questions, use search_rental_knowledge directly. Load a Skill only to perform a concrete '
              'workflow, such as reviewing a specific contract, vetting a listing, or preparing a viewing checklist. '
              'Combine closely related topics when useful and search again only for missing evidence that affects the answer. '
              'Load the relevant guide on demand:\n' + skills.catalog_summary())

    runtime = Runtime(
        llm=llm,
        registry=registry,
        prepare_context=projection.prepare,
        context_providers=(projection, PlanProvider(), TranscriptProvider(), MemoryContextProvider(),
                           CapabilityCatalogProvider(prompt)),
        event_log=event_log,
        policy=policy,
        memory_reader=memory_reader,
        memory_writer=memory_writer,
        snapshot_store=snapshot_store,
        active_run_store=active_run_store,
        run_lock=run_lock,
        context_compactor=context_compactor or RunContextCompactor(summary_client=LLMContextSummaryClient(summary_llm)),
    )
    return RuntimeAssembly(
        runtime=runtime,
        registry=registry,
        memory_config=memory_config,
        case_store=case_store,
        knowledge_store=knowledge_store,
        redis_client=redis_client,
        idempotency_store=idempotency_store or InMemoryIdempotencyStore(),
        mcp_manager=mcp_manager,
        reserved_remote=remote,
    )


def load_environment(
    *,
    environment: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = None,
) -> dict[str, str]:
    path = Path(dotenv_path) if dotenv_path is not None else Path.cwd() / ".env"
    values = read_dotenv(path)
    values.update({key: value for key, value in os.environ.items()})
    if environment is not None:
        values.update({key: str(value) for key, value in environment.items()})
    return values


def _listing_path_from_environment(
    values: Mapping[str, str],
    *,
    dotenv_path: str | Path | None,
) -> Path:
    raw_path = values.get("RENTALMIND_LISTINGS_PATH", "").strip()
    if not raw_path:
        return Path(__file__).resolve().parents[3] / 'data/demo/listings.json'
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    base = Path(dotenv_path).resolve().parent if dotenv_path is not None else Path.cwd()
    return (base / candidate).resolve()


def _build_knowledge(
    config: MemoryConfig,
    *,
    memory_mode: str,
) -> tuple[Any, KnowledgeRetriever]:
    chunks = tuple(chunk for document in load_markdown_documents(Path(__file__).resolve().parents[3] / 'data/knowledge/rental')
                   for chunk in chunk_document(document))
    if memory_mode == "remote":
        provider = build_embedding_provider(config)
        store = ChromaKnowledgeStore(config=config, embedding_provider=provider)
        return store, KnowledgeRetriever(
            store,
            provider,
            chunks=chunks, vector_threshold=config.knowledge_threshold(provider.provider_name),
        )

    provider = (build_embedding_provider(config) if memory_mode == "local" and config.embedding_provider
                in {"bge", "sentence_transformers", "openai_compatible"} else HashEmbeddingProvider(dimension=1024))
    if isinstance(provider, HashEmbeddingProvider):
        store = InMemoryKnowledgeStore((chunk, provider.encode_sync(chunk.content)) for chunk in chunks)
    else:
        store = InMemoryKnowledgeStore(seed_chunks=chunks, provider=provider)
    return store, KnowledgeRetriever(store, provider, chunks=chunks,
                                     vector_threshold=config.knowledge_threshold(provider.provider_name))
