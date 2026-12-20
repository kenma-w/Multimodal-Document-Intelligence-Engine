from pathlib import Path
from threading import RLock
from time import perf_counter
from uuid import uuid4
import hashlib
import json
import logging
import re

import faiss

from .errors import IndexUnavailable
from .lexical import make_lexical
from backend.storage import Store


log = logging.getLogger(__name__)

def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

class DocumentIndex:
    def __init__(self, settings, embeddings, chunker):
        self.settings = settings
        self.embeddings = embeddings
        self.chunker = chunker
        self.index_lock = RLock()

    def build(self, store: Store, doc_id: str):
        started = perf_counter()
        doc = store.get(doc_id)
        doc.index_status, doc.index_error, doc.stage = "processing", None, "retrieval"
        store.save(doc)
        try:
            folder = store.path(doc_id)
            content = folder / "content.json"
            signature = self.embeddings.signature()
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
            chunks = self.chunker.chunks(json.loads(content.read_text(encoding="utf-8")), doc)
            generation = uuid4().hex
            target = folder / "indexes" / generation
            target.mkdir(parents=True)
            index = faiss.IndexFlatIP(signature["dimension"])
            if chunks:
                embed_started = perf_counter()
                index.add(self.embeddings.encode([chunk["embedding_text"] for chunk in chunks]))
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
                if manifest["signature"] != self.embeddings.signature() or manifest["source_hash"] != file_hash(folder / "content.json"):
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
