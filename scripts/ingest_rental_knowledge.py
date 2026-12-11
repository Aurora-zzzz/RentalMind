"""Ingest curated rental Markdown into the isolated knowledge collection."""

from __future__ import annotations

import asyncio
from pathlib import Path

from rentalmind.knowledge.ingestion import ingest_documents, load_markdown_documents
from rentalmind.knowledge.backends.chroma import ChromaKnowledgeStore
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.embeddings import build_embedding_provider


async def main() -> None:
    config = MemoryConfig.from_env()
    documents = list(
        load_markdown_documents(Path(__file__).resolve().parents[1] / "data" / "knowledge" / "rental")
    )
    store = ChromaKnowledgeStore(config=config)
    count = await ingest_documents(
        documents,
        store=store,
        embedding_provider=build_embedding_provider(config),
    )
    print(f"ingested {count} rental knowledge chunks into {config.chroma_knowledge_collection}")


if __name__ == "__main__":
    asyncio.run(main())
