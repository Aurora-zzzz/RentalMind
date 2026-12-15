from __future__ import annotations

import asyncio

from rentalmind.knowledge.chunking import chunk_document
from rentalmind.knowledge.ingestion import ingest_documents
from rentalmind.knowledge.models import KnowledgeDocument, KnowledgeQuery


def test_heading_only_slot_is_skipped_without_renumbering_body():
    document = KnowledgeDocument(doc_id="guide", title="Guide", source="guide.md",
                                 content="# Guide\n\n## Empty\n### Heading only\n\n## Rules\nActual evidence.")
    chunks = chunk_document(document)
    assert [(chunk.chunk_id, chunk.content) for chunk in chunks] == [("guide-003", "Actual evidence.")]
from rentalmind.knowledge.repository import InMemoryKnowledgeStore
from rentalmind.knowledge.retriever import KnowledgeRetriever
from rentalmind.memory.embeddings import HashEmbeddingProvider


def test_knowledge_ingestion_and_retrieval_keep_citations() -> None:
    document = KnowledgeDocument(
        doc_id="deposit",
        title="押金",
        content="押金退还条件和退还时间应写入合同。",
        source="deposit.md",
    )
    provider = HashEmbeddingProvider()
    store = InMemoryKnowledgeStore()

    async def run() -> tuple[object, ...]:
        count = await ingest_documents(
            [document], store=store, embedding_provider=provider
        )
        assert count == len(chunk_document(document))
        return await KnowledgeRetriever(store, provider, chunks=chunk_document(document)).search(
            KnowledgeQuery("押金退还", top_k=3)
        )

    results = asyncio.run(run())
    assert results.status == 'ok'
    assert results.hits[0].to_dict()['citation'].startswith('[deposit-')
    assert results.hits[0].chunk.source == 'deposit.md'
