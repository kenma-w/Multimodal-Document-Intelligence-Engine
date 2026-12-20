import logging

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .dependencies import get_doc
from backend.schemas import Document


log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["processing"])

@router.post("/{doc_id}/visuals", response_model=Document, status_code=202)
async def process_visuals(request: Request, doc_id: str):
    if not request.app.state.settings.gemini_api_key.get_secret_value().strip():
        raise HTTPException(503, "Configure GEMINI_API_KEY and restart the server.")
    async with request.app.state.upload_lock:
        doc = get_doc(request, doc_id)
        if (doc.status != "ready" or doc.visual_status in ("pending", "processing")
                or doc.index_status in ("pending", "processing")):
            raise HTTPException(409, "The document is still processing or ingestion failed.")
        if request.app.state.queue.full():
            raise HTTPException(429, "The processing queue is full. Try again shortly.")
        doc.visual_status = "processing"
        doc.visual_error = None
        doc.index_status = "pending"
        await run_in_threadpool(request.app.state.store.save, doc)
        request.app.state.queue.put_nowait(("visuals", doc_id))
    return doc


@router.post("/{doc_id}/index", response_model=Document, status_code=202)
async def build_index(request: Request, doc_id: str):
    async with request.app.state.upload_lock:
        doc = get_doc(request, doc_id)
        if (doc.status != "ready" or doc.visual_status in ("pending", "processing")
                or doc.index_status in ("pending", "processing")):
            raise HTTPException(409, "Document processing has not completed.")
        if request.app.state.queue.full():
            raise HTTPException(429, "The processing queue is full. Try again shortly.")
        doc.index_status, doc.index_error = "pending", None
        await run_in_threadpool(request.app.state.store.save, doc)
        request.app.state.queue.put_nowait(("index", doc_id))
    return doc
