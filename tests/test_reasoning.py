from types import SimpleNamespace
from unittest.mock import Mock

import pymupdf
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from backend.calculations import EvidenceError, calculate, number, numbers, unit_info, validate_unit
from backend.config import ROOT, Settings
from backend.main import create_app
from backend.parser import validate_pdf
from backend.reasoning import ModelError, Reasoner, checked_bbox, make_context, validate_citation
from backend.schemas import AnswerPlan, Calculation, Citation, Claim, Verification
from backend.storage import Store


def operand(value, unit="", i=1, **extra):
    return {"id": f"o{i}", "label": f"Value {i}", "evidence_id": f"e{i}", "quote": str(value),
            "value": str(value), "unit": unit, "row": None, "col": None, "visual_index": None, **extra}


def run_calc(operation, pairs):
    operands = [operand(value, unit, i) for i, (value, unit) in enumerate(pairs, 1)]
    plan = Calculation(label="Result", operands=operands, steps=[{"operation": operation, "inputs": [o["id"] for o in operands]}])
    values = []
    for item in plan.operands:
        dimension, scale = unit_info(item.unit)
        values.append({"id": item.id, "label": item.label, "value": number(item.value), "unit": item.unit,
                       "dimension": dimension, "scale": scale, "approximate": False, "used": {item.id}})
    return calculate(plan, values)


@pytest.mark.parametrize("op,pairs,result,unit", [
    ("sum", [(10, "INR"), (5, "INR")], "15", "INR"),
    ("subtract", [(120, "INR million"), (80, "INR million")], "40", "INR million"),
    ("multiply", [(2, "INR"), (3, "")], "6", "INR"),
    ("divide", [(10, "INR"), (2, "")], "5", "INR"),
    ("divide", [(10, "INR"), (5, "INR")], "2", ""),
    ("average", [(10, "USD"), (20, "USD")], "15", "USD"),
    ("percent", [(18, "INR"), (24, "INR")], "75", "%"),
    ("percent_change", [(18, "INR"), (24, "INR")], "33.333333", "%"),
    ("min", [(10, ""), (20, "")], "10", ""),
    ("max", [(10, ""), (20, "")], "20", ""),
    ("compare", [(20, "USD"), (10, "USD")], "1", ""),
    ("sum", [(12, "INR lakh"), (1, "INR million")], "22", "INR lakh"),
    ("multiply", [(20, "%"), (100, "INR")], "20", "INR"),
])
def test_calculations(op, pairs, result, unit):
    actual = run_calc(op, pairs)
    assert actual["result"] == result
    assert actual["unit"] == unit


def test_multi_step_profit_margin():
    plan = Calculation(label="Profit margin", operands=[operand(120, "INR million", 1), operand(80, "INR million", 2)],
        steps=[{"operation": "subtract", "inputs": ["o1", "o2"]}, {"operation": "percent", "inputs": ["s1", "o1"]}])
    values = [{"id": f"o{i}", "label": f"Value {i}", "value": number(str(value)),
               "unit": "INR million", "dimension": "INR", "scale": number("1000000"),
               "approximate": False, "used": {f"o{i}"}} for i, value in enumerate([120, 80], 1)]
    assert calculate(plan, values)["result"] == "33.333333"


@pytest.mark.parametrize("op,pairs", [
    ("divide", [(10, "INR"), (0, "")]),
    ("sum", [(10, "USD"), (5, "INR")]),
    ("multiply", [(10, "USD"), (5, "INR")]),
])
def test_invalid_arithmetic(op, pairs):
    with pytest.raises(EvidenceError):
        run_calc(op, pairs)


def test_units_and_nonfinite_numbers():
    with pytest.raises(EvidenceError):
        validate_unit("USD million", "INR 120 million")
    with pytest.raises(EvidenceError):
        validate_unit("million", "INR 120 million")
    with pytest.raises(EvidenceError):
        validate_unit("INR", "INR 120 million")
    for value in ["NaN", "Infinity", "1e999999"]:
        with pytest.raises(EvidenceError):
            number(value)
    assert numbers("The value is 120.50. The year is 2025.") == [number("120.50"), number("2025")]
    assert numbers("INR24lakhs and Rs.120.") == [number("24"), number("120")]


@pytest.fixture
def case(tmp_path, monkeypatch):
    texts = ["Revenue reached INR 120 million in 2025.", "Operating expenses were INR 80 million in 2025."]
    path = tmp_path / "source.pdf"
    with pymupdf.open() as pdf:
        for text in texts:
            pdf.new_page().insert_text((50, 80), text)
        pdf.save(path)
    store = Store(tmp_path / "data")
    doc = store.create(path, "source.pdf", "fixture", validate_pdf(path, 100))
    sources = [{"id": f"e{i}", "doc_id": doc.doc_id, "page": i, "type": "text", "source": "docling",
                "text": text, "heading": "", "bbox": [40, 40, 550, 100]} for i, text in enumerate(texts, 1)]
    store.save_json(store.path(doc.doc_id) / "content.json", sources)
    doc.status, doc.visual_status, doc.index_status = "ready", "ready", "ready"
    store.save(doc)
    results = [{"evidence": [{**source, "char_start": 0, "char_end": len(source["text"])}]} for source in sources]
    retriever = SimpleNamespace(search=Mock(return_value={"results": results, "warnings": []}))
    settings = Settings(_env_file=None, data_dir=store.root, gemini_api_key="unit-test")
    reasoner = Reasoner(settings, retriever)
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    monkeypatch.setattr("backend.reasoning.genai.Client", Mock(return_value=client))
    return store, doc, results, reasoner


def profit_plan():
    return AnswerPlan(status="sufficient", claims=[], calculation={
        "label": "Profit", "operands": [
            operand(120, "INR million", 1, label="Revenue", evidence_id="e1", quote="INR 120 million"),
            operand(80, "INR million", 2, label="Operating expenses", evidence_id="e2", quote="INR 80 million")],
        "steps": [{"operation": "subtract", "inputs": ["o1", "o2"]}]},
        clarification="", missing_queries=[])


def test_cross_page_profit_has_validated_inputs(case, monkeypatch):
    store, doc, _, reasoner = case
    generate = Mock(side_effect=[profit_plan(), Verification(supported=True, contradictory=False, reason="Supported")])
    monkeypatch.setattr(reasoner, "generate", generate)
    answer = reasoner.ask(store, doc.doc_id, "What is profit?")
    assert answer.evidence_status == "sufficient"
    assert answer.source_pages == [1, 2]
    assert answer.calculation["result"] == "40"
    assert "40 INR million" in answer.answer
    assert {e["id"] for e in answer.evidence} == {"e1", "e2"}
    assert generate.call_count == 2


def test_calculation_ignores_model_generated_prose(case, monkeypatch):
    store, doc, _, reasoner = case
    plan = profit_plan()
    plan.claims = [Claim(text="Unsupported amount 999999.", citations=[Citation(
        evidence_id="invented", quote="999999", row=None, col=None)])]
    generate = Mock(side_effect=[plan, Verification(supported=True, contradictory=False, reason="Supported")])
    monkeypatch.setattr(reasoner, "generate", generate)
    result = reasoner.ask(store, doc.doc_id, "What is profit?")
    assert result.evidence_status == "sufficient"
    assert "40" in result.answer and "999999" not in result.answer
    assert "999999" not in generate.call_args.args[3]["proposed_answer"]


@pytest.mark.parametrize("kind", ["id", "quote", "number", "unit"])
def test_invalid_evidence_never_returns_supported_answer(case, monkeypatch, kind):
    store, doc, _, reasoner = case
    plan = profit_plan()
    bad = plan.calculation.operands[0]
    if kind == "id":
        bad.evidence_id = "invented"
    elif kind == "quote":
        bad.quote = "Revenue was 999"
    elif kind == "number":
        bad.value = "999"
    else:
        bad.unit = "USD million"
    monkeypatch.setattr(reasoner, "generate", Mock(side_effect=[plan, plan]))
    answer = reasoner.ask(store, doc.doc_id, "What is profit?")
    assert answer.evidence_status == "insufficient"
    assert answer.source_pages == [] and answer.evidence == []


def test_missing_evidence_triggers_bounded_targeted_retrieval(case, monkeypatch):
    store, doc, _, reasoner = case
    missing = AnswerPlan(status="insufficient", claims=[], calculation=None, clarification="", missing_queries=["operating expenses"])
    monkeypatch.setattr(reasoner, "generate", Mock(side_effect=[missing, profit_plan(), Verification(supported=True, contradictory=False, reason="Supported")]))
    answer = reasoner.ask(store, doc.doc_id, "Profit?")
    assert answer.evidence_status == "sufficient"
    assert reasoner.retriever.search.call_count == 2


def test_failed_support_check_abstains(case, monkeypatch):
    store, doc, _, reasoner = case
    monkeypatch.setattr(reasoner, "generate", Mock(side_effect=[profit_plan(), Verification(supported=False, contradictory=False, reason="Wrong scope")]))
    assert reasoner.ask(store, doc.doc_id, "Profit?").evidence_status == "insufficient"


def test_citation_existence_does_not_prove_relevance(case, monkeypatch):
    store, doc, _, reasoner = case
    plan = AnswerPlan(status="sufficient", claims=[{"text": "Revenue reached INR 120 million in 2025.",
        "citations": [{"evidence_id": "e1", "quote": "Revenue reached INR 120 million in 2025.", "row": None, "col": None}]}],
        calculation=None, clarification="", missing_queries=[])
    monkeypatch.setattr(reasoner, "generate", Mock(side_effect=[plan, Verification(supported=False, contradictory=False, reason="Does not answer the CEO question")]))
    assert reasoner.ask(store, doc.doc_id, "Who is the CEO?").evidence_status == "insufficient"


@pytest.mark.parametrize("value,status", [(120, "sufficient"), (99, "insufficient")])
def test_table_claim_uses_header_year_and_selected_cell(case, monkeypatch, value, status):
    store, doc, _, reasoner = case
    cells = [{"text": text, "row": row, "col": col, "row_span": 1, "col_span": 1,
              "page": 1, "column_header": row == 0, "row_header": col == 0}
             for row, values in enumerate([["Region", "2024", "2025"], ["North", "99", "120"]])
             for col, text in enumerate(values)]
    source = {"id": "table1", "doc_id": doc.doc_id, "page": 1, "type": "table", "source": "docling",
              "text": "Region 2024 2025 North 99 120", "bbox": [40, 40, 550, 100],
              "table": {"num_rows": 2, "num_cols": 3, "cells": cells, "source_pages": [1]}}
    store.save_json(store.path(doc.doc_id) / "content.json", [source])
    reasoner.retriever.search.return_value = {"results": [{"evidence": [{**source, "text_origin": "table_cells"}]}], "warnings": []}
    plan = AnswerPlan(status="sufficient", claims=[{"text": f"North sales in 2025 were {value}.",
        "citations": [{"evidence_id": "table1", "quote": "120", "row": 1, "col": 2}]}],
        calculation=None, clarification="", missing_queries=[])
    generate = Mock(side_effect=lambda _, schema, *args: plan if schema is AnswerPlan else
                    Verification(supported=True, contradictory=False, reason="Year and value agree"))
    monkeypatch.setattr(reasoner, "generate", generate)
    actual = reasoner.ask(store, doc.doc_id, "What were North sales in 2025?")
    assert actual.evidence_status == status
    assert generate.call_count == 2
    if status == "sufficient":
        assert any(cell["text"] == "2025" for cell in actual.evidence[0]["cells"])


def test_malformed_model_output_is_a_processing_error(case, monkeypatch):
    _, _, _, reasoner = case
    client = Mock()
    client.models.generate_content.return_value = types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="not JSON")]))])
    monkeypatch.setattr("backend.reasoning.sleep", lambda _: None)
    with pytest.raises(ModelError) as failure:
        reasoner.generate(client, AnswerPlan, "system", {}, {}, [])
    assert failure.value.status == 502
    assert client.models.generate_content.call_count == reasoner.settings.gemini_attempts


def test_missing_key_and_busy_capacity_are_explicit(case):
    store, doc, _, reasoner = case
    blank = Reasoner(Settings(_env_file=None, gemini_api_key=""), reasoner.retriever)
    with pytest.raises(ModelError) as failure:
        blank.ask(store, doc.doc_id, "Profit?")
    assert failure.value.status == 503
    for _ in range(reasoner.settings.answer_concurrency):
        reasoner.slots.acquire()
    try:
        with pytest.raises(ModelError) as failure:
            reasoner.ask(store, doc.doc_id, "Profit?")
        assert failure.value.status == 429
    finally:
        for _ in range(reasoner.settings.answer_concurrency):
            reasoner.slots.release()


def test_ambiguity_and_empty_retrieval(case, monkeypatch):
    store, doc, _, reasoner = case
    plan = AnswerPlan(status="ambiguous", claims=[], calculation=None, clarification="Which year do you mean?", missing_queries=[])
    monkeypatch.setattr(reasoner, "generate", Mock(return_value=plan))
    assert reasoner.ask(store, doc.doc_id, "How much?").evidence_status == "ambiguous"
    reasoner.retriever.search.return_value = {"results": [], "warnings": []}
    answer = reasoner.ask(store, doc.doc_id, "Unavailable information?")
    assert answer.evidence_status == "insufficient"
    assert answer.estimated_cost_usd == 0
    assert reasoner.ask(store, doc.doc_id, "What is the value?").evidence_status == "ambiguous"


def test_explicit_visual_question_requires_an_image(case, monkeypatch):
    store, doc, _, reasoner = case
    generate = Mock()
    monkeypatch.setattr(reasoner, "generate", generate)
    answer = reasoner.ask(store, doc.doc_id, "What does the chart show?")
    assert answer.evidence_status == "insufficient"
    assert not generate.called


def test_bbox_and_provenance_are_checked(case):
    store, doc, results, reasoner = case
    source = {"doc_id": doc.doc_id, "page": 1, "bbox": [0, 0, 9999, 9999]}
    with pytest.raises(EvidenceError):
        checked_bbox(source, doc)
    context, _ = make_context(store, doc, results, reasoner.settings)
    with pytest.raises(EvidenceError):
        validate_citation(Citation(evidence_id="unknown", quote="120", row=None, col=None), context, doc)


def test_provider_failure_is_not_insufficient_evidence(case, monkeypatch):
    store, doc, _, reasoner = case
    monkeypatch.setattr(reasoner, "generate", Mock(side_effect=ModelError(504, "Provider timeout")))
    with pytest.raises(ModelError) as failure:
        reasoner.ask(store, doc.doc_id, "Profit?")
    assert failure.value.status == 504


def test_ask_api_contract_and_validation(case, monkeypatch):
    store, doc, _, reasoner = case
    with TestClient(create_app(reasoner.settings)) as client:
        client.app.state.reasoner = reasoner
        monkeypatch.setattr(reasoner, "generate", Mock(side_effect=[profit_plan(), Verification(supported=True, contradictory=False, reason="Supported")]))
        base = f"/api/documents/{doc.doc_id}/ask"
        result = client.post(base, json={"question": "Profit?"})
        assert result.status_code == 200
        assert result.json()["source_pages"] == [1, 2]
        assert client.post(base, json={"question": "  "}).status_code == 422
        assert client.post("/api/documents/invalid/ask", json={"question": "Profit?"}).status_code == 404
        monkeypatch.setattr(reasoner, "generate", Mock(side_effect=ModelError(504, "Provider timeout")))
        assert client.post(base, json={"question": "Profit?"}).status_code == 504


@pytest.mark.integration
@pytest.mark.gemini
def test_real_answering_pipeline(tmp_path):
    from backend.parser import Parser
    from backend.retrieval import Retriever
    from backend.visuals import VisualProcessor

    settings = Settings()
    if not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY is not configured; real answer test was not executed")
    settings = settings.model_copy(update={"data_dir": ROOT / "data"})
    path = tmp_path / "finance.pdf"
    with pymupdf.open() as pdf:
        for text in ["Annual financial report\nRevenue reached INR 120 million in 2025.",
                     "Operating cost report\nOperating expenses were INR 80 million in 2025."]:
            pdf.new_page().insert_text((50, 80), text, fontsize=14)
        pdf.save(path)
    store = Store(tmp_path / "store")
    doc = store.create(path, "finance.pdf", "generated", validate_pdf(path, 100))
    Parser(settings).run(store, doc.doc_id)
    assert store.get(doc.doc_id).status == "ready"
    VisualProcessor(settings).run(store, doc.doc_id)
    retriever = Retriever(settings)
    retriever.build(store, doc.doc_id)
    assert store.get(doc.doc_id).index_status == "ready"
    reasoner = Reasoner(settings, retriever)
    result = reasoner.ask(store, doc.doc_id, "What is the profit in 2025, calculated as revenue minus operating expenses?")
    assert result.evidence_status == "sufficient", result.warnings
    assert result.calculation["result"] == "40"
    assert result.source_pages == [1, 2]
    missing = reasoner.ask(store, doc.doc_id, "Who is the company's CEO?")
    assert missing.evidence_status == "insufficient"
    assert missing.evidence == [] and missing.source_pages == []
    ambiguous = reasoner.ask(store, doc.doc_id, "What is the value?")
    assert ambiguous.evidence_status == "ambiguous"
