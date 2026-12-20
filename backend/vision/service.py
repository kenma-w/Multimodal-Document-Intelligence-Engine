from concurrent.futures import ThreadPoolExecutor, as_completed
from time import perf_counter
import json
import logging

from google import genai
from google.genai import types

from .client import describe
from .regions import crop_region, find_regions
from backend.core.config import Settings
from backend.storage import Store


log = logging.getLogger(__name__)


class VisualError(RuntimeError):
    pass


def search_text(description: dict) -> str:
    parts = [description["title"], description["summary"], *description["observations"],
             *description["labels"], description["x_axis"], description["y_axis"], *description["legend"]]
    for point in description["values"]:
        parts.append(f"{point['series']} {point['category']}: {point['value']} {point['unit']} ({point['precision']}); label: {point['visible_label']}")
    for relation in description["relationships"]:
        parts.append(f"{relation['source']} -> {relation['target']}: {relation['relationship']}. {relation['observation']}")
    parts.extend(description["limitations"])
    return "\n".join(part for part in parts if part)


class VisualProcessor:
    def __init__(self, settings: Settings):
        self.settings = settings

    def run(self, store: Store, doc_id: str):
        started = perf_counter()
        doc = store.get(doc_id)
        folder = store.path(doc_id)
        if not self.settings.gemini_api_key.get_secret_value().strip():
            doc.visual_status = "unavailable"
            doc.visual_error = "Configure GEMINI_API_KEY and restart the server, then retry visual processing."
            store.save(doc)
            return
        doc.visual_status = "processing"
        doc.visual_error = None
        doc.stage = "multimodal"
        store.save(doc)
        try:
            items = json.loads((folder / "content.json").read_text(encoding="utf-8"))
            base = [item for item in items if item.get("source") != "gemini"]
            regions = find_regions(folder / "original.pdf", base, doc.pages)
            if len(regions) > self.settings.max_visual_regions:
                raise VisualError(f"Detected {len(regions)} regions, exceeding MAX_VISUAL_REGIONS. Increase the limit and retry.")
            cache_path = folder / "visuals.json"
            cached = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else []
            previous = {json.dumps([r["page"], r["bbox"], r.get("model")]): r for r in cached}
            for num, region in enumerate(regions, 1):
                region_id = f"v{num}"
                region.update({"region_id": region_id, "id": f"{doc_id}-{region_id}",
                    "doc_id": doc_id, "model": self.settings.gemini_model,
                    "image_path": f"regions/{region_id}.png",
                    "image_url": f"/api/documents/{doc_id}/regions/{region_id}/image"})
                key = json.dumps([region["page"], region["bbox"], region["model"]])
                if key in previous and previous[key].get("status") == "ready":
                    region.update({field: previous[key][field] for field in ("status", "description", "usage", "latency_ms", "error")})
                    region["cached"] = True
                elif key in previous:
                    region["usage"] = previous[key].get("usage", [])
                crop_region(folder, region, doc.pages[region["page"] - 1])
            pending = [region for region in regions if region.get("status") != "ready"]
            doc.visual_count = len(regions)
            if pending:
                with genai.Client(
                    api_key=self.settings.gemini_api_key.get_secret_value(),
                    http_options=types.HttpOptions(
                        timeout=self.settings.gemini_timeout_seconds * 1000,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                ) as client:
                    def process(region):
                        result = describe(client, self.settings, folder / region["image_path"], region["caption"])
                        log.info("visual_finished", extra={"fields": {"doc_id": doc_id, "region_id": region["region_id"],
                            "status": result["status"], "latency_ms": result["latency_ms"], "model": self.settings.gemini_model, "usage": result["usage"]}})
                        return result

                    with ThreadPoolExecutor(max_workers=self.settings.visual_workers) as pool:
                        futures = {pool.submit(process, region): region for region in pending}
                        for future in as_completed(futures):
                            region = futures[future]
                            result = future.result()
                            result["usage"] = region.get("usage", []) + result["usage"]
                            region.update(result)
                            store.save_json(cache_path, regions)
            store.save_json(cache_path, regions)
            enriched = []
            for region in regions:
                description = region.get("description")
                if region.get("status") != "ready" or not description or not description["meaningful"]:
                    continue
                enriched.append({**region, "type": description["kind"], "source": "gemini",
                    "text": search_text(description), "heading": description["title"],
                    "label": description["kind"]})
            store.save_json(folder / "content.json", base + enriched)
            doc.content_count = len(base) + len(enriched)
            doc.visual_count = len(regions)
            doc.visual_usage = [call for region in regions for call in region.get("usage", [])]
            costs = [call["estimated_cost_usd"] for call in doc.visual_usage]
            doc.visual_cost_usd = sum(costs) if all(cost is not None for cost in costs) else None
            failed = [region for region in regions if region.get("status") != "ready"]
            doc.visual_status = "failed" if failed else "ready"
            if failed:
                doc.visual_error = f"{len(failed)} visual region(s) failed. " + failed[0]["error"]
                doc.visual_cost_usd = None
        except Exception as exc:
            doc.visual_status = "failed"
            doc.visual_cost_usd = None
            doc.visual_error = str(exc) if isinstance(exc, VisualError) else "Visual processing failed. Check server logs and retry."
            log.error("visual_processing_failed doc_id=%s error_type=%s", doc_id, type(exc).__name__)
        finally:
            doc.timings["visual_ms"] = round((perf_counter() - started) * 1000, 2)
            store.save(doc)
            log.info("visual_processing_finished", extra={"fields": {"doc_id": doc_id,
                "status": doc.visual_status, "region_count": doc.visual_count, "model": self.settings.gemini_model,
                "latency_ms": doc.timings["visual_ms"], "estimated_cost_usd": doc.visual_cost_usd}})
