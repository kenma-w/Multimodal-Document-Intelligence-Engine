class Chunker:
    def __init__(self, settings, embeddings):
        self.settings = settings
        self.embeddings = embeddings

    def pieces(self, text: str, heading: str):
        model = self.embeddings.get_model()
        tokenizer = model.tokenizer
        heading_ids = tokenizer.encode(heading, add_special_tokens=False)[:32]
        prefix = tokenizer.decode(heading_ids).strip()
        limit = min(self.settings.chunk_tokens, model.max_seq_length - len(heading_ids) - 8)
        if limit < 8:
            raise ValueError("The configured model has insufficient context for chunking.")
        overlap = min(self.settings.chunk_overlap, limit // 3)
        cursor = 0
        while cursor < len(text):
            window = text[cursor:cursor + 4000]
            offsets = tokenizer(window, add_special_tokens=False, return_offsets_mapping=True)["offset_mapping"]
            if not offsets:
                break
            end = min(limit, len(offsets))
            stop = min(offsets[end - 1][1], 2000)
            if stop <= 0:
                break
            if end == len(offsets) and len(window) < 4000 and stop < 2000:
                stop = len(window)
            value = text[cursor:cursor + stop]
            yield cursor, cursor + stop, value, prefix
            if cursor + stop >= len(text):
                break
            next_pos = offsets[end - overlap][0] if overlap and end > overlap and stop >= offsets[end - 1][1] else stop
            if next_pos >= stop:
                next_pos = stop
            cursor += max(1, next_pos)

    def table_parts(self, item: dict) -> list[dict]:
        cells = item.get("table", {}).get("cells", [])
        if not cells or len(self.embeddings.get_model().tokenizer.encode(item["text"], add_special_tokens=False)) <= self.settings.chunk_tokens:
            return [item]
        headers = [cell for cell in cells if cell["column_header"]]
        body = [cell for cell in cells if not cell["column_header"]]
        groups = []
        for cell in sorted(body, key=lambda cell: (cell["row"], cell["col"])):
            start, end = cell["row"], cell["row"] + cell["row_span"]
            if groups and start < groups[-1][1]:
                groups[-1][1] = max(end, groups[-1][1])
                groups[-1][2].append(cell)
            else:
                groups.append([start, end, [cell]])
        parts = []
        for start, end, rows in groups:
            text = "\n".join(
                f"Row {cell['row'] + 1}, column {cell['col'] + 1} "
                f"({' / '.join(cell.get('column_headers', []))}): {cell['text']}"
                for cell in headers + rows
            )
            table = {**item["table"], "cells": headers + rows, "row_range": [start, end]}
            parts.append({**item, "text": text, "table": table})
        return parts or [item]

    def chunks(self, items: list[dict], doc) -> list[dict]:
        chunks = []
        valid_ids = set()
        for item in items:
            if item["doc_id"] != doc.doc_id or item["id"] in valid_ids or not 1 <= item["page"] <= doc.page_count:
                raise ValueError("Extracted content contains invalid document provenance.")
            valid_ids.add(item["id"])
            if item.get("source") == "gemini":
                description = item.get("description", {})
                if item.get("status") != "ready" or not description.get("meaningful") or not description.get("readable"):
                    continue
            text = item.get("text", "")
            if not text.strip():
                continue
            parts = self.table_parts(item) if item["type"] == "table" else [item]
            for part in parts:
                for start, end, value, prefix in self.pieces(part["text"], item.get("heading", "")):
                    evidence = {**part, "text": value, "char_start": start, "char_end": end}
                    if "row_range" in part.get("table", {}):
                        evidence.update(char_start=None, char_end=None, text_origin="table_cells")
                    embedding_text = f"{prefix}\n{value}" if prefix and not value.casefold().startswith(prefix.casefold()) else value
                    chunk = {"doc_id": doc.doc_id, "page": item["page"], "type": item["type"],
                             "text": value, "heading": item.get("heading", ""),
                             "embedding_text": embedding_text, "evidence": [evidence]}
                    previous = chunks[-1] if chunks else None
                    if previous and self.can_join(previous, chunk):
                        combined = previous["embedding_text"] + "\n\n" + value
                        if len(self.embeddings.get_model().tokenizer.encode(combined, add_special_tokens=False)) <= min(self.settings.chunk_tokens, self.embeddings.get_model().max_seq_length - 2):
                            previous["text"] += "\n\n" + value
                            previous["embedding_text"] = combined
                            previous["evidence"].append(evidence)
                            continue
                    chunks.append(chunk)
        for num, chunk in enumerate(chunks, 1):
            chunk["chunk_id"] = f"{doc.doc_id}-k{num}"
        return chunks

    @staticmethod
    def can_join(previous: dict, current: dict) -> bool:
        if (previous["type"] != "text" or current["type"] != "text"
                or previous["page"] != current["page"] or previous["heading"] != current["heading"]):
            return False
        a, b = previous["evidence"][-1], current["evidence"][0]
        if a.get("source") == "gemini" or b.get("source") == "gemini" or a["id"] == b["id"]:
            return False
        if not a.get("bbox") or not b.get("bbox"):
            return False
        x0, y0, x1, y1 = a["bbox"]
        bx0, by0, bx1, _ = b["bbox"]
        shared = max(0, min(x1, bx1) - max(x0, bx0))
        return shared >= min(x1 - x0, bx1 - bx0) * 0.7 and -5 <= by0 - y1 <= 40
