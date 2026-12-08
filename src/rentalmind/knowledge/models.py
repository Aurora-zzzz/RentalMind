"""Provider-neutral models for the curated rental knowledge base."""

from __future__ import annotations

from dataclasses import dataclass, field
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
class KnowledgeChunk:
    chunk_id: str
    doc_id: str
    title: str
    content: str
    source: str
    source_type: str = "curated"
    version: str = "1"
    effective_date: str | None = None
    domain: str = "rental"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "content": self.content,
            "source": self.source,
            "source_type": self.source_type,
            "version": self.version,
            "effective_date": self.effective_date,
            "domain": self.domain,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class KnowledgeQuery:
    query: str
    top_k: int = 5
    domain: str = "rental"


@dataclass(frozen=True, slots=True)
class KnowledgeSearchResult:
    chunk: KnowledgeChunk
    score: float
    citation: str

    def to_dict(self) -> dict[str, Any]:
        value = self.chunk.to_dict()
        value.update({"score": round(float(self.score), 6), "citation": self.citation})
        return value


__all__ = [
    "KnowledgeChunk",
    "KnowledgeDocument",
    "KnowledgeQuery",
    "KnowledgeSearchResult",
]
