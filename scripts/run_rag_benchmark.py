"""Run an independent retrieval benchmark against the curated rental KB."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.app.bootstrap import _build_knowledge  # noqa: E402
from rentalmind.knowledge.models import KnowledgeQuery  # noqa: E402
from rentalmind.memory.config import MemoryConfig  # noqa: E402


async def run(args: argparse.Namespace) -> int:
    cases = json.loads(args.catalog.read_text(encoding="utf-8"))
    store, retriever = _build_knowledge(MemoryConfig(), memory_mode="none")
    rows: list[dict[str, object]] = []
    hit_at_1 = 0
    recall_at_k = 0
    empty_correct = 0
    for case in cases:
        results = await retriever.search(
            KnowledgeQuery(
                query=str(case["query"]),
                top_k=int(case.get("top_k", 3)),
            )
        )
        actual = [item.chunk.doc_id for item in results]
        expected = set(str(item) for item in case.get("expected_doc_ids", []))
        hit = bool(actual and expected and actual[0] in expected)
        recall = bool(expected.intersection(actual)) if expected else not actual
        if hit:
            hit_at_1 += 1
        if recall:
            recall_at_k += 1
        if bool(case.get("expected_empty")) and not actual:
            empty_correct += 1
        rows.append(
            {
                "id": case["id"],
                "query": case["query"],
                "expected_doc_ids": sorted(expected),
                "actual_doc_ids": actual,
                "top_score": round(float(results[0].score), 6) if results else None,
                "hit_at_1": hit,
                "recall_at_k": recall,
                "citation_ids": [item.citation for item in results],
            }
        )

    # Curated Markdown currently has no effective_date metadata.  Unknown is
    # reported explicitly; it is never treated as fresh or silently expired.
    chunks = getattr(store, "_items", {})
    freshness_unknown = sum(
        1
        for chunk, _ in chunks.values()
        if chunk.effective_date is None
    )
    total = len(rows)
    payload = {
        "benchmark": "rental_knowledge_v1",
        "provider": "hash/hash-v1",
        "total": total,
        "hit_at_1": round(hit_at_1 / total, 4) if total else 0.0,
        "recall_at_k": round(recall_at_k / total, 4) if total else 0.0,
        "no_match_accuracy": round(empty_correct / sum(bool(item.get("expected_empty")) for item in cases), 4)
        if any(bool(item.get("expected_empty")) for item in cases)
        else None,
        "freshness_policy": "missing effective_date => unknown; never claim current/fresh",
        "freshness_unknown_chunks": freshness_unknown,
        "cases": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload["hit_at_1"] == 0.8 and payload["recall_at_k"] == 1.0 and payload["no_match_accuracy"] == 1.0 else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "rag_benchmark_v1.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "rag_benchmark_report.json",
    )
    raise SystemExit(asyncio.run(run(parser.parse_args())))
