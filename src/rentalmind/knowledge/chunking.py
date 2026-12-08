"""Small deterministic chunker for curated Markdown documents."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .models import KnowledgeChunk, KnowledgeDocument


def chunk_document(document: KnowledgeDocument, *, max_chars: int = 900) -> tuple[KnowledgeChunk, ...]:
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", document.content) if part.strip()]
    chunks: list[KnowledgeChunk] = []
    current: list[str] = []
    current_size = 0
    for paragraph in paragraphs:
        pieces = _split_long(paragraph, max_chars)
        for piece in pieces:
            if current and current_size + len(piece) + 2 > max_chars:
                chunks.append(_make_chunk(document, len(chunks) + 1, "\n\n".join(current)))
                current = []
                current_size = 0
            current.append(piece)
            current_size += len(piece) + (2 if current_size else 0)
    if current:
        chunks.append(_make_chunk(document, len(chunks) + 1, "\n\n".join(current)))
    return tuple(chunks)


def _split_long(value: str, max_chars: int) -> Iterable[str]:
    if len(value) <= max_chars:
        return (value,)
    return tuple(value[index:index + max_chars] for index in range(0, len(value), max_chars))


def _make_chunk(document: KnowledgeDocument, index: int, content: str) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=f"{document.doc_id}-{index:03d}",
        doc_id=document.doc_id,
        title=document.title,
        content=content,
        source=document.source,
        source_type=document.source_type,
        version=document.version,
        effective_date=document.effective_date,
        domain=document.domain,
        metadata=dict(document.metadata),
    )


__all__ = ["chunk_document"]
