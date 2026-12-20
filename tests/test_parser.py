import json
from pathlib import Path

import pymupdf
import pytest

from backend.config import ROOT, Settings
from backend.parser import Parser, box_values, link_tables, validate_pdf
from backend.storage import Store


def test_bbox_origin_and_bounds():
    from docling_core.types.doc import BoundingBox, CoordOrigin

    box = BoundingBox(l=-10, t=180, r=120, b=150, coord_origin=CoordOrigin.BOTTOMLEFT)
    assert box_values(box, 100, 200) == [0, 20, 100, 50]


def test_possible_continuation_keeps_tables_separate():
    def table(page, top, bottom, text):
        return {"id": str(page), "page": page, "type": "table", "bbox": [20, top, 400, bottom],
                "table": {"num_cols": 2, "cells": [{"col": 0, "col_span": 1, "column_header": True, "text": text}]}}

    items = [table(1, 600, 810, "Region"), table(2, 20, 300, "Region"), table(3, 20, 300, "Other")]
    link_tables(items, {num: {"height": 842} for num in range(1, 4)})
    assert items[1]["table"]["possible_continuation_of"] == "1"
    assert "possible_continuation_of" not in items[2]["table"]
    assert len(items) == 3


def make_layout(path: Path):
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 60), "Regional sales report", fontsize=20)
        page.insert_textbox(pymupdf.Rect(50, 100, 270, 240),
            "LEFT COLUMN\nRevenue reached INR 120 million.\nNorth region grew steadily.\nCustomer demand increased.", fontsize=12)
        page.insert_textbox(pymupdf.Rect(320, 100, 540, 240),
            "RIGHT COLUMN\nCosts were INR 80 million.\nSouth region opened two stores.\nOperating expenses declined.", fontsize=12)
        page.insert_htmlbox(pymupdf.Rect(50, 300, 540, 600),
            '<table style="border-collapse:collapse;width:100%;font-size:16px">'
            '<tr><th rowspan="2">Region</th><th colspan="2">Sales</th></tr>'
            '<tr><th>2024</th><th>2025</th></tr>'
            '<tr><td>North</td><td>100</td><td>120</td></tr>'
            '<tr><td>South</td><td>70</td><td>90</td></tr></table>',
            css='td,th {border:1px solid black;padding:12px;}')
        pdf.save(path)


def make_scan(path: Path):
    with pymupdf.open() as source:
        page = source.new_page()
        page.insert_text((60, 100), "SCANNED INVOICE", fontsize=24)
        page.insert_text((60, 155), "Invoice number: INV-2042", fontsize=18)
        page.insert_text((60, 200), "Total amount: INR 4500", fontsize=18)
        image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    with pymupdf.open() as pdf:
        pdf.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), stream=image)
        pdf.save(path)


def make_multipage(path: Path):
    with pymupdf.open() as pdf:
        for num, region, value in [(1, "North", 120), (2, "South", 90), (3, "West", 70)]:
            page = pdf.new_page()
            top = 640 if num == 1 else 30
            page.insert_htmlbox(pymupdf.Rect(50, top, 540, 830),
                '<table style="border-collapse:collapse;width:100%;font-size:18px">'
                '<tr><th>Region</th><th>Revenue</th></tr>'
                f'<tr><td>{region}</td><td>{value}</td></tr></table>',
                css='td,th {border:1px solid black;padding:14px;}')
        pdf.save(path)


@pytest.fixture(scope="module")
def extracted(tmp_path_factory):
    root = tmp_path_factory.mktemp("real-parser")
    # Keep model weights in the project cache across test runs.
    settings = Settings(_env_file=None, data_dir=ROOT / "data", parse_timeout_seconds=600)
    parser = Parser(settings)
    store = Store(root / "data")
    results = {}
    for name, make in [("layout", make_layout), ("scan", make_scan), ("multipage", make_multipage)]:
        path = root / f"{name}.pdf"
        make(path)
        doc = store.create(path, f"{name}.pdf", name, validate_pdf(path, 100))
        parser.run(store, doc.doc_id)
        doc = store.get(doc.doc_id)
        assert doc.status == "ready", doc.error
        items = json.loads((store.path(doc.doc_id) / "content.json").read_text(encoding="utf-8"))
        results[name] = (doc, items, store.path(doc.doc_id))
    return results


@pytest.mark.integration
def test_real_layout_and_merged_table(extracted):
    doc, items, folder = extracted["layout"]
    text = "\n".join(item["text"] for item in items)
    assert "Revenue reached INR 120 million" in text
    assert "Costs were INR 80 million" in text
    assert text.index("Customer demand increased") < text.index("RIGHT COLUMN")
    assert not any("LEFT COLUMN" in item["text"] and "RIGHT COLUMN" in item["text"] for item in items)
    tables = [item["table"] for item in items if item["type"] == "table"]
    assert tables
    cells = [cell for table in tables for cell in table["cells"]]
    assert any(cell["col_span"] == 2 and "Sales" in cell["text"] for cell in cells)
    assert any(cell["text"] == "120" and "2025" in cell["column_headers"] for cell in cells)
    assert all(cell["page"] == 1 for cell in cells)
    assert (folder / "pages" / "1.png").is_file()
    assert all(item["doc_id"] == doc.doc_id and item["page"] == 1 for item in items)


@pytest.mark.integration
def test_real_scanned_page(extracted):
    doc, items, _ = extracted["scan"]
    assert doc.pages[0].needs_ocr
    text = " ".join(item["text"] for item in items)
    assert "INV-2042" in text
    assert "4500" in text
    assert any(item["bbox"] for item in items if item["type"] == "text")


@pytest.mark.integration
def test_real_multipage_tables(extracted):
    _, items, _ = extracted["multipage"]
    tables = [item for item in items if item["type"] == "table"]
    assert [table["page"] for table in tables] == [1, 2, 3]
    assert tables[1]["table"]["possible_continuation_of"] == tables[0]["id"]
    assert "possible_continuation_of" not in tables[2]["table"]
    for table in tables:
        assert all(cell["page"] == table["page"] for cell in table["table"]["cells"])
