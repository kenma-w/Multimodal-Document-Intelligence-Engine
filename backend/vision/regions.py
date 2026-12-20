from pathlib import Path
import math

from PIL import Image
import pymupdf


def overlap(a: list[float], b: list[float]) -> float:
    first, second = pymupdf.Rect(a), pymupdf.Rect(b)
    area = min(first.get_area(), second.get_area())
    return (first & second).get_area() / area if area else 0


def find_regions(path: Path, items: list[dict], pages) -> list[dict]:
    regions = []
    with pymupdf.open(path) as pdf:
        for meta in pages:
            page = pdf[meta.page - 1]
            page_items = [item for item in items if item["page"] == meta.page]
            tables = [item for item in page_items if item["type"] == "table" and item.get("bbox")]
            candidates = []
            for item in page_items:
                if item["type"] == "image" and item.get("bbox"):
                    candidates.append((item["bbox"], "layout", item.get("text", "")))
                if item["type"] == "table" and not item.get("table", {}).get("cells") and item.get("bbox"):
                    candidates.append((item["bbox"], "table_fallback", item.get("text", "")))
            # Scans may contain charts or diagrams even when OCR recovers their labels.
            if meta.needs_ocr:
                candidates = [([0, 0, meta.width, meta.height], "scan_page", "")]
            else:
                for info in page.get_image_info():
                    box = list(pymupdf.Rect(info["bbox"]) * page.rotation_matrix)
                    candidates.append((box, "embedded_image", ""))
                for rect in page.cluster_drawings(x_tolerance=18, y_tolerance=18):
                    rect = rect * page.rotation_matrix
                    if rect.width < 40 or rect.height < 40:
                        continue
                    box = list(rect)
                    if any(overlap(box, table["bbox"]) > 0.75 for table in tables):
                        continue
                    padded = [rect.x0 - 60, rect.y0 - 120, rect.x1 + 60, rect.y1 + 60]
                    candidates.append((padded, "vector_region", ""))
            selected = []
            for coords, source, caption in sorted(candidates, key=lambda entry: -pymupdf.Rect(entry[0]).get_area()):
                if not all(math.isfinite(value) for value in coords):
                    continue
                rect = pymupdf.Rect(coords) & page.rect
                if rect.width < 20 or rect.height < 20 or rect.get_area() < 600:
                    continue
                box = [round(value, 2) for value in rect]
                if any(overlap(box, region["bbox"]) > 0.85 for region in selected):
                    continue
                selected.append({"page": meta.page, "bbox": box, "source": source, "caption": caption})
            regions.extend(selected)
    return regions


def crop_region(folder: Path, region: dict, page) -> Path:
    path = folder / "regions" / f"{region['region_id']}.png"
    path.parent.mkdir(exist_ok=True)
    with Image.open(folder / "pages" / f"{page.page}.png") as image:
        x_scale, y_scale = image.width / page.width, image.height / page.height
        x0, y0, x1, y1 = region["bbox"]
        box = (math.floor(x0 * x_scale), math.floor(y0 * y_scale),
               math.ceil(x1 * x_scale), math.ceil(y1 * y_scale))
        crop = image.crop(box).convert("RGB")
        crop.thumbnail((1800, 1800))
        crop.save(path)
    return path
