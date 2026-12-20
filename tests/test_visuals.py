import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pymupdf
import pytest
from fastapi.testclient import TestClient
from google.genai import errors, types
from PIL import Image

from backend.config import Settings
from backend.main import create_app
from backend.parser import validate_pdf
from backend.schemas import VisualDescription
from backend.storage import Store
from backend.visuals import VisualProcessor, check_labels, describe, find_regions, request_schema, token_usage


def description():
    return {"kind": "chart", "meaningful": True, "readable": True,
            "title": "Revenue", "summary": "Q4 is highest at USD 30 million.",
            "observations": ["Q4 exceeds Q1."], "labels": ["Q1", "Q4"],
            "x_axis": "Quarter", "y_axis": "USD million", "legend": [],
            "values": [{"category": "Q4", "series": "Revenue", "value": 30,
                        "unit": "USD million", "precision": "exact", "visible_label": "30"}],
            "relationships": [], "limitations": []}


def response(data):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(parts=[types.Part(text=json.dumps(data))]))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=100, candidates_token_count=50, thoughts_token_count=20),
    )


def make_visual_pdf(path: Path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((70, 60), "Quarterly revenue", fontsize=22)
        page.insert_text((70, 90), "Revenue in USD million", fontsize=12)
        page.draw_line((90, 130), (90, 430))
        page.draw_line((90, 430), (500, 430))
        for index, value in enumerate([10, 20, 15, 30]):
            x = 120 + index * 90
            top = 430 - value * 8
            page.draw_rect(pymupdf.Rect(x, top, x + 45, 430), fill=(0.2, 0.45, 0.8))
            page.insert_text((x + 10, top - 10), str(value), fontsize=15)
            page.insert_text((x + 10, 455), f"Q{index + 1}", fontsize=13)
        page = pdf.new_page()
        page.insert_text((50, 60), "Request processing diagram", fontsize=22)
        for index, label in enumerate(["Client", "Gateway", "Database"]):
            x = 40 + index * 190
            page.draw_rect(pymupdf.Rect(x, 150, x + 130, 210))
            page.insert_text((x + 12, 185), label, fontsize=17)
            if index < 2:
                page.draw_line((x + 130, 180), (x + 190, 180))
                page.draw_polyline([(x + 180, 174), (x + 190, 180), (x + 180, 186)])
        pdf.save(path)


def visual_doc(tmp_path):
    path = tmp_path / "visuals.pdf"
    make_visual_pdf(path)
    store = Store(tmp_path / "data")
    doc = store.create(path, "visuals.pdf", "synthetic", validate_pdf(path, 100))
    folder = store.path(doc.doc_id)
    (folder / "pages").mkdir()
    with pymupdf.open(folder / "original.pdf") as pdf:
        for num, page in enumerate(pdf, 1):
            page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(folder / "pages" / f"{num}.png")
    store.save_json(folder / "content.json", [])
    doc.status = "ready"
    store.save(doc)
    return store, doc


def test_region_detection_and_crop_cache(tmp_path, monkeypatch):
    store, doc = visual_doc(tmp_path)
    regions = find_regions(store.path(doc.doc_id) / "original.pdf", [], doc.pages)
    assert {region["page"] for region in regions} == {1, 2}
    settings = Settings(_env_file=None, data_dir=store.root, gemini_api_key="unit-test")
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    client.models.generate_content.return_value = response(description())
    monkeypatch.setattr("backend.visuals.genai.Client", Mock(return_value=client))
    processor = VisualProcessor(settings)
    processor.run(store, doc.doc_id)
    done = store.get(doc.doc_id)
    assert done.visual_status == "ready"
    assert done.visual_count == len(regions)
    assert done.visual_cost_usd is None
    calls = client.models.generate_content.call_count
    processor.run(store, doc.doc_id)
    assert client.models.generate_content.call_count == calls
    content = json.loads((store.path(doc.doc_id) / "content.json").read_text())
    assert len(content) == len(regions)
    assert all(item["source"] == "gemini" and item["bbox"] for item in content)
    with Image.open(store.path(doc.doc_id) / content[0]["image_path"]) as image:
        assert 0 < image.width <= 1800 and 0 < image.height <= 1800


def test_missing_key_is_explicit(tmp_path):
    store, doc = visual_doc(tmp_path)
    VisualProcessor(Settings(_env_file=None, gemini_api_key="")).run(store, doc.doc_id)
    assert store.get(doc.doc_id).visual_status == "unavailable"
    assert store.get(doc.doc_id).visual_error


def test_exact_values_need_matching_printed_labels():
    data = description()
    data["values"][0]["visible_label"] = "20"
    with pytest.raises(ValueError):
        check_labels(VisualDescription.model_validate(data))
    data["values"][0].update(precision="unreadable", value=30, visible_label="")
    result = VisualDescription.model_validate(data)
    assert result.values[0].value is None


def test_request_schema_keeps_required_properties():
    schema = request_schema()
    assert set(schema["required"]) <= set(schema["properties"])
    assert "maxItems" not in json.dumps(schema)


def test_cost_includes_thinking_and_requires_pricing():
    settings = Settings(_env_file=None, gemini_input_usd_per_million=1, gemini_output_usd_per_million=2)
    usage = token_usage(response(description()), settings)
    assert usage["estimated_cost_usd"] == pytest.approx(0.00024)
    assert token_usage(SimpleNamespace(usage_metadata=None), settings)["estimated_cost_usd"] is None


def test_permanent_api_error_is_not_retried(tmp_path):
    path = tmp_path / "region.png"
    path.write_bytes(b"image")
    client = Mock()
    client.models.generate_content.side_effect = errors.ClientError(403, {"error": {"message": "Denied"}})
    result = describe(client, Settings(_env_file=None), path, "")
    assert result["status"] == "failed"
    assert "403" in result["error"]
    assert client.models.generate_content.call_count == 1


def test_transient_api_error_retries(tmp_path, monkeypatch):
    path = tmp_path / "region.png"
    path.write_bytes(b"image")
    client = Mock()
    client.models.generate_content.side_effect = [
        errors.ServerError(503, {"error": {"message": "Busy"}}), response(description())]
    monkeypatch.setattr("backend.visuals.sleep", lambda _: None)
    result = describe(client, Settings(_env_file=None), path, "")
    assert result["status"] == "ready"
    assert client.models.generate_content.call_count == 2


def test_visual_api_serves_only_known_regions(tmp_path):
    store, doc = visual_doc(tmp_path)
    folder = store.path(doc.doc_id)
    (folder / "regions").mkdir()
    Image.new("RGB", (50, 50), "white").save(folder / "regions" / "v1.png")
    store.save_json(folder / "visuals.json", [{"region_id": "v1", "page": 1}])
    settings = Settings(_env_file=None, data_dir=store.root, gemini_api_key="")
    with TestClient(create_app(settings)) as client:
        base = f"/api/documents/{doc.doc_id}"
        assert client.get(base + "/visuals").status_code == 200
        assert client.get(base + "/regions/v1/image").headers["content-type"] == "image/png"
        assert client.get(base + "/regions/v2/image").status_code == 404
        assert client.get(base + "/regions/original.pdf/image").status_code == 404
        assert client.post(base + "/visuals").status_code == 503


def test_visual_restart_recovery(tmp_path):
    store, doc = visual_doc(tmp_path)
    doc.visual_status = "processing"
    store.save(doc)
    store.recover()
    recovered = store.get(doc.doc_id)
    assert recovered.status == "ready"
    assert recovered.visual_status == "failed"
    assert "interrupted" in recovered.visual_error


@pytest.mark.integration
@pytest.mark.gemini
def test_real_gemini_chart_and_diagram(tmp_path):
    settings = Settings()
    if not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY is not configured; real visual test was not executed")
    store, doc = visual_doc(tmp_path)
    VisualProcessor(settings).run(store, doc.doc_id)
    done = store.get(doc.doc_id)
    assert done.visual_status == "ready", done.visual_error
    items = json.loads((store.path(doc.doc_id) / "content.json").read_text(encoding="utf-8"))
    charts = [item for item in items if item["page"] == 1 and item["type"] == "chart"]
    assert charts
    assert any(value["category"] == "Q4" and value["value"] == 30 and value["precision"] == "exact"
               for item in charts for value in item["description"]["values"])
    relations = [relation for item in items if item["page"] == 2
                 for relation in item["description"]["relationships"]]
    assert any("client" in relation["source"].lower() and "gateway" in relation["target"].lower() for relation in relations)
    assert any("gateway" in relation["source"].lower() and "database" in relation["target"].lower() for relation in relations)
    assert done.visual_usage and all(call["input_tokens"] is not None for call in done.visual_usage)
