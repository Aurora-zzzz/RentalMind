from __future__ import annotations

import asyncio

from rentalmind.domain.rental.dispute import RentalDisputeSummaryService
from rentalmind.domain.rental.verification import ListingVerificationWorkflow
from rentalmind.knowledge.chunking import chunk_document
from rentalmind.knowledge.ingestion import ingest_documents
from rentalmind.knowledge.models import KnowledgeDocument, KnowledgeQuery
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
        return await KnowledgeRetriever(store, provider).search(
            KnowledgeQuery("押金退还", top_k=3)
        )

    results = asyncio.run(run())
    assert results
    assert results[0].citation.startswith("[deposit-")
    assert results[0].chunk.source == "deposit.md"


def test_verification_does_not_attribute_same_community_evidence() -> None:
    result = ListingVerificationWorkflow().run(
        {"listing_id": "A", "community": "幸福小区", "address": "幸福小区1号"},
        [
            {
                "title": "幸福小区投诉",
                "snippet": "幸福小区有一条投诉讨论",
                "community": "幸福小区",
                "url": "https://example.test/community",
            }
        ],
    ).to_dict()

    assert result["overall_status"] == "weak_or_unrelated_evidence"
    assert result["evidence"][0]["association_level"] == "same_community_only"
    assert result["evidence"][0]["claim_status"] == "not_verified"
    assert result["listing_verified"] is False


def test_verification_accepts_exact_listing_id_without_claiming_truth() -> None:
    result = ListingVerificationWorkflow().run(
        {"listing_id": "A"},
        [{"title": "A", "snippet": "listing A", "listing_id": "A"}],
    ).to_dict()

    assert result["overall_status"] == "evidence_found"
    assert result["evidence"][0]["association_level"] == "exact_listing_id"
    assert result["listing_verified"] is False


def test_dispute_summary_is_fact_only_and_reports_gaps() -> None:
    result = RentalDisputeSummaryService().build(
        reason="押金未退",
        timeline=["签约", "退租"],
        evidence=["合同"],
    ).to_dict()

    assert result["success"] is True
    assert result["external_ticket_created"] is False
    assert result["legal_conclusion"] is False
    assert result["evidence_gaps"] == []
