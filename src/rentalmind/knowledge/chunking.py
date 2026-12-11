"""Split Markdown with stable per-document section and chunk references."""

import re

from .models import KnowledgeChunk, KnowledgeDocument


def chunk_document(document: KnowledgeDocument, *, max_chars: int = 900) -> tuple[KnowledgeChunk, ...]:
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    sections = re.split(r"^## (.+)$", document.content, flags=re.MULTILINE)
    pairs = [(document.title, sections[0]), *zip(sections[1::2], sections[2::2])]
    chunks = []
    for heading, body in pairs:
        body = body.strip()
        for start in range(0, len(body), max_chars):
            chunks.append(KnowledgeChunk(
                chunk_id=f"{document.doc_id}-{len(chunks)+1:03d}", doc_id=document.doc_id,
                title=document.title, content=body[start:start + max_chars], source=document.source,
                source_type=document.source_type, version=document.version, effective_date=document.effective_date,
                domain=document.domain, metadata={**document.metadata, "section": heading},
            ))
    return tuple(chunks)
