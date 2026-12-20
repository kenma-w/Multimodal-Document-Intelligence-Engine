from pathlib import PurePosixPath
from uuid import uuid4
import hashlib
import logging

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from .dependencies import get_doc
from backend.schemas import Document, UploadResult
from backend.processing import InvalidPDF, validate_pdf


log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

@router.post("", response_model=UploadResult, status_code=202)
async def upload(request: Request, response: Response, file: UploadFile = File(...)):
    store = request.app.state.store
    name = PurePosixPath((file.filename or "document.pdf").replace("\\", "/")).name[:200]
    if not name.lower().endswith(".pdf") or file.content_type not in (
        "application/pdf", "application/octet-stream",
    ):
        await file.close()
        raise HTTPException(415, "Upload a PDF file.")
    temp = store.root / "staging" / f"{uuid4().hex}.pdf"
    digest = hashlib.sha256()
    size = 0
    try:
        with temp.open("wb") as stream:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > request.app.state.settings.max_file_size_mb * 1024 * 1024:
                    raise HTTPException(413, f"The PDF exceeds the {request.app.state.settings.max_file_size_mb} MB limit.")
                digest.update(chunk)
                await run_in_threadpool(stream.write, chunk)
        if not size:
            raise HTTPException(422, "The uploaded PDF is empty.")
        try:
            pages = await run_in_threadpool(validate_pdf, temp, request.app.state.settings.max_pages)
        except InvalidPDF as exc:
            raise HTTPException(422, str(exc)) from exc
        async with request.app.state.upload_lock:
            for doc in await run_in_threadpool(store.list_docs):
                if doc.file_hash == digest.hexdigest():
                    response.status_code = 200
                    return UploadResult(**doc.model_dump(), duplicate=True)
            if request.app.state.queue.full():
                raise HTTPException(429, "The processing queue is full. Try again shortly.", headers={"Retry-After": "10"})
            doc = await run_in_threadpool(store.create, temp, name, digest.hexdigest(), pages)
            doc.index_status = "pending"
            await run_in_threadpool(store.save, doc)
            request.app.state.queue.put_nowait(("ingestion", doc.doc_id))
        return UploadResult(**doc.model_dump())
    finally:
        temp.unlink(missing_ok=True)
        await file.close()


@router.get("", response_model=list[Document])
def list_docs(request: Request):
    return request.app.state.store.list_docs()


@router.get("/{doc_id}", response_model=Document)
def document(request: Request, doc_id: str):
    return get_doc(request, doc_id)


@router.delete("/{doc_id}", status_code=204)
def delete(request: Request, doc_id: str):
    doc = get_doc(request, doc_id)
    if (doc.status == "processing" or doc.visual_status in ("pending", "processing")
            or doc.index_status in ("pending", "processing")):
        raise HTTPException(409, "The document is still processing.")
    request.app.state.store.delete(doc_id)
