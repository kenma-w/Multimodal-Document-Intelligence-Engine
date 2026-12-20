import json
import time
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.config import ROOT, Settings
from backend.main import create_app
from backend.parser import validate_pdf
from backend.retrieval import IndexUnavailable, Retriever, bm25, make_lexical, terms
from backend.storage import Store


def test_lexical_identifiers_and_numbers():
    chunks = [{"embedding_text": text} for text in [
        "Invoice INV-2042 total INR 4,500", "Invoice INV-2043 total INR 900"]]
    lexical = make_lexical(chunks)
    scores = bm25("What is INV-2042 for 4500?", lexical)
    assert sorted(scores, key=scores.get, reverse=True)[0] == 0
    assert "inv-2042" in terms("INV-2042")
    assert "4500" in terms("4,500")
    assert "a" in terms("Product A")
    assert bm25("unrelated meteorite", lexical) == {}


def test_chunks_do_not_join_columns():
    first = {"type": "text", "page": 1, "heading": "Report", "evidence": [{"id": "a", "bbox": [40, 80, 260, 150]}]}
    second = {"type": "text", "page": 1, "heading": "Report", "evidence": [{"id": "b", "bbox": [320, 80, 540, 150]}]}
    assert not Retriever.can_join(first, second)
    second["evidence"][0]["bbox"] = [40, 160, 260, 200]
    assert Retriever.can_join(first, second)


@pytest.fixture(scope="module")
def retriever():
    obj = Retriever(Settings(_env_file=None, data_dir=ROOT / "data", gemini_api_key=""))
    obj.get_model()
    return obj


def record(text, page=1, kind="text", **extra):
    return {"page": page, "type": kind, "text": text, "heading": "",
            "bbox": [40, 40, 550, 400], "source": "docling", **extra}


def make_doc(tmp_path: Path, records: list[dict]):
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "source.pdf"
    count = max((item["page"] for item in records), default=1)
    with pymupdf.open() as pdf:
        for page_num in range(1, count + 1):
            page = pdf.new_page()
            text = "\n\n".join(item["text"] for item in records if item["page"] == page_num)
            page.insert_textbox(pymupdf.Rect(40, 40, 550, 800), text, fontsize=10)
        pdf.save(path)
    store = Store(tmp_path / "data")
    doc = store.create(path, "source.pdf", "fixture", validate_pdf(path, 100))
    for num, item in enumerate(records, 1):
        item.update(doc_id=doc.doc_id, id=f"{doc.doc_id}-c{num}")
    store.save_json(store.path(doc.doc_id) / "content.json", records)
    doc.status, doc.visual_status = "ready", "ready"
    store.save(doc)
    return store, doc


@pytest.mark.integration
def test_real_hybrid_relevance_isolation_and_restart(retriever, tmp_path):
    records = [record("Annual revenue reached INR 120 million in 2025.", 1),
               record("Operating costs were INR 80 million in 2025.", 2),
               record("Invoice INV-2042 has a total amount of INR 4,500.", 3),
               record("The Gateway receives requests from the Client and forwards them to the Database.", 4)]
    store, doc = make_doc(tmp_path / "first", records)
    retriever.build(store, doc.doc_id)
    assert store.get(doc.doc_id).index_status == "ready"
    result = retriever.search(store, doc.doc_id, "Which component handles incoming user calls?", 1, False)
    assert "Gateway" in result["results"][0]["text"]
    result = retriever.search(store, doc.doc_id, "INV-2042 4500", 1, False)
    assert result["results"][0]["page"] == 3
    assert result["results"][0]["lexical_score"] > 0
    assert all(e["id"] in {item["id"] for item in records} for r in result["results"] for e in r["evidence"])
    restarted = Retriever(retriever.settings)
    restarted.model, restarted.revision = retriever.model, retriever.revision
    assert restarted.search(store, doc.doc_id, "annual turnover", 1, False)["results"][0]["page"] == 1
    other_store, other = make_doc(tmp_path / "second", [record("The confidential passphrase is BLUE-RAVEN.")])
    retriever.build(other_store, other.doc_id)
    result = retriever.search(store, doc.doc_id, "BLUE-RAVEN", 2, False)
    assert all(r["doc_id"] == doc.doc_id and "BLUE-RAVEN" not in r["text"] for r in result["results"])


@pytest.mark.integration
def test_rebuild_reuses_embeddings_and_detects_stale_content(retriever, tmp_path, monkeypatch):
    store, doc = make_doc(tmp_path, [record("Revenue rose to INR 120 million.")])
    retriever.build(store, doc.doc_id)
    path = store.path(doc.doc_id) / "index.json"
    original = path.read_bytes()
    monkeypatch.setattr(retriever, "encode", lambda _: pytest.fail("Unchanged content regenerated embeddings"))
    retriever.build(store, doc.doc_id)
    assert path.read_bytes() == original
    content = store.path(doc.doc_id) / "content.json"
    data = json.loads(content.read_text())
    data[0]["text"] = "Revenue rose to INR 150 million."
    store.save_json(content, data)
    with pytest.raises(IndexUnavailable):
        retriever.search(store, doc.doc_id, "revenue")


@pytest.mark.integration
def test_corrupt_index_is_rejected(retriever, tmp_path):
    store, doc = make_doc(tmp_path, [record("Revenue reached INR 120 million.")])
    retriever.build(store, doc.doc_id)
    folder = store.path(doc.doc_id)
    manifest = json.loads((folder / "index.json").read_text())
    (folder / "indexes" / manifest["generation"] / "vectors.faiss").write_bytes(b"corrupted")
    with pytest.raises(IndexUnavailable):
        retriever.search(store, doc.doc_id, "revenue")


@pytest.mark.integration
def test_long_text_keeps_offsets_and_embedding_budget(retriever, tmp_path):
    text = "Early context about retail operations. " * 90 + "Final identifier is TAIL-9988."
    store, doc = make_doc(tmp_path, [record(text, heading="Retail report")])
    chunks = retriever.chunks(json.loads((store.path(doc.doc_id) / "content.json").read_text()), doc)
    assert len(chunks) > 1
    assert "TAIL-9988" in chunks[-1]["text"]
    for chunk in chunks:
        part = chunk["evidence"][0]
        assert text[part["char_start"]:part["char_end"]] == part["text"]
        assert len(retriever.model.tokenizer.encode(chunk["embedding_text"])) <= retriever.model.max_seq_length
    retriever.build(store, doc.doc_id)
    assert "TAIL-9988" in retriever.search(store, doc.doc_id, "TAIL-9988", 1, False)["results"][0]["text"]


@pytest.mark.integration
def test_empty_content_returns_no_matches(retriever, tmp_path):
    store, doc = make_doc(tmp_path, [])
    retriever.build(store, doc.doc_id)
    assert store.get(doc.doc_id).index_status == "ready"
    assert retriever.search(store, doc.doc_id, "unavailable")["results"] == []


@pytest.mark.integration
def test_table_cells_headers_and_continuation_context(retriever, tmp_path):
    def cell(text, row, col, header=False, **extra):
        return {"text": text, "row": row, "col": col, "row_span": 1, "col_span": 1,
                "column_header": header, "row_header": False, "row_section": False,
                "page": 1, "bbox": None, "column_headers": ["Sales", "2025"], **extra}

    first = record("Region | Sales 2025\nNorth | 120", kind="table", table={
        "num_rows": 2, "num_cols": 2, "cells": [cell("Region", 0, 0, True), cell("2025", 0, 1, True),
        cell("North", 1, 0), cell("120", 1, 1)], "source_pages": [1]})
    second = record("Region | Sales 2025\nSouth | 90", 2, kind="table", table={
        "num_rows": 2, "num_cols": 2, "cells": [cell("Region", 0, 0, True, page=2), cell("2025", 0, 1, True, page=2),
        cell("South", 1, 0, page=2), cell("90", 1, 1, page=2)], "source_pages": [2]})
    store, doc = make_doc(tmp_path, [first, second])
    second["table"]["possible_continuation_of"] = first["id"]
    store.save_json(store.path(doc.doc_id) / "content.json", [first, second])
    retriever.build(store, doc.doc_id)
    result = retriever.search(store, doc.doc_id, "North 2025 sales", 1)
    assert {chunk["page"] for chunk in result["results"]} == {1, 2}
    cells = result["results"][0]["evidence"][0]["table"]["cells"]
    assert any(c["text"] == "120" and c["column_headers"] == ["Sales", "2025"] for c in cells)
    assert result["results"][1]["match"] == "context"


@pytest.mark.integration
def test_large_tables_split_by_rows_without_cutting_spans(retriever, tmp_path):
    cells = [{"text": "Region", "row": 0, "col": 0, "row_span": 1, "col_span": 1,
              "column_header": True, "row_header": False, "page": 1, "column_headers": ["Region"]}]
    for row in range(1, 51):
        cells.append({"text": f"Region-{row}", "row": row, "col": 0, "row_span": 2 if row == 1 else 1,
                      "col_span": 1, "column_header": False, "row_header": True, "page": 1, "column_headers": ["Region"]})
        cells.append({"text": str(row * 100), "row": row, "col": 1, "row_span": 1, "col_span": 1,
                      "column_header": False, "row_header": False, "page": 1, "column_headers": ["Sales 2025"]})
    cells = [cell for cell in cells if not (cell["row"] == 2 and cell["col"] == 0)]
    text = "Region Sales 2025 " + " ".join(cell["text"] for cell in cells)
    item = record(text, kind="table", table={"num_rows": 51, "num_cols": 2, "cells": cells, "source_pages": [1]})
    store, doc = make_doc(tmp_path, [item])
    parts = retriever.table_parts(item)
    assert len(parts) > 1
    assert parts[0]["table"]["row_range"] == [1, 3]
    assert all(any(c["column_header"] for c in part["table"]["cells"]) for part in parts)
    retriever.build(store, doc.doc_id)
    result = retriever.search(store, doc.doc_id, "Region-50 5000", 1, False)
    assert any(cell["text"] == "5000" for cell in result["results"][0]["evidence"][0]["table"]["cells"])


@pytest.mark.integration
def test_search_api_and_reindex(retriever, tmp_path):
    store, doc = make_doc(tmp_path, [record("The invoice INV-2042 totals INR 4500.")])
    settings = retriever.settings.model_copy(update={"data_dir": store.root})
    with TestClient(create_app(settings)) as client:
        client.app.state.retriever.model = retriever.model
        client.app.state.retriever.revision = retriever.revision
        base = f"/api/documents/{doc.doc_id}"
        assert client.post(base + "/search", json={"query": "invoice"}).status_code == 409
        assert client.post(base + "/index").status_code == 202
        for _ in range(100):
            data = client.get(base).json()
            if data["index_status"] not in ("pending", "processing"):
                break
            time.sleep(0.05)
        assert data["index_status"] == "ready", data["index_error"]
        result = client.post(base + "/search", json={"query": "INV-2042", "top_k": 1})
        assert result.status_code == 200
        assert result.json()["results"][0]["evidence"][0]["doc_id"] == doc.doc_id
        assert client.post(base + "/search", json={"query": "   "}).status_code == 422
        assert client.post(base + "/search", json={"query": "invoice", "top_k": 0}).status_code == 422
        assert client.post("/api/documents/invalid/search", json={"query": "invoice"}).status_code == 404
