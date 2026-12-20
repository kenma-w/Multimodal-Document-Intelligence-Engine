import json
import logging
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from .dependencies import get_doc


log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["files"])

@router.get("/{doc_id}/file")
def original(request: Request, doc_id: str):
    doc = get_doc(request, doc_id)
    path = request.app.state.store.path(doc_id) / "original.pdf"
    if not path.is_file():
        raise HTTPException(409, "The original PDF is missing. Restore it or re-upload the document.")
    return FileResponse(path, media_type="application/pdf", filename=doc.name, content_disposition_type="inline")


@router.get("/{doc_id}/content")
def content(request: Request, doc_id: str):
    doc = get_doc(request, doc_id)
    if doc.status != "ready":
        raise HTTPException(409, "Extraction is not ready.")
    path = request.app.state.store.path(doc_id) / "content.json"
    if not path.is_file():
        raise HTTPException(409, "Extracted content is missing. Delete and re-upload this PDF.")
    return FileResponse(path, media_type="application/json")


@router.get("/{doc_id}/visuals")
def visual_regions(request: Request, doc_id: str):
    get_doc(request, doc_id)
    path = request.app.state.store.path(doc_id) / "visuals.json"
    if not path.is_file():
        raise HTTPException(409, "Visual extraction is not available yet.")
    return FileResponse(path, media_type="application/json")


@router.get("/{doc_id}/regions/{region_id}/image")
def region_image(request: Request, doc_id: str, region_id: str):
    get_doc(request, doc_id)
    if not re.fullmatch(r"v[1-9][0-9]*", region_id):
        raise HTTPException(404, "Visual region not found.")
    folder = request.app.state.store.path(doc_id)
    manifest = folder / "visuals.json"
    if not manifest.is_file():
        raise HTTPException(409, "Visual extraction is not available yet.")
    regions = json.loads(manifest.read_text(encoding="utf-8"))
    if not any(region["region_id"] == region_id for region in regions):
        raise HTTPException(404, "Visual region not found.")
    path = folder / "regions" / f"{region_id}.png"
    if not path.is_file():
        raise HTTPException(404, "Visual image is missing. Retry visual processing.")
    return FileResponse(path, media_type="image/png")


@router.get("/{doc_id}/pages/{page}/image")
def page_image(request: Request, doc_id: str, page: int):
    doc = get_doc(request, doc_id)
    if page < 1 or page > doc.page_count:
        raise HTTPException(404, "Page not found.")
    path = request.app.state.store.path(doc_id) / "pages" / f"{page}.png"
    if not path.is_file():
        raise HTTPException(409, "This page image is not available yet.")
    return FileResponse(path, media_type="image/png")
