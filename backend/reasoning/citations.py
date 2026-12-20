import json
import re

from .context import checked_bbox, quote_match
from backend.schemas import Citation
from backend.reasoning.calculations import EvidenceError, NUMBER, number, numbers, validate_unit


def validate_citation(citation: Citation, context: dict, doc) -> dict:
    entry = context.get(citation.evidence_id)
    if entry is None:
        raise EvidenceError("A citation ID was not supplied in the retrieved evidence.")
    source, public = entry["source"], entry["public"]
    bbox = checked_bbox(source, doc)
    cells = []
    if public["cells"]:
        if citation.row is None or citation.col is None:
            raise EvidenceError("A table citation must identify a row and column.")
        cell = next((c for c in public["cells"] if c["row"] == citation.row and c["col"] == citation.col), None)
        if cell is None or not quote_match(citation.quote, cell["text"]):
            raise EvidenceError("A table citation does not match the selected cell.")
        if cell.get("page") is None or cell["page"] != source["page"]:
            raise EvidenceError("The cell source page is ambiguous.")
        stored = source["table"]["cells"]
        cells = [c for c in stored if (c["row"] == cell["row"] and c["col"] == cell["col"])
                 or c.get("column_header") or c["row"] <= cell["row"] < c["row"] + c["row_span"]]
        content = cell["text"]
    else:
        matches = [quote_match(citation.quote, text) for text in public["excerpts"]]
        match = next((match for match in matches if match), None)
        if match is None:
            raise EvidenceError("A quoted passage was not present in the retrieved evidence.")
        content = match[0]
    region = source.get("region_id")
    url = f"/api/documents/{doc.doc_id}/regions/{region}/image" if region else f"/api/documents/{doc.doc_id}/pages/{source['page']}/image"
    return {"id": source["id"], "page": source["page"], "type": source["type"],
            "reference": source.get("reference"), "content": content, "bbox": bbox,
            "image_url": url, "cells": cells}


def validate_operand(operand, context: dict, doc) -> tuple[dict, dict]:
    citation = Citation(evidence_id=operand.evidence_id, quote=operand.quote, row=operand.row, col=operand.col)
    evidence = validate_citation(citation, context, doc)
    entry = context[operand.evidence_id]
    source, public = entry["source"], entry["public"]
    value = number(operand.value)
    approximate = False
    position = None
    heading = public["heading"]
    if source.get("source") == "gemini" and public["visual_values"]:
        index = operand.visual_index
        points = public["visual_values"]
        if index is None or not 0 <= index < len(points):
            raise EvidenceError("A visual operand must identify a stored data point.")
        point = points[index]
        if point["value"] is None or point["precision"] == "unreadable" or number(str(point["value"])) != value:
            raise EvidenceError("The visual operand is not supported by a readable stored value.")
        dimension, scale = validate_unit(operand.unit, point["unit"])
        approximate = point["precision"] == "approximate"
        position = f"v{index}"
        evidence["quote"] = evidence["content"]
        evidence["content"] = f"{point['category']} ({point['series']}): {point['value']} {point['unit']} ({point['precision']})"
        evidence["visual_value"] = point
    elif public["cells"]:
        cell = next(c for c in public["cells"] if c["row"] == operand.row and c["col"] == operand.col)
        if value not in numbers(cell["text"]):
            raise EvidenceError("The numeric operand does not occur in the selected cell.")
        headers = " ".join(cell.get("column_headers", []) + cell.get("row_headers", []))
        dimension, scale = validate_unit(operand.unit, cell["text"], headers)
        position = f"r{operand.row}c{operand.col}"
    else:
        passage = next(text for text in public["excerpts"] if quote_match(operand.quote, text))
        quote = quote_match(operand.quote, passage)
        matches = list(NUMBER.finditer(passage))
        positions = [i for i, match in enumerate(matches)
                     if quote.start() <= match.start() and match.end() <= quote.end() and number(match[0]) == value]
        if not positions:
            raise EvidenceError("The numeric operand does not occur in its supporting quote.")
        i = positions[0]
        left = matches[i - 1].end() if i else 0
        right = matches[i + 1].start() if i + 1 < len(matches) else len(passage)
        nearby = passage[max(left, matches[i].start() - 35):min(right, matches[i].end() + 35)]
        dimension, scale = validate_unit(operand.unit, nearby, heading)
        original_quote = quote_match(operand.quote, source["text"])
        quoted_numbers = [match for match in NUMBER.finditer(original_quote[0]) if number(match[0]) == value] if original_quote else []
        if not quoted_numbers:
            raise EvidenceError("Numeric provenance could not be located in the stored passage.")
        position = original_quote.start() + quoted_numbers[0].start()
    label_context = " ".join(public["excerpts"]) + " " + public["heading"] + " " + json.dumps(public["cells"]) + " " + json.dumps(public["visual_values"])
    label_words = set(re.findall(r"\w+", operand.label.casefold())) - {"in", "for", "of", "the", "and"}
    if operand.label and not label_words <= set(re.findall(r"\w+", label_context.casefold())):
        raise EvidenceError("An operand label is not present in its evidence.")
    return {"id": operand.id, "label": operand.label, "value": value, "unit": operand.unit,
            "dimension": dimension, "scale": scale, "approximate": approximate,
            "source_position": position, "used": {operand.id}}, evidence
