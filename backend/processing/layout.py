from pathlib import Path
import math
import re

import pymupdf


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
