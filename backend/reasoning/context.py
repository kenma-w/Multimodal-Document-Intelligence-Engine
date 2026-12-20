from pathlib import Path
import json
import math
import re

from backend.core.config import Settings
from backend.reasoning.calculations import EvidenceError


def quote_match(quote: str, text: str):
    if not quote.strip() or len(quote) > 1000:
        return None
    pattern = r"\s+".join(re.escape(word) for word in quote.strip().split())
    return re.search(pattern, text, flags=re.IGNORECASE)


def checked_bbox(source: dict, doc):
    page = source["page"]
    if source["doc_id"] != doc.doc_id or not 1 <= page <= doc.page_count:
        raise EvidenceError("Evidence belongs to an invalid document or page.")
    bbox = source.get("bbox")
    if bbox is None:
        return None
    width, height = doc.pages[page - 1].width, doc.pages[page - 1].height
    if (len(bbox) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in bbox)
            or not -0.05 <= bbox[0] < bbox[2] <= width + 0.05
            or not -0.05 <= bbox[1] < bbox[3] <= height + 0.05):
        raise EvidenceError("Evidence has an invalid bounding box.")
    return [max(0, bbox[0]), max(0, bbox[1]), min(width, bbox[2]), min(height, bbox[3])]


def image_path(folder: Path, source: dict) -> Path | None:
    relative = source.get("image_path") or f"pages/{source['page']}.png"
    path = (folder / relative).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise EvidenceError("Evidence has an invalid image path.")
    return path if path.is_file() else None


def make_context(store, doc, results: list[dict], settings: Settings, question="") -> tuple[dict, list[str]]:
    folder = store.path(doc.doc_id)
    originals = json.loads((folder / "content.json").read_text(encoding="utf-8"))
    originals = {item["id"]: item for item in originals}
    selected, warnings = {}, []
    used_chars, image_count = 0, 0
    for chunk in results:
        for part in chunk["evidence"]:
            source = originals.get(part["id"])
            if (source is None or source["doc_id"] != doc.doc_id or part.get("doc_id") != doc.doc_id
                    or part["page"] != source["page"]):
                raise EvidenceError("Retrieved evidence provenance is invalid.")
            checked_bbox(source, doc)
            cells = []
            if part.get("table", {}).get("cells"):
                original_cells = source.get("table", {}).get("cells", [])
                for cell in part["table"]["cells"]:
                    if cell not in original_cells:
                        raise EvidenceError("Retrieved table cells are not in the document.")
                cells = part["table"]["cells"]
                if re.search(r"\b(all|total|sum|average|highest|lowest|maximum|minimum|most|least)\b", question, re.I):
                    cells = original_cells
            if part.get("text_origin") != "table_cells":
                start, end = part.get("char_start"), part.get("char_end")
                if not isinstance(start, int) or not isinstance(end, int) or source["text"][start:end] != part["text"]:
                    raise EvidenceError("Retrieved passage does not match stored evidence.")
            visual = source["type"] in ("chart", "diagram", "image") or source.get("source") == "gemini"
            existing = selected.get(source["id"])
            path = existing["image"] if existing else image_path(folder, source)
            attach = existing is not None and path is not None
            if not existing and (visual or source["type"] == "table"):
                attach = path is not None and image_count < settings.answer_max_images
                if visual and not attach:
                    warnings.append("A visual source was excluded because its image was missing or the image budget was reached.")
                    continue
            elif not existing:
                path = None
            entry = {
                "id": source["id"], "page": source["page"], "type": source["type"],
                "heading": source.get("heading", "")[:500],
                "excerpts": list(existing["public"]["excerpts"]) if existing else [],
                "cells": list(existing["public"]["cells"]) if existing else [],
                "visual_values": source.get("description", {}).get("values", []),
                "table_shape": {"num_rows": source.get("table", {}).get("num_rows"),
                    "num_cols": source.get("table", {}).get("num_cols"),
                    "source_pages": source.get("table", {}).get("source_pages", []),
                    "possible_continuation_of": source.get("table", {}).get("possible_continuation_of")},
                "image_attached": attach,
            }
            if part["text"] not in entry["excerpts"]:
                entry["excerpts"].append(part["text"])
            for cell in cells:
                compact = {key: value for key, value in cell.items() if key != "bbox"}
                if compact not in entry["cells"]:
                    entry["cells"].append(compact)
            entry["table_shape"]["complete"] = len(entry["cells"]) == len(source.get("table", {}).get("cells", []))
            size = len(json.dumps(entry, ensure_ascii=False))
            old_size = len(json.dumps(existing["public"], ensure_ascii=False)) if existing else 0
            if used_chars - old_size + size > settings.answer_context_chars:
                warnings.append("Some retrieved evidence exceeded the answer context budget.")
                continue
            used_chars += size - old_size
            if attach and not existing:
                image_count += 1
            selected[source["id"]] = {"source": source, "public": entry, "image": path if attach else None}
    return selected, list(dict.fromkeys(warnings))
