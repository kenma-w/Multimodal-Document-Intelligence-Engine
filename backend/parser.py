import logging
import math
import os
import re
from pathlib import Path
from time import perf_counter

import pymupdf

from backend.config import Settings
from backend.storage import Store

log = logging.getLogger(__name__)


class InvalidPDF(ValueError):
    pass


def validate_pdf(path: Path, max_pages: int) -> list[dict]:
    try:
        data = path.read_bytes()
        if b"%PDF-" not in data[:1024]:
            raise InvalidPDF("The file is not a PDF.")
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if not pdf.is_pdf:
                raise InvalidPDF("The file is not a PDF.")
            if pdf.is_encrypted:
                raise InvalidPDF("Encrypted PDFs are not supported. Upload an unlocked copy.")
            if not len(pdf):
                raise InvalidPDF("The PDF contains no pages.")
            if len(pdf) > max_pages:
                raise InvalidPDF(f"The PDF exceeds the {max_pages}-page limit.")
            pages = []
            for num, page in enumerate(pdf, 1):
                width, height = page.rect.width, page.rect.height
                if not all(math.isfinite(n) and 0 < n <= 14400 for n in (width, height)):
                    raise InvalidPDF("The PDF contains an unsupported page size.")
                text = page.get_text().strip()
                chars = [char for char in text if not char.isspace()]
                bad = sum(char == "\ufffd" or ord(char) < 32 for char in chars)
                pages.append({
                    "page": num, "width": width, "height": height,
                    "needs_ocr": len(chars) < 32 or bad / max(1, len(chars)) > 0.1,
                    "image_url": "",
                })
            return pages
    except InvalidPDF:
        raise
    except (RuntimeError, ValueError, pymupdf.FileDataError) as exc:
        raise InvalidPDF("The PDF is corrupted or cannot be read.") from exc


def box_values(box, width: float, height: float) -> list[float] | None:
    if box is None:
        return None
    box = box.to_top_left_origin(page_height=height)
    coords = [box.l, box.t, box.r, box.b]
    if not all(math.isfinite(n) for n in coords):
        return None
    x0, y0, x1, y1 = coords
    coords = [max(0, x0), max(0, y0), min(width, x1), min(height, y1)]
    return [round(n, 2) for n in coords] if coords[0] < coords[2] and coords[1] < coords[3] else None


def link_tables(items: list[dict], pages: dict[int, dict]):
    tables = [item for item in items if item["type"] == "table"]
    for prev, cur in zip(tables, tables[1:]):
        if cur["page"] != prev["page"] + 1 or not prev["bbox"] or not cur["bbox"]:
            continue
        a, b = prev["table"], cur["table"]
        header = lambda t: [
            (c["col"], c["col_span"], " ".join(c["text"].lower().split()))
            for c in t["cells"] if c["column_header"]
        ]
        same_headers = bool(header(a)) and header(a) == header(b)
        at_edges = (
            prev["bbox"][3] >= pages[prev["page"]]["height"] * 0.8
            and cur["bbox"][1] <= pages[cur["page"]]["height"] * 0.25
        )
        if same_headers and a["num_cols"] == b["num_cols"] and at_edges:
            # Keep page tables separate; a matching layout is only a continuation candidate.
            cur["table"]["possible_continuation_of"] = prev["id"]


def split_columns(items: list[dict], path: Path) -> list[dict]:
    result = []
    with pymupdf.open(path) as pdf:
        blocks = {}
        for num, page in enumerate(pdf, 1):
            blocks[num] = [
                (pymupdf.Rect(block[:4]) * page.rotation_matrix, block[4])
                for block in page.get_text("blocks") if block[6] == 0
            ]
        for item in items:
            candidates = []
            if item["type"] == "text" and item["bbox"]:
                rect = pymupdf.Rect(item["bbox"])
                candidates = [(box, text) for box, text in blocks[item["page"]]
                    if box.get_area() and (box & rect).get_area() / box.get_area() > 0.7]
            candidates.sort(key=lambda block: (block[0].x0, block[0].y0))
            separate = any(
                a.x1 + 20 < b.x0 and min(a.y1, b.y1) - max(a.y0, b.y0) > min(a.height, b.height) * 0.3
                for a, _ in candidates for b, _ in candidates
            )
            normalize = lambda text: re.sub(r"\s+", "", text)
            if separate and normalize("".join(text for _, text in candidates)) == normalize(item["text"]):
                for box, text in candidates:
                    result.append({**item, "text": text.strip(), "bbox": list(box), "source": "pymupdf_layout"})
            else:
                result.append(item)
    for num, item in enumerate(result, 1):
        item["id"] = f"{item['doc_id']}-c{num}"
    return result


class Parser:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.converter = None

    def get_converter(self):
        if self.converter is None:
            os.environ.setdefault("HF_HOME", str(self.settings.data_dir / "models" / "huggingface"))
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
            from docling.document_converter import DocumentConverter, PdfFormatOption
            from docling.datamodel.settings import settings as docling_settings

            docling_settings.debug.profile_pipeline_timings = True

            opts = PdfPipelineOptions(
                do_ocr=True,
                ocr_options=RapidOcrOptions(
                    backend="onnxruntime", lang=["en"], replace_broken_text_layer=True,
                ),
                do_table_structure=True,
                document_timeout=self.settings.parse_timeout_seconds,
            )
            opts.table_structure_options.do_cell_matching = True
            self.converter = DocumentConverter(
                allowed_formats=[InputFormat.PDF],
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)},
            )
        return self.converter

    def run(self, store: Store, doc_id: str):
        started = perf_counter()
        doc = store.get(doc_id)
        folder = store.path(doc_id)
        try:
            render_started = perf_counter()
            (folder / "pages").mkdir(exist_ok=True)
            with pymupdf.open(folder / "original.pdf") as pdf:
                for num, page in enumerate(pdf, 1):
                    scale = min(self.settings.render_dpi / 72, 2400 / max(page.rect.width, page.rect.height))
                    page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(
                        folder / "pages" / f"{num}.png"
                    )
            doc.timings["render_ms"] = round((perf_counter() - render_started) * 1000, 2)
            parse_started = perf_counter()
            result = self.get_converter().convert(
                folder / "original.pdf", max_num_pages=self.settings.max_pages,
                max_file_size=self.settings.max_file_size_mb * 1024 * 1024,
            )
            if result.status.value != "success":
                raise RuntimeError(f"Docling conversion status: {result.status.value}")
            doc.timings["parse_ms"] = round((perf_counter() - parse_started) * 1000, 2)
            if "ocr" in result.timings:
                doc.timings["ocr_ms"] = round(float(result.timings["ocr"].total()) * 1000, 2)
            items = split_columns(self.extract(result.document, doc_id), folder / "original.pdf")
            pages = {page.page: page.model_dump() for page in doc.pages}
            for page in doc.pages:
                text = " ".join(item["text"] for item in items if item["page"] == page.page)
                if page.needs_ocr and len(text.strip()) < 20:
                    doc.warnings.append(f"Page {page.page} has little readable text; visual review may be required.")
                if not any(item["page"] == page.page for item in items):
                    items.append({
                        "id": f"{doc_id}-page-{page.page}", "doc_id": doc_id,
                        "page": page.page, "type": "image", "label": "page",
                        "text": "", "heading": "", "bbox": [0, 0, page.width, page.height],
                        "source": "page_render", "image_path": f"pages/{page.page}.png",
                    })
            link_tables(items, pages)
            store.save_json(folder / "content.json", items)
            doc.content_count = len(items)
            doc.status = "ready"
            doc.visual_status = "pending"
            doc.error = None
        except Exception:
            log.exception("ingestion_failed doc_id=%s", doc_id)
            doc.status = "failed"
            doc.error = "Document parsing failed. Check server logs and model availability, then delete and re-upload to retry."
        finally:
            doc.timings["ingestion_ms"] = round((perf_counter() - started) * 1000, 2)
            store.save(doc)
            log.info("ingestion_finished", extra={"fields": {"doc_id": doc_id, "status": doc.status,
                "page_count": doc.page_count, **doc.timings}})

    def extract(self, parsed, doc_id: str) -> list[dict]:
        from docling_core.types.doc import PictureItem, TableItem, TextItem

        items = []
        heading = ""
        for item, _ in parsed.iterate_items():
            if not isinstance(item, (TextItem, TableItem, PictureItem)):
                continue
            if isinstance(item, TextItem) and item.label.value in ("section_header", "title"):
                heading = item.text
            for prov in item.prov:
                page_num = prov.page_no
                size = parsed.pages[page_num].size
                bbox = box_values(prov.bbox, size.width, size.height)
                kind = "table" if isinstance(item, TableItem) else "image" if isinstance(item, PictureItem) else "text"
                text = item.text if isinstance(item, TextItem) else item.caption_text(parsed)
                record = {
                    "id": f"{doc_id}-c{len(items) + 1}", "doc_id": doc_id,
                    "page": page_num, "type": kind, "label": item.label.value,
                    "text": text, "heading": heading, "bbox": bbox,
                    "source": "docling", "image_path": f"pages/{page_num}.png",
                }
                if isinstance(item, TextItem):
                    start, end = prov.charspan
                    record["text"] = item.text[start:end]
                if isinstance(item, TableItem):
                    record["table"] = self.table_data(item, size, page_num)
                    record["text"] = item.export_to_markdown(doc=parsed)
                items.append(record)
        return items

    def table_data(self, item, size, page_num: int) -> dict:
        cells = []
        source_pages = sorted({prov.page_no for prov in item.prov})
        for cell in item.data.table_cells:
            cells.append({
                "text": cell.text, "row": cell.start_row_offset_idx,
                "col": cell.start_col_offset_idx,
                "row_span": cell.row_span, "col_span": cell.col_span,
                "column_header": cell.column_header, "row_header": cell.row_header,
                "row_section": cell.row_section,
                "page": page_num if len(source_pages) == 1 else None,
                "bbox": box_values(cell.bbox, size.width, size.height),
            })
        for cell in cells:
            cell["column_headers"] = [h["text"] for h in cells if h["column_header"]
                and h["row"] <= cell["row"] and h["col"] < cell["col"] + cell["col_span"]
                and cell["col"] < h["col"] + h["col_span"]]
            cell["row_headers"] = [h["text"] for h in cells if h["row_header"]
                and h["col"] <= cell["col"] and h["row"] < cell["row"] + cell["row_span"]
                and cell["row"] < h["row"] + h["row_span"]]
        return {"num_rows": item.data.num_rows, "num_cols": item.data.num_cols,
                "source_pages": source_pages, "cells": cells}
