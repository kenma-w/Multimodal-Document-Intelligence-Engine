import json
import logging

import pymupdf
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.observability import JsonFormatter
from backend.parser import validate_pdf
from backend.storage import Store


def create_doc(root):
    path = root / "sample.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 80), "A test document with enough readable text for validation.")
        pdf.save(path)
    store = Store(root / "data")
    doc = store.create(path, "sample.pdf", "fixture", validate_pdf(path, 10))
    doc.status, doc.visual_status, doc.index_status = "ready", "ready", "ready"
    store.save(doc)
    return store, doc


def test_damaged_metadata_does_not_break_other_documents(tmp_path):
    store, doc = create_doc(tmp_path)
    folder = store.root / ("a" * 32)
    folder.mkdir()
    (folder / "metadata.json").write_text("damaged")
    with TestClient(create_app(Settings(_env_file=None, data_dir=store.root))) as client:
        rows = client.get("/api/documents")
        assert rows.status_code == 200
        assert [row["doc_id"] for row in rows.json()] == [doc.doc_id]
        assert client.get(f"/api/documents/{'a' * 32}").status_code == 409


def test_missing_original_pdf_has_actionable_error(tmp_path):
    store, doc = create_doc(tmp_path)
    (store.path(doc.doc_id) / "original.pdf").unlink()
    with TestClient(create_app(Settings(_env_file=None, data_dir=store.root))) as client:
        response = client.get(f"/api/documents/{doc.doc_id}/file")
        assert response.status_code == 409
        assert "missing" in response.json()["detail"].lower()


def test_json_logs_include_metrics_without_exception_content():
    record = logging.LogRecord("backend", logging.INFO, "", 0, "answer_finished", (), None)
    record.fields = {"doc_id": "example", "latency_ms": 12.5, "input_tokens": 10, "estimated_cost_usd": None}
    data = json.loads(JsonFormatter().format(record))
    assert data["latency_ms"] == 12.5 and data["input_tokens"] == 10
    record.exc_info = (ValueError, ValueError("private document text"), None)
    output = JsonFormatter().format(record)
    assert "private document text" not in output
    assert json.loads(output)["error_type"] == "ValueError"
