"""Run three stratified retrieval ablations with the same offline corpus and thresholds."""

import argparse
import asyncio
import json
import sys
import subprocess
from contextlib import nullcontext
from unittest.mock import patch
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rentalmind.app.bootstrap import _build_knowledge, load_environment
from rentalmind.knowledge.repository import InMemoryKnowledgeStore
from rentalmind.knowledge.retriever import KnowledgeRetriever
from rentalmind.memory.embeddings import build_embedding_provider
from rentalmind.evaluation.runner import load_catalog
from rentalmind.knowledge.models import KnowledgeQuery
from rentalmind.memory.config import MemoryConfig


def metrics(rows):
    positive = [row for row in rows if row["available"] and row["expected"]]
    negative = [row for row in rows if row["available"] and row["expect_no_match"]]
    def average(values):
        return round(mean(values), 4) if values else None
    return {
        "n": len(rows), "unavailable": sum(not row["available"] for row in rows),
        "hit_at_1": average([bool(row["actual"] and row["actual"][0] in row["expected"]) for row in positive]),
        "recall_at_3": average([len(set(row["actual"]) & set(row["expected"])) / len(row["expected"])
                               for row in positive]),
        "mrr": average([next((1 / rank for rank, doc in enumerate(row["actual"], 1)
                              if doc in row["expected"]), 0) for row in positive]),
        "no_match": average([not row["actual"] for row in negative]),
    }


class PrecomputedEmbeddings:
    """Actual semantic vectors produced by an existing Python model environment."""

    def __init__(self, provider, vectors):
        self.provider_name = provider.provider_name
        self.model_name = provider.model_name
        self.dimension = provider.dimension
        self.vectors = vectors

    async def embed_query(self, text):
        return self.vectors[text]


def embed_with_python(executable, provider, texts):
    worker = """
import json
import sys
from sentence_transformers import SentenceTransformer
data = json.load(sys.stdin)
model = SentenceTransformer(data["path"], device="cpu", local_files_only=True)
vectors = model.encode(data["texts"], normalize_embeddings=True, show_progress_bar=False)
json.dump(vectors.tolist(), sys.stdout)
"""
    payload = json.dumps({"path": provider.model_path, "texts": texts}, ensure_ascii=True)
    result = subprocess.run([str(executable), "-X", "utf8", "-c", worker], input=payload,
                            capture_output=True, encoding="utf-8", check=True, timeout=180)
    vectors = json.loads(result.stdout)
    if len(vectors) != len(texts) or any(len(vector) != provider.dimension for vector in vectors):
        raise ValueError("Unexpected semantic embedding shape")
    return {text: tuple(vector) for text, vector in zip(texts, vectors, strict=True)}


async def collect(embedding_mode="hash", embedding_python=None, *, vector_threshold=None, diverse=True):
    spec = load_catalog()["rag_benchmark_v2"]
    _, retriever = _build_knowledge(MemoryConfig(), memory_mode="none")
    if embedding_mode == "configured":
        config = MemoryConfig.from_env(load_environment(dotenv_path=Path(__file__).resolve().parents[1] / ".env"))
        if config.embedding_provider in {"hash", "disabled"}:
            raise ValueError("Configure a real embedding provider before selecting configured mode")
        provider = build_embedding_provider(config)
        chunks = tuple(retriever.chunks.values())
        chunk_texts = tuple(chunk.content for chunk in chunks)
        if embedding_python:
            if config.embedding_provider not in {"bge", "sentence_transformers"}:
                raise ValueError("--embedding-python requires a configured local model")
            texts = tuple(dict.fromkeys((*chunk_texts, *(case["query"] for case in spec["cases"]))))
            vectors = await asyncio.to_thread(embed_with_python, embedding_python, provider, texts)
            embeddings = [vectors[text] for text in chunk_texts]
            provider = PrecomputedEmbeddings(provider, vectors)
        else:
            embeddings = await provider.embed_documents(chunk_texts)
        store = InMemoryKnowledgeStore(zip(chunks, embeddings, strict=True))
        retriever = KnowledgeRetriever(store, provider, chunks=chunks,
                                       bm25_threshold=retriever.bm25_threshold,
                                       vector_threshold=config.knowledge_threshold(provider.provider_name),
                                       timeout=max(retriever.timeout, config.embedding_timeout_seconds))
    if vector_threshold is not None:
        retriever.vector_threshold = vector_threshold
    rows = []
    for case in spec["cases"]:
        query = KnowledgeQuery(case["query"], top_k=spec["top_k"])
        selection = nullcontext() if diverse else patch(
            "rentalmind.knowledge.retriever.diverse_top", lambda items, _doc_id, limit: items[:limit])
        with selection:
            lexical, vector, hybrid = await asyncio.gather(
                asyncio.wait_for(retriever.lexical(query), retriever.timeout),
                asyncio.wait_for(retriever.vector(query), retriever.timeout),
                retriever.search(query), return_exceptions=True)
        arms = {"bm25_only": lexical, "vector_only": vector,
                "hybrid_rrf": hybrid if isinstance(hybrid, BaseException) or hybrid.status != "ok"
                else [hit.chunk.chunk_id for hit in hybrid.hits]}
        for arm, value in arms.items():
            available = isinstance(value, list) or getattr(value, "status", "") == "no_match"
            docs = [retriever.chunks[chunk_id].doc_id for chunk_id in value[:query.top_k]] if isinstance(value, list) else []
            rows.append({"arm": arm, "id": case["id"], "query_type": case["query_type"],
                         "expected": case["expected_doc_ids"], "expect_no_match": case["expect_no_match"],
                         "available": available, "actual": docs})
    embedding = retriever.embedding_provider
    return {"embedding": {"provider": embedding.provider_name, "model": embedding.model_name,
                          "dimension": embedding.dimension},
            "thresholds": {"bm25": retriever.bm25_threshold, "vector": retriever.vector_threshold, "diverse_top": diverse},
            "rows": rows, "groups": {
                group: {arm: metrics([row for row in rows
                                      if row["arm"] == arm and (group == "overall" or row["query_type"] == group)])
                        for arm in ("bm25_only", "vector_only", "hybrid_rrf")}
                for group in ("overall", *spec["query_types"])
            }}


def as_markdown(report):
    model = report["embedding"]
    lines = [f'Embedding: {model["provider"]}/{model["model"]} ({model["dimension"]} dimensions)',
             "", "| Query type | Arm | N | Hit@1 | Recall@3 | MRR | No-Match | Unavailable |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in report["groups"].items():
        for arm, stats in group.items():
            values = [stats[k] for k in ("n", "hit_at_1", "recall_at_3", "mrr", "no_match", "unavailable")]
            lines.append("| " + " | ".join([name, arm, *("N/A" if item is None else str(item) for item in values)]) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/eval/reports/rag.json"))
    parser.add_argument("--embedding", choices=("hash", "configured"), default="hash")
    parser.add_argument("--embedding-python", type=Path, help="Existing Python executable with local embedding dependencies")
    parser.add_argument("--vector-threshold", type=float, choices=(0.25, 0.55))
    parser.add_argument("--diverse-top", choices=("on", "off"), default="on")
    args = parser.parse_args()
    if args.embedding_python and args.embedding != "configured":
        parser.error("--embedding-python requires --embedding configured")
    result = asyncio.run(collect(args.embedding, args.embedding_python,
                                 vector_threshold=args.vector_threshold, diverse=args.diverse_top == "on"))
    markdown = as_markdown(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    args.output.with_suffix(".md").write_text(markdown, encoding="utf-8")
    print(markdown, end="")


if __name__ == "__main__":
    main()
