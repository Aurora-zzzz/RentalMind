"""Offline ingestion helpers for curated rental knowledge documents."""

from __future__ import annotations

from pathlib import Path

from ..memory.embeddings import EmbeddingProvider
from .chunking import chunk_document
from .contracts import KnowledgeStore
from .models import KnowledgeDocument


async def ingest_documents(
    documents: list[KnowledgeDocument],
    *,
    store: KnowledgeStore,
    embedding_provider: EmbeddingProvider,
    max_chars: int = 900,
) -> int:
    chunks = tuple(
        chunk
        for document in documents
        for chunk in chunk_document(document, max_chars=max_chars)
    )
    if not chunks:
        return 0
    embeddings = await embedding_provider.embed_documents(
        tuple(chunk.content for chunk in chunks)
    )
    await store.upsert(chunks, embeddings)
    return len(chunks)


def load_markdown_documents(root: str | Path) -> tuple[KnowledgeDocument, ...]:
    path = Path(root)
    if not path.exists():
        return ()
    documents: list[KnowledgeDocument] = []
    for file in sorted(path.glob("*.md")):
        documents.append(
            KnowledgeDocument(
                doc_id=file.stem,
                title=file.stem.replace("_", " "),
                content=file.read_text(encoding="utf-8"),
                source=file.name,
            )
        )
    return tuple(documents)


__all__ = ["ingest_documents", "load_markdown_documents"]
