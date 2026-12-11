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
    chunks = tuple(chunk for document in documents for chunk in chunk_document(document, max_chars=max_chars))
    if not chunks:
        return 0
    embeddings = await embedding_provider.embed_documents(tuple(chunk.content for chunk in chunks))
    await store.upsert(chunks, embeddings)
    return len(chunks)


def load_markdown_documents(root: str | Path) -> tuple[KnowledgeDocument, ...]:
    path = Path(root)
    if not path.exists():
        return ()
    documents: list[KnowledgeDocument] = []
    for file in sorted(path.glob("*.md")):
        text = file.read_text(encoding="utf-8")
        metadata = {}
        if text.startswith("---\n"):
            _, header, text = text.split("---\n", 2)
            metadata = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
        source = file.as_posix() if not path.is_absolute() else f"data/knowledge/rental/{file.name}"
        updated = metadata.get("updated_at")
        documents.append(KnowledgeDocument(
            doc_id=metadata.get("doc_id", file.stem), title=metadata.get("title", file.stem.replace("_", " ")),
            content=text.strip(), source=source, version=metadata.get("version", updated or "1"),
            effective_date=metadata.get("effective_date") or updated, metadata=metadata,
        ))
    return tuple(documents)


__all__ = ["ingest_documents", "load_markdown_documents"]
