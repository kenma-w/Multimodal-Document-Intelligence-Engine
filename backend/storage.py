from datetime import datetime, timezone
from pathlib import Path
from shutil import rmtree
from threading import RLock
from uuid import uuid4
import json
import logging
import re

from backend.schemas import Document


log = logging.getLogger(__name__)


class StoredDataError(ValueError):
    pass


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.lock = RLock()
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "staging").mkdir(exist_ok=True)

    def path(self, doc_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", doc_id):
            raise FileNotFoundError(doc_id)
        path = self.root / doc_id
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise FileNotFoundError(doc_id)
        return path

    def save_json(self, path: Path, data):
        with self.lock:
            temp = path.with_suffix(f".{uuid4().hex}.tmp")
            try:
                temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)

    def get(self, doc_id: str) -> Document:
        with self.lock:
            path = self.path(doc_id) / "metadata.json"
            try:
                doc = Document.model_validate_json(path.read_text(encoding="utf-8"))
                if doc.doc_id != doc_id:
                    raise ValueError("Document ID mismatch")
                return doc
            except ValueError as exc:
                raise StoredDataError("Document metadata is damaged. Restore it or re-upload the PDF.") from exc

    def save(self, doc: Document):
        self.save_json(self.path(doc.doc_id) / "metadata.json", doc.model_dump())

    def list_docs(self) -> list[Document]:
        with self.lock:
            docs = []
            for path in self.root.glob("*/metadata.json"):
                try:
                    docs.append(self.get(path.parent.name))
                except (StoredDataError, FileNotFoundError):
                    log.warning("metadata_unreadable", extra={"fields": {"doc_id": path.parent.name}})
        return sorted(docs, key=lambda doc: doc.created_at, reverse=True)

    def create(self, temp: Path, name: str, file_hash: str, pages: list[dict]) -> Document:
        doc_id = uuid4().hex
        path = self.path(doc_id)
        path.mkdir()
        try:
            size = temp.stat().st_size
            temp.replace(path / "original.pdf")
            for page in pages:
                page["image_url"] = f"/api/documents/{doc_id}/pages/{page['page']}/image"
            doc = Document(
                doc_id=doc_id, name=name, file_hash=file_hash, size_bytes=size,
                page_count=len(pages), status="processing",
                created_at=datetime.now(timezone.utc).isoformat(), pages=pages,
            )
            self.save(doc)
            return doc
        except Exception:
            rmtree(path)
            raise

    def recover(self):
        for doc in self.list_docs():
            if doc.status == "processing":
                doc.status = "failed"
                doc.error = "Processing was interrupted. Delete and re-upload this PDF to retry."
                self.save(doc)
            if doc.visual_status in ("pending", "processing"):
                doc.visual_status = "failed"
                doc.visual_error = "Visual processing was interrupted. Retry visual processing."
                self.save(doc)
            if doc.index_status in ("pending", "processing"):
                doc.index_status = "failed"
                doc.index_error = "Index creation was interrupted. Retry indexing this document."
                self.save(doc)
        for path in (self.root / "staging").glob("*.pdf"):
            path.unlink()

    def delete(self, doc_id: str):
        with self.lock:
            self.get(doc_id)
            rmtree(self.path(doc_id))
