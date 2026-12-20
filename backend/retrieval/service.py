from collections import Counter
from time import perf_counter
import logging

from .chunking import Chunker
from .embeddings import Embeddings
from .errors import InvalidQuery
from .index import DocumentIndex
from .lexical import bm25
from backend.core.config import Settings
from backend.storage import Store


log = logging.getLogger(__name__)


class Retriever:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.embeddings = Embeddings(settings)
        self.chunker = Chunker(settings, self.embeddings)
        self.index = DocumentIndex(settings, self.embeddings, self.chunker)

    def build(self, store: Store, doc_id: str):
        self.index.build(store, doc_id)

    def search(self, store: Store, doc_id: str, query: str, top_k: int | None = None, expand_context=True) -> dict:
        started = perf_counter()
        index, chunks, lexical = self.index.load(store, doc_id)
        top_k = min(top_k or self.settings.top_k, 20)
        if len(self.embeddings.get_model().tokenizer.encode(query, add_special_tokens=True)) > self.embeddings.get_model().max_seq_length:
            raise InvalidQuery("Query exceeds the embedding model's token limit. Shorten it.")
        results = []
        if chunks:
            limit = min(len(chunks), max(20, top_k * 4))
            scores, ids = index.search(self.embeddings.encode([query]), limit)
            semantic = {int(i): float(score) for i, score in zip(ids[0], scores[0])
                        if i >= 0 and score >= self.settings.semantic_min_score}
            lexical_scores = bm25(query, lexical)
            lexical_ranks = sorted(lexical_scores, key=lambda i: (-lexical_scores[i], i))[:limit]
            fused = Counter()
            for ranking in (list(semantic), lexical_ranks):
                for rank, i in enumerate(ranking, 1):
                    fused[i] += 1 / (60 + rank)
            seen = set()
            chosen = []
            for i in sorted(fused, key=lambda i: (-fused[i], -lexical_scores.get(i, 0), -semantic.get(i, -1), i)):
                key = self.result_key(chunks[i])
                if key in seen:
                    continue
                seen.add(key)
                chosen.append(i)
                results.append({**chunks[i], "score": fused[i], "semantic_score": semantic.get(i),
                                "lexical_score": lexical_scores.get(i), "match": "retrieved"})
                if len(results) >= top_k:
                    break
            if expand_context:
                for i in self.neighbors(chunks, chosen):
                    if len(results) >= top_k + min(4, top_k):
                        break
                    key = self.result_key(chunks[i])
                    if key not in seen:
                        seen.add(key)
                        results.append({**chunks[i], "score": None, "semantic_score": None,
                                        "lexical_score": None, "match": "context"})
        for result in results:
            result.pop("embedding_text", None)
        doc = store.get(doc_id)
        warnings = [doc.visual_error] if doc.visual_status in ("failed", "unavailable") and doc.visual_error else []
        elapsed = round((perf_counter() - started) * 1000, 2)
        log.info("retrieval_finished", extra={"fields": {"doc_id": doc_id, "result_count": len(results), "latency_ms": elapsed}})
        return {"doc_id": doc_id, "query": query, "results": results, "latency_ms": elapsed, "warnings": warnings}

    @staticmethod
    def result_key(chunk: dict) -> tuple:
        evidence = chunk["evidence"]
        if chunk["type"] == "table":
            return (chunk["type"], evidence[0]["id"], tuple(evidence[0].get("table", {}).get("row_range", [])))
        if evidence[0].get("source") == "gemini":
            return (chunk["type"], evidence[0]["id"])
        return (chunk["page"], " ".join(chunk["text"].casefold().split()))

    @staticmethod
    def neighbors(chunks: list[dict], chosen: list[int]) -> list[int]:
        result = []
        source_map = {}
        for i, chunk in enumerate(chunks):
            for evidence in chunk["evidence"]:
                source_map.setdefault(evidence["id"], []).append(i)
        for i in chosen:
            for evidence in chunks[i]["evidence"]:
                linked = evidence.get("table", {}).get("possible_continuation_of")
                result.extend(source_map.get(linked, []))
                for j, other in enumerate(chunks):
                    if any(part.get("table", {}).get("possible_continuation_of") == evidence["id"] for part in other["evidence"]):
                        result.append(j)
            for j in (i - 1, i + 1):
                if 0 <= j < len(chunks):
                    same_page = chunks[j]["page"] == chunks[i]["page"]
                    same_heading = bool(chunks[i]["heading"]) and chunks[j]["heading"] == chunks[i]["heading"]
                    if same_page or (same_heading and abs(chunks[j]["page"] - chunks[i]["page"]) == 1):
                        result.append(j)
        return list(dict.fromkeys(result))
