"""Build one Runtime graph without hiding orchestration inside domain code."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from ..capabilities.rental import (
    build_check_rental_listing_risk_tool,
    build_compare_rental_listings_tool,
    build_get_rental_listing_context_tool,
    build_recommend_rental_listings_tool,
    build_rental_viewing_checklist_tool,
    build_review_rental_contract_tool,
    build_save_rental_listing_decision_tool,
    build_search_rental_listings_tool,
)
from ..capabilities.dispute import build_rental_dispute_summary_tool
from ..capabilities.evidence import (
    PublicEvidenceProvider,
    build_listing_verification_report_tool,
    build_search_public_evidence_tool,
)
from ..capabilities.knowledge import build_search_rental_knowledge_tool
from ..llm.protocol import LLMClient
from ..context.compactor import RunContextCompactor
from ..memory.config import MemoryConfig
from ..memory.contracts import MemoryReader, MemoryWriter
from ..memory.policy import DefaultMemoryQueryPolicy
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
from ..runtime.events import EventLog
from ..runtime.persistence.contracts import ActiveRunStore, IdempotencyStore, SnapshotStore
from ..runtime.persistence.in_memory import InMemoryIdempotencyStore
from ..tasks.registry import TaskRegistry
from ..tasks.store import InMemoryTaskStore
from ..domain.rental.tasks.rental_hunt import build_rental_hunt_task_spec
from ..tools.registry import ToolRegistry
from ..domain.rental.in_memory import InMemoryListingRepository
from ..domain.rental.repository import ListingRepository
from ..domain.rental.decision import (
    InMemoryListingDecisionStore,
    ListingDecisionStore,
)
from ..domain.rental.redis_decision import RedisListingDecisionStore
from ..planning.compiler import DeterministicPlanCompiler
from ..understanding.domain_understanding import RentalDomainRequestUnderstanding


@dataclass(slots=True)
class RuntimeAssembly:
    """The assembled graph plus resources that need explicit shutdown."""

    runtime: Runtime
    registry: ToolRegistry
    memory_config: MemoryConfig
    decision_store: ListingDecisionStore
    knowledge_store: Any
    redis_client: Any | None = None
    runtime_redis_client: Any | None = None
    idempotency_store: IdempotencyStore | None = None
    task_store: Any | None = None
    mcp_manager: MCPManager | None = None

    async def warm_up(self) -> None:
        """Load the configured knowledge embedding model before first traffic.

        Local BGE/SentenceTransformers providers load lazily on their first
        embedding call.  Without a warm-up, the first RAG Tool invocation can
        spend tens of seconds loading the model and be mistaken for a Tool
        timeout.  The warm-up is deliberately limited to the knowledge
        provider; it does not create a second Runtime or write Memory data.
        """

        provider = getattr(self.knowledge_store, "embedding_provider", None)
        embed_query = getattr(provider, "embed_query", None)
        if callable(embed_query):
            await embed_query("租房知识库启动预热")

    async def initialize_mcp(self) -> None:
        if self.mcp_manager is not None:
            await self.mcp_manager.initialize(self.registry)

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


def build_application(
    *,
    llm: LLMClient,
    repository: ListingRepository | None = None,
    memory_mode: str = "none",
    environment: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = None,
    policy: ToolPolicy | None = None,
    decision_store: ListingDecisionStore | None = None,
    public_evidence_provider: PublicEvidenceProvider | None = None,
    knowledge_fault_injector: Any | None = None,
    memory_reader: MemoryReader | None = None,
    memory_writer: MemoryWriter | None = None,
    event_log: EventLog | None = None,
    snapshot_store: SnapshotStore | None = None,
    active_run_store: ActiveRunStore | None = None,
    run_lock: Any | None = None,
    idempotency_store: IdempotencyStore | None = None,
    task_store: Any | None = None,
    mcp_manager: MCPManager | None = None,
    context_compactor: RunContextCompactor | None = None,
) -> RuntimeAssembly:
    """Create the single Runtime graph used by tests and demos.

    ``memory_mode='none'`` keeps offline tests deterministic. ``remote`` uses
    the existing Redis/Chroma services configured through the environment.
    The Runtime still owns the loop; this function only wires dependencies.
    """

    if memory_mode not in {"none", "remote"}:
        raise ValueError("memory_mode must be 'none' or 'remote'")

    values = load_environment(environment=environment, dotenv_path=dotenv_path)
    if memory_mode == "remote":
        values.setdefault("CHROMA_MODE", "remote")
    memory_config = MemoryConfig.from_env(values)

    knowledge_store, knowledge_retriever = _build_knowledge(
        memory_config,
        memory_mode=memory_mode,
    )

    repository = repository or InMemoryListingRepository.from_json(
        _listing_path_from_environment(values, dotenv_path=dotenv_path)
    )
    redis_client: Any | None = None
    # Test/evaluation callers may inject a complete provider-neutral memory
    # graph.  Remote mode only fills missing pieces, so the same Runtime
    # lifecycle can be exercised offline and against Redis/Chroma.
    if memory_mode == "remote" and (memory_reader is None or memory_writer is None):
        remote_reader, remote_writer, redis_client = _build_remote_memory(memory_config)
        memory_reader = memory_reader or remote_reader
        memory_writer = memory_writer or remote_writer
    if decision_store is None:
        decision_store = (
            RedisListingDecisionStore(
                redis_client,
                namespace=memory_config.memory_namespace,
                ttl_seconds=memory_config.listing_decision_ttl_seconds,
            )
            if memory_mode == "remote"
            else InMemoryListingDecisionStore()
        )
    registry = ToolRegistry()
    registry.register(build_search_rental_listings_tool(repository))
    registry.register(build_recommend_rental_listings_tool(repository, decision_store))
    registry.register(build_save_rental_listing_decision_tool(decision_store))
    registry.register(build_get_rental_listing_context_tool(decision_store))
    registry.register(build_compare_rental_listings_tool(decision_store))
    registry.register(build_check_rental_listing_risk_tool())
    registry.register(build_rental_viewing_checklist_tool())
    registry.register(build_review_rental_contract_tool(decision_store))
    registry.register(
        build_search_rental_knowledge_tool(
            knowledge_retriever,
            fault_injector=knowledge_fault_injector,
        )
    )
    registry.register(build_search_public_evidence_tool(public_evidence_provider))
    registry.register(build_listing_verification_report_tool())
    registry.register(build_rental_dispute_summary_tool())

    task_registry = TaskRegistry()
    task_registry.register(build_rental_hunt_task_spec())

    resolved_task_store = task_store or InMemoryTaskStore()
    runtime = Runtime(
        llm=llm,
        registry=registry,
        event_log=event_log,
        policy=policy,
        memory_reader=memory_reader,
        memory_writer=memory_writer,
        request_understanding=RentalDomainRequestUnderstanding(),
        plan_compiler=DeterministicPlanCompiler(),
        snapshot_store=snapshot_store,
        active_run_store=active_run_store,
        run_lock=run_lock,
        task_store=resolved_task_store,
        task_registry=task_registry,
        context_compactor=context_compactor,
    )
    return RuntimeAssembly(
        runtime=runtime,
        registry=registry,
        memory_config=memory_config,
        decision_store=decision_store,
        knowledge_store=knowledge_store,
        redis_client=redis_client,
        idempotency_store=idempotency_store or InMemoryIdempotencyStore(),
        task_store=resolved_task_store,
        mcp_manager=mcp_manager,
    )


def load_environment(
    *,
    environment: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = None,
) -> dict[str, str]:
    """Merge dotenv defaults, process variables and explicit test overrides."""

    path = Path(dotenv_path) if dotenv_path is not None else Path.cwd() / ".env"
    values = _read_dotenv(path) if path.exists() else {}
    values.update({key: value for key, value in os.environ.items()})
    if environment is not None:
        values.update({key: str(value) for key, value in environment.items()})
    return values


def _build_remote_memory(
    config: MemoryConfig,
) -> tuple[MemoryReader, MemoryWriter, Any]:
    try:
        import redis.asyncio as redis  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - optional runtime dependency
        raise RuntimeError("remote memory requires the 'redis' dependency") from exc

    redis_client = redis.from_url(config.redis_url, decode_responses=True)
    stores = MemoryStores(
        working=RedisWorkingMemoryStore(config=config, client=redis_client),
        summary=RedisSummaryMemoryStore(config=config, client=redis_client),
        profile=ChromaProfileStore(config=config),
        episodic=ChromaEpisodicStore(config=config),
    )
    return (
        DefaultMemoryReader(
            stores,
            policy=DefaultMemoryQueryPolicy(config),
            config=config,
        ),
        DefaultMemoryWriter(stores, config=config),
        redis_client,
    )


def _default_listing_path() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "demo" / "listings.json"


def _listing_path_from_environment(
    values: Mapping[str, str],
    *,
    dotenv_path: str | Path | None,
) -> Path:
    """Resolve an explicit fixture path without changing the default fixture.

    The imported RentalMindAgent fixture is intentionally opt-in because it
    preserves the old source fields and does not contain the metro metadata
    used by the current five-listing search tests. Relative paths are resolved
    from the dotenv file directory when one is supplied, otherwise from the
    current working directory.
    """

    raw_path = values.get("RENTALMIND_LISTINGS_PATH", "").strip()
    if not raw_path:
        return _default_listing_path()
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
    """Build isolated knowledge storage without coupling it to user Memory."""

    if memory_mode == "remote":
        provider = build_embedding_provider(config)
        store = ChromaKnowledgeStore(config=config, embedding_provider=provider)
        return store, KnowledgeRetriever(
            store,
            provider,
            score_threshold=config.knowledge_score_threshold,
        )

    provider = HashEmbeddingProvider()
    store = InMemoryKnowledgeStore()
    documents = load_markdown_documents(_default_knowledge_path())
    # HashEmbeddingProvider is deliberately deterministic and exposes its
    # synchronous encoder for this offline bootstrap path.  Remote ingestion
    # uses the normal async provider contract through the ingestion script.
    chunks = tuple(
        chunk
        for document in documents
        for chunk in chunk_document(document)
    )
    seeded = [(chunk, provider.encode_sync(chunk.content)) for chunk in chunks]
    store = InMemoryKnowledgeStore(seeded)
    return store, KnowledgeRetriever(
        store,
        provider,
        score_threshold=config.knowledge_score_threshold,
    )


def _default_knowledge_path() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "knowledge" / "rental"


def _read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values
