import time
from threading import Event

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.parser import Parser, validate_pdf
from backend.retrieval import Retriever


@pytest.fixture(autouse=True)
def local_index(monkeypatch):
    def build(self, store, doc_id):
        doc = store.get(doc_id)
        doc.index_status = "ready"
        store.save(doc)

    monkeypatch.setattr(Retriever, "build", build)


def make_pdf(pages=1):
    with pymupdf.open() as pdf:
        for _ in range(pages):
            page = pdf.new_page()
            page.insert_text((60, 80), "Revenue was INR 120 million in 2025.")
        return pdf.tobytes()


@pytest.fixture
def client(tmp_path, monkeypatch):
    def parse(self, store, doc_id):
        doc = store.get(doc_id)
        doc.status = "ready"
        store.save(doc)

    monkeypatch.setattr(Parser, "run", parse)
    settings = Settings(_env_file=None, data_dir=tmp_path / "data", max_pages=2, max_file_size_mb=1)
    with TestClient(create_app(settings)) as client:
        yield client


def upload(client, data=None):
    return client.post("/api/documents", files={"file": ("report.pdf", make_pdf() if data is None else data, "application/pdf")})


def wait_ready(client, doc_id):
    for _ in range(100):
        doc = client.get(f"/api/documents/{doc_id}").json()
        if doc["status"] == "failed" or (doc["status"] == "ready" and doc["index_status"] not in ("pending", "processing")):
            return doc
        time.sleep(0.01)
    pytest.fail("Ingestion did not finish")


def test_upload_duplicate_download_delete(client):
    data = make_pdf()
    response = upload(client, data)
    assert response.status_code == 202
    doc = wait_ready(client, response.json()["doc_id"])
    assert doc["status"] == "ready"
    assert doc["page_count"] == 1
    assert doc["pages"][0]["width"] == 595
    duplicate = upload(client, data)
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["doc_id"] == doc["doc_id"]
    assert len(client.get("/api/documents").json()) == 1
    base = f"/api/documents/{doc['doc_id']}"
    assert client.get(base + "/file").content == data
    assert client.get(base + "/pages/0/image").status_code == 404
    assert client.delete(base).status_code == 204
    assert client.get(base).status_code == 404
    assert not list((client.app.state.settings.data_dir / "staging").iterdir())


@pytest.mark.parametrize("data", [b"", b"not a PDF", b"%PDF-1.7\ncorrupted", make_pdf(3)])
def test_invalid_pdfs(client, data):
    assert upload(client, data).status_code == 422
    assert client.get("/api/documents").json() == []


def test_encrypted_pdf(client):
    with pymupdf.open(stream=make_pdf(), filetype="pdf") as pdf:
        data = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
    assert upload(client, data).status_code == 422


def test_file_limits_and_type(client):
    assert upload(client, b"x" * (1024 * 1024 + 1)).status_code == 413
    response = client.post("/api/documents", files={"file": ("report.txt", b"hello", "text/plain")})
    assert response.status_code == 415
    assert not list((client.app.state.settings.data_dir / "staging").iterdir())


def test_invalid_id(client):
    assert client.get("/api/documents/not-an-id").status_code == 404
    assert client.delete("/api/documents/not-an-id").status_code == 404


def test_metadata_survives_restart(client):
    doc_id = upload(client).json()["doc_id"]
    wait_ready(client, doc_id)
    with TestClient(create_app(client.app.state.settings)) as restarted:
        assert restarted.get(f"/api/documents/{doc_id}").json()["status"] == "ready"


def test_interrupted_job_is_failed_on_start(client):
    store = client.app.state.store
    temp = store.root / "staging" / "interrupted.pdf"
    temp.write_bytes(make_pdf())
    doc = store.create(temp, "interrupted.pdf", "hash", validate_pdf(temp, 2))
    with TestClient(create_app(client.app.state.settings)) as restarted:
        recovered = restarted.get(f"/api/documents/{doc.doc_id}").json()
        assert recovered["status"] == "failed"
        assert "interrupted" in recovered["error"]


def test_queue_is_bounded_and_health_stays_responsive(tmp_path, monkeypatch):
    started, release = Event(), Event()

    def parse(self, store, doc_id):
        started.set()
        assert release.wait(10)
        doc = store.get(doc_id)
        doc.status = "ready"
        store.save(doc)

    monkeypatch.setattr(Parser, "run", parse)
    settings = Settings(_env_file=None, data_dir=tmp_path, ingestion_queue_size=1)
    with TestClient(create_app(settings)) as client:
        try:
            first = upload(client, make_pdf()).json()
            assert started.wait(5)
            assert upload(client, make_pdf(2)).status_code == 202
            assert upload(client, make_pdf(3)).status_code == 429
            assert client.get("/health").status_code == 200
            base = f"/api/documents/{first['doc_id']}"
            assert client.delete(base).status_code == 409
            assert client.get(base + "/content").status_code == 409
            assert client.get(base + "/pages/1/image").status_code == 409
        finally:
            release.set()


def test_parser_failure_is_reported(tmp_path, monkeypatch):
    def fail(self):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(Parser, "get_converter", fail)
    settings = Settings(_env_file=None, data_dir=tmp_path)
    with TestClient(create_app(settings)) as client:
        doc = wait_ready(client, upload(client).json()["doc_id"])
        assert doc["status"] == "failed"
        assert doc["error"]
        assert "Traceback" not in doc["error"]
        assert client.get(doc["pages"][0]["image_url"]).status_code == 200
