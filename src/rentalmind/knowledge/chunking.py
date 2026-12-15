"""Split Markdown with stable per-document section and chunk references."""

import re

from .models import KnowledgeChunk, KnowledgeDocument


def chunk_document(document: KnowledgeDocument, *, max_chars: int = 900) -> tuple[KnowledgeChunk, ...]:
    if max_chars < 100:
        raise ValueError("max_chars must be at least 100")
    sections = re.split(r"^## (.+)$", document.content, flags=re.MULTILINE)
    pairs = [(document.title, sections[0]), *zip(sections[1::2], sections[2::2])]
    chunks = []
    ordinal = 0
    for heading, body in pairs:
        body = body.strip()
        for text in _split_section(body, max_chars):
            ordinal += 1
            # Preserve citation IDs when a heading-only slot is dropped.
            if all(not line.strip() or re.fullmatch(r"[ \t]{0,3}#{1,6}[ \t]+.+", line)
                   for line in text.splitlines()):
                continue
            chunks.append(KnowledgeChunk(
                chunk_id=f"{document.doc_id}-{ordinal:03d}", doc_id=document.doc_id,
                title=document.title, content=text, source=document.source,
                source_type=document.source_type, version=document.version, effective_date=document.effective_date,
                domain=document.domain, metadata={**document.metadata, "section": heading},
            ))
    return tuple(chunks)


def _split_section(body, max_chars):
    while len(body) > max_chars:
        window = body[:max_chars]
        # Prefer useful boundaries late enough to avoid tiny chunks.
        floor = max_chars // 2
        paragraph = window.rfind("\n\n", floor)
        if paragraph >= 0:
            cut = paragraph + 2
        else:
            ends = list(re.finditer(r"[。！？!?；;]|[.](?=\s|$)", window[floor:]))
            cut = floor + ends[-1].end() if ends else max_chars
        yield body[:cut]
        body = body[cut:]
    if body:
        yield body
