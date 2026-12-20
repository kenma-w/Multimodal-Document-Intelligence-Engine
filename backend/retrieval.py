import hashlib
import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from threading import RLock
from time import perf_counter
from uuid import uuid4

import faiss
import numpy as np

from backend.config import Settings
from backend.storage import Store

log = logging.getLogger(__name__)
STOP_WORDS = set("a an and are as at be by can do does for from how in is it of on or that the this to was were what when where which who with would".split())


class IndexUnavailable(RuntimeError):
    pass


class InvalidQuery(ValueError):
    pass


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def terms(text: str) -> list[str]:
    text = re.sub(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b", lambda m: m[0].replace(",", ""), text)
    return [word.casefold() for word in re.findall(r"\w+(?:[-./]\w+)*", text)
            if word.casefold() not in STOP_WORDS or word.isupper()]


def make_lexical(chunks: list[dict]) -> dict:
    counts = [dict(Counter(terms(chunk["embedding_text"]))) for chunk in chunks]
    freq = Counter(word for count in counts for word in count)
    lengths = [sum(count.values()) for count in counts]
    return {"counts": counts, "doc_freq": dict(freq), "lengths": lengths,
            "avg_len": sum(lengths) / max(1, len(lengths))}


def bm25(query: str, lexical: dict) -> dict[int, float]:
    scores = {}
    count = len(lexical["counts"])
    for index, (tf, length) in enumerate(zip(lexical["counts"], lexical["lengths"])):
        score = 0
        for word in set(terms(query)):
            if word not in tf:
                continue
            df = lexical["doc_freq"][word]
            idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
            denominator = tf[word] + 1.2 * (0.25 + 0.75 * length / max(1, lexical["avg_len"]))
            score += idf * tf[word] * 2.2 / denominator
        if score > 0:
            scores[index] = score
    return scores


class Retriever:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = None
        self.model_lock = RLock()
        self.index_lock = RLock()
        self.revision = None

    def get_model(self):
        with self.model_lock:
            if self.model is None:
                from huggingface_hub import try_to_load_from_cache
                from sentence_transformers import SentenceTransformer

                cache = self.settings.data_dir / "models" / "sentence-transformers"
                options = {"cache_folder": str(cache), "trust_remote_code": False, "device": "cpu"}
                try:
                    model = SentenceTransformer(self.settings.embedding_model, local_files_only=True, **options)
                except OSError:
                    model = SentenceTransformer(self.settings.embedding_model, **options)
                if not model.tokenizer.is_fast:
                    raise ValueError("The embedding model requires a fast tokenizer for source offsets.")
                if not Path(self.settings.embedding_model).is_dir():
                    cached = try_to_load_from_cache(self.settings.embedding_model, "config.json", cache_dir=str(cache))
                    if isinstance(cached, str) and Path(cached).parent.parent.name == "snapshots":
                        self.revision = Path(cached).parent.name
                self.model = model
            return self.model

    def signature(self) -> dict:
        model = self.get_model()
        return {"version": 2, "model": self.settings.embedding_model,
                "revision": self.revision, "dimension": model.get_embedding_dimension(),
                "max_seq_length": model.max_seq_length,
                "chunk_tokens": self.settings.chunk_tokens, "chunk_overlap": self.settings.chunk_overlap}

    def encode(self, texts: list[str]) -> np.ndarray:
        with self.model_lock:
            vectors = self.get_model().encode(
                texts, batch_size=32, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False,
            )
        vectors = np.ascontiguousarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or not np.isfinite(vectors).all():
            raise ValueError("Embedding generation returned invalid vectors.")
        return vectors

    def pieces(self, text: str, heading: str):
        model = self.get_model()
        tokenizer = model.tokenizer
        heading_ids = tokenizer.encode(heading, add_special_tokens=False)[:32]
        prefix = tokenizer.decode(heading_ids).strip()
        limit = min(self.settings.chunk_tokens, model.max_seq_length - len(heading_ids) - 8)
        if limit < 8:
            raise ValueError("The configured model has insufficient context for chunking.")
        overlap = min(self.settings.chunk_overlap, limit // 3)
        cursor = 0
        while cursor < len(text):
            window = text[cursor:cursor + 4000]
            offsets = tokenizer(window, add_special_tokens=False, return_offsets_mapping=True)["offset_mapping"]
            if not offsets:
                break
            end = min(limit, len(offsets))
            stop = min(offsets[end - 1][1], 2000)
            if stop <= 0:
                break
            if end == len(offsets) and len(window) < 4000 and stop < 2000:
                stop = len(window)
            value = text[cursor:cursor + stop]
            yield cursor, cursor + stop, value, prefix
            if cursor + stop >= len(text):
                break
            next_pos = offsets[end - overlap][0] if overlap and end > overlap and stop >= offsets[end - 1][1] else stop
            if next_pos >= stop:
                next_pos = stop
            cursor += max(1, next_pos)

    def table_parts(self, item: dict) -> list[dict]:
        cells = item.get("table", {}).get("cells", [])
        if not cells or len(self.get_model().tokenizer.encode(item["text"], add_special_tokens=False)) <= self.settings.chunk_tokens:
            return [item]
        headers = [cell for cell in cells if cell["column_header"]]
        body = [cell for cell in cells if not cell["column_header"]]
        groups = []
        for cell in sorted(body, key=lambda cell: (cell["row"], cell["col"])):
            start, end = cell["row"], cell["row"] + cell["row_span"]
            if groups and start < groups[-1][1]:
                groups[-1][1] = max(end, groups[-1][1])
                groups[-1][2].append(cell)
            else:
                groups.append([start, end, [cell]])
        parts = []
        for start, end, rows in groups:
            text = "\n".join(
                f"Row {cell['row'] + 1}, column {cell['col'] + 1} "
                f"({' / '.join(cell.get('column_headers', []))}): {cell['text']}"
                for cell in headers + rows
            )
            table = {**item["table"], "cells": headers + rows, "row_range": [start, end]}
            parts.append({**item, "text": text, "table": table})
        return parts or [item]

    def chunks(self, items: list[dict], doc) -> list[dict]:
        chunks = []
        valid_ids = set()
        for item in items:
            if item["doc_id"] != doc.doc_id or item["id"] in valid_ids or not 1 <= item["page"] <= doc.page_count:
                raise ValueError("Extracted content contains invalid document provenance.")
            valid_ids.add(item["id"])
            if item.get("source") == "gemini":
                description = item.get("description", {})
                if item.get("status") != "ready" or not description.get("meaningful") or not description.get("readable"):
                    continue
            text = item.get("text", "")
            if not text.strip():
                continue
            parts = self.table_parts(item) if item["type"] == "table" else [item]
            for part in parts:
                for start, end, value, prefix in self.pieces(part["text"], item.get("heading", "")):
                    evidence = {**part, "text": value, "char_start": start, "char_end": end}
                    if "row_range" in part.get("table", {}):
                        evidence.update(char_start=None, char_end=None, text_origin="table_cells")
                    embedding_text = f"{prefix}\n{value}" if prefix and not value.casefold().startswith(prefix.casefold()) else value
                    chunk = {"doc_id": doc.doc_id, "page": item["page"], "type": item["type"],
                             "text": value, "heading": item.get("heading", ""),
                             "embedding_text": embedding_text, "evidence": [evidence]}
                    previous = chunks[-1] if chunks else None
                    if previous and self.can_join(previous, chunk):
                        combined = previous["embedding_text"] + "\n\n" + value
                        if len(self.get_model().tokenizer.encode(combined, add_special_tokens=False)) <= min(self.settings.chunk_tokens, self.get_model().max_seq_length - 2):
                            previous["text"] += "\n\n" + value
                            previous["embedding_text"] = combined
                            previous["evidence"].append(evidence)
                            continue
                    chunks.append(chunk)
        for num, chunk in enumerate(chunks, 1):
            chunk["chunk_id"] = f"{doc.doc_id}-k{num}"
        return chunks

    @staticmethod
    def can_join(previous: dict, current: dict) -> bool:
        if (previous["type"] != "text" or current["type"] != "text"
                or previous["page"] != current["page"] or previous["heading"] != current["heading"]):
            return False
        a, b = previous["evidence"][-1], current["evidence"][0]
        if a.get("source") == "gemini" or b.get("source") == "gemini" or a["id"] == b["id"]:
            return False
        if not a.get("bbox") or not b.get("bbox"):
            return False
        x0, y0, x1, y1 = a["bbox"]
        bx0, by0, bx1, _ = b["bbox"]
        shared = max(0, min(x1, bx1) - max(x0, bx0))
        return shared >= min(x1 - x0, bx1 - bx0) * 0.7 and -5 <= by0 - y1 <= 40

    def build(self, store: Store, doc_id: str):
        started = perf_counter()
        doc = store.get(doc_id)
        doc.index_status, doc.index_error, doc.stage = "processing", None, "retrieval"
        store.save(doc)
        try:
            folder = store.path(doc_id)
            content = folder / "content.json"
            signature = self.signature()
            source_hash = file_hash(content)
            pointer = folder / "index.json"
            if pointer.exists():
                try:
                    _, chunks, _ = self.load(store, doc_id)
                    doc.chunk_count = len(chunks)
                    doc.index_status = "ready"
                    return
                except IndexUnavailable:
                    pass
            chunks = self.chunks(json.loads(content.read_text(encoding="utf-8")), doc)
            generation = uuid4().hex
            target = folder / "indexes" / generation
            target.mkdir(parents=True)
            index = faiss.IndexFlatIP(signature["dimension"])
            if chunks:
                embed_started = perf_counter()
                index.add(self.encode([chunk["embedding_text"] for chunk in chunks]))
                doc.timings["embedding_ms"] = round((perf_counter() - embed_started) * 1000, 2)
            else:
                doc.timings["embedding_ms"] = 0
            store.save_json(target / "chunks.json", chunks)
            store.save_json(target / "lexical.json", make_lexical(chunks))
            faiss.write_index(index, str(target / "vectors.faiss"))
            if file_hash(content) != source_hash:
                raise ValueError("Content changed while indexing. Retry index creation.")
            manifest = {"generation": generation, "source_hash": source_hash, "signature": signature,
                        "files": {name: file_hash(target / name) for name in ("chunks.json", "lexical.json", "vectors.faiss")}}
            with self.index_lock:
                store.save_json(pointer, manifest)
            doc.chunk_count = len(chunks)
            doc.index_status = "ready"
        except Exception as exc:
            doc.index_status = "failed"
            doc.index_error = "Index creation failed. Check model availability and server logs, then retry indexing."
            log.error("index_failed doc_id=%s error_type=%s", doc_id, type(exc).__name__)
        finally:
            doc.timings["index_ms"] = round((perf_counter() - started) * 1000, 2)
            store.save(doc)
            log.info("index_finished", extra={"fields": {"doc_id": doc_id, "status": doc.index_status,
                "chunk_count": doc.chunk_count, "model": self.settings.embedding_model, **doc.timings}})

    def load(self, store: Store, doc_id: str):
        try:
            with self.index_lock:
                folder = store.path(doc_id)
                manifest = json.loads((folder / "index.json").read_text(encoding="utf-8"))
                if not re.fullmatch(r"[0-9a-f]{32}", manifest["generation"]):
                    raise ValueError("Invalid generation.")
                if manifest["signature"] != self.signature() or manifest["source_hash"] != file_hash(folder / "content.json"):
                    raise ValueError("Index is out of date.")
                target = folder / "indexes" / manifest["generation"]
                for name in ("chunks.json", "lexical.json", "vectors.faiss"):
                    if file_hash(target / name) != manifest["files"][name]:
                        raise ValueError("Index file is damaged.")
                chunks = json.loads((target / "chunks.json").read_text(encoding="utf-8"))
                lexical = json.loads((target / "lexical.json").read_text(encoding="utf-8"))
                index = faiss.read_index(str(target / "vectors.faiss"))
                if index.ntotal != len(chunks) or index.d != manifest["signature"]["dimension"] or len(lexical["counts"]) != len(chunks):
                    raise ValueError("Index dimensions are inconsistent.")
                if any(chunk["doc_id"] != doc_id for chunk in chunks):
                    raise ValueError("Index contains another document.")
                return index, chunks, lexical
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise IndexUnavailable("Index is missing, damaged or outdated. Retry indexing this document.") from exc

    def search(self, store: Store, doc_id: str, query: str, top_k: int | None = None, expand_context=True) -> dict:
        started = perf_counter()
        index, chunks, lexical = self.load(store, doc_id)
        top_k = min(top_k or self.settings.top_k, 20)
        if len(self.get_model().tokenizer.encode(query, add_special_tokens=True)) > self.get_model().max_seq_length:
            raise InvalidQuery("Query exceeds the embedding model's token limit. Shorten it.")
        results = []
        if chunks:
            limit = min(len(chunks), max(20, top_k * 4))
            scores, ids = index.search(self.encode([query]), limit)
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
