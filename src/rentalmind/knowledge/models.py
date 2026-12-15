"""Provider-neutral models for the curated rental knowledge base."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class KnowledgeDocument:
    doc_id: str
    title: str
    content: str
    source: str
    source_type: str = "curated"
    version: str = "1"
    effective_date: str | None = None
    domain: str = "rental"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class KnowledgeChunk(KnowledgeDocument):
    chunk_id: str = field(kw_only=True)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class KnowledgeQuery:
    query: str
    top_k: int = 5
    domain: str = "rental"


@dataclass(frozen=True, slots=True)
class KnowledgeHit:
    chunk: KnowledgeChunk
    bm25_rank: int | None
    vector_rank: int | None
    rrf_score: float

    def to_dict(self):
        return {"doc_id": self.chunk.doc_id, "title": self.chunk.title,
                "section": self.chunk.metadata.get("section", self.chunk.title),
                "chunk_id": self.chunk.chunk_id, "source_path": self.chunk.source,
                "snippet": self.chunk.content, "citation": f"[{self.chunk.chunk_id}]", "version": self.chunk.version,
                "effective_date": self.chunk.effective_date,
                "bm25_rank": self.bm25_rank, "vector_rank": self.vector_rank,
                "rrf_score": self.rrf_score}


@dataclass(frozen=True, slots=True)
class KnowledgeSearchResult:
    status: str
    hits: tuple[KnowledgeHit, ...]
