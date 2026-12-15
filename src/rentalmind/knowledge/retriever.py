"""Fuse independently filtered lexical and vector ranks."""

import asyncio
import re
from collections import Counter
from math import log

from .models import KnowledgeHit, KnowledgeSearchResult


def tokenize(text):
    terms = []
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold()):
        if word[0].isascii():
            terms.append(word)
        else:
            terms.extend(word)
            terms.extend(word[i:i + 2] for i in range(len(word)-1))
    return terms


class KnowledgeRetriever:
    def __init__(self, store, embedding_provider, *, chunks=(), bm25_threshold=2.0,
                 vector_threshold=0.15, timeout=1.5):
        self.store, self.embedding_provider = store, embedding_provider
        self.chunks = {chunk.chunk_id: chunk for chunk in chunks}
        self.index = {key: Counter(tokenize(chunk.content)) for key, chunk in self.chunks.items()}
        self.sections = {key: set(tokenize(chunk.metadata.get("section", chunk.title)))
                         for key, chunk in self.chunks.items()}
        self.titles = {key: set(tokenize(chunk.title)) for key, chunk in self.chunks.items()}
        self.lengths = {key: sum(freq.values()) for key, freq in self.index.items()}
        self.average = sum(self.lengths.values()) / max(len(self.index), 1) or 1
        self.df = Counter(term for frequencies in self.index.values() for term in frequencies)
        self.bm25_threshold, self.vector_threshold = bm25_threshold, vector_threshold
        self.timeout = timeout

    async def lexical(self, query):
        terms = set(tokenize(query.query))
        phrases = {term for term in terms if len(term) > 1}
        total = len(self.index)
        scores = {}
        for key, frequencies in self.index.items():
            matches = phrases.intersection(frequencies)
            # A single phrase can qualify when supported by the source heading.
            if (self.chunks[key].domain != query.domain or phrases and not matches
                    or len(phrases) > 1 and len(matches) == 1 and not matches.intersection(self.sections[key])
                    and not next(iter(matches)).isascii()):
                continue
            norm = 1.2 * (.25 + .75 * self.lengths[key] / self.average)
            score = sum((1.0 if t in phrases or not phrases else .10) * log(1 + (total - self.df[t] + .5) / (self.df[t] + .5))
                        * frequencies[t] * 2.2 / (frequencies[t] + norm) for t in terms if frequencies[t])
            if score > 0 and score >= self.bm25_threshold:
                scores[key] = score
            elif matches & self.sections[key] & self.titles[key]:
                # A term corroborated across body, section and title can rescue a short query.
                corroborated = matches & self.sections[key] & self.titles[key]
                if score + len(corroborated) >= self.bm25_threshold:
                    scores[key] = score + len(corroborated)
        return sorted(scores, key=lambda key: (-scores[key], key))

    async def vector(self, query):
        embedding = await self.embedding_provider.embed_query(query.query)
        rows = await self.store.query(query_embedding=embedding, top_k=max(20, query.top_k), domain=query.domain)
        current = [(chunk, score) for chunk, score in rows if chunk == self.chunks.get(chunk.chunk_id)]
        if rows and not current:
            raise ValueError("Vector corpus does not match current corpus")
        return list(dict.fromkeys(chunk.chunk_id for chunk, score in sorted(current, key=lambda x: (-x[1], x[0].chunk_id))
                                  if score >= self.vector_threshold))

    async def search(self, query):
        if not query.query.strip() or not 1 <= query.top_k <= 10:
            raise ValueError("Supply a query and top_k in 1..10")
        paths = await asyncio.gather(*(asyncio.wait_for(lane(query), self.timeout)
                                       for lane in (self.lexical, self.vector)), return_exceptions=True)
        failures = sum(isinstance(item, BaseException) for item in paths)
        ranks = [{key: i for i, key in enumerate(path, 1)} if isinstance(path, list) else {} for path in paths]
        hits = []
        for key in ranks[0].keys() | ranks[1].keys():
            a, b = (rank.get(key) for rank in ranks)
            score = sum(1 / (60 + rank) for rank in (a, b) if rank is not None)
            hits.append(KnowledgeHit(self.chunks[key], a, b, score))
        hits.sort(key=lambda item: (-item.rrf_score, item.chunk.chunk_id))
        status = ("unavailable" if failures == 2 else "partial_fallback" if failures else
                  "ok" if hits else "no_match")
        return KnowledgeSearchResult(status, tuple(diverse_top(hits, lambda hit: hit.chunk.doc_id, query.top_k)))


def diverse_top(items, document_id, limit):
    selected, remainder, seen = [], [], set()
    for item in items:
        key = document_id(item)
        if key in seen:
            remainder.append(item)
        else:
            seen.add(key)
            selected.append(item)
    return (selected + remainder)[:limit]
