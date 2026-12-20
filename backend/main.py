import asyncio
import hashlib
import logging
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from backend.config import Settings
from backend.parser import InvalidPDF, Parser, validate_pdf
from backend.schemas import Document, UploadResult
from backend.storage import Store

log = logging.getLogger(__name__)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.data_dir)
        store.recover()
        parser = Parser(settings)
        queue = asyncio.Queue(maxsize=settings.ingestion_queue_size)
        app.state.store = store
        app.state.queue = queue
        app.state.upload_lock = asyncio.Lock()

        async def worker():
            while True:
                doc_id = await queue.get()
                try:
                    if doc_id is None:
                        return
                    await run_in_threadpool(parser.run, store, doc_id)
                except Exception:
                    log.exception("ingestion_worker_failed doc_id=%s", doc_id)
                finally:
                    queue.task_done()

        task = asyncio.create_task(worker())
        try:
            yield
        finally:
            await queue.put(None)
            await task

    app = FastAPI(
        title="Multimodal Document Intelligence Engine",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(settings.frontend_origin).rstrip("/")],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health", response_model=Health)
    def health() -> Health:
        return Health()

    def get_doc(doc_id: str) -> Document:
        try:
            return app.state.store.get(doc_id)
        except FileNotFoundError:
            raise HTTPException(404, "Document not found.") from None

    @app.post("/api/documents", response_model=UploadResult, status_code=202)
    async def upload(response: Response, file: UploadFile = File(...)):
        store = app.state.store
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
                    if size > settings.max_file_size_mb * 1024 * 1024:
                        raise HTTPException(413, f"The PDF exceeds the {settings.max_file_size_mb} MB limit.")
                    digest.update(chunk)
                    await run_in_threadpool(stream.write, chunk)
            if not size:
                raise HTTPException(422, "The uploaded PDF is empty.")
            try:
                pages = await run_in_threadpool(validate_pdf, temp, settings.max_pages)
            except InvalidPDF as exc:
                raise HTTPException(422, str(exc)) from exc
            async with app.state.upload_lock:
                for doc in await run_in_threadpool(store.list_docs):
                    if doc.file_hash == digest.hexdigest():
                        response.status_code = 200
                        return UploadResult(**doc.model_dump(), duplicate=True)
                if app.state.queue.full():
                    raise HTTPException(429, "The processing queue is full. Try again shortly.", headers={"Retry-After": "10"})
                doc = await run_in_threadpool(store.create, temp, name, digest.hexdigest(), pages)
                app.state.queue.put_nowait(doc.doc_id)
            return UploadResult(**doc.model_dump())
        finally:
            temp.unlink(missing_ok=True)
            await file.close()

    @app.get("/api/documents", response_model=list[Document])
    def list_docs():
        return app.state.store.list_docs()

    @app.get("/api/documents/{doc_id}", response_model=Document)
    def document(doc_id: str):
        return get_doc(doc_id)

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete(doc_id: str):
        doc = get_doc(doc_id)
        if doc.status == "processing":
            raise HTTPException(409, "The document is still processing.")
        app.state.store.delete(doc_id)

    @app.get("/api/documents/{doc_id}/file")
    def original(doc_id: str):
        doc = get_doc(doc_id)
        return FileResponse(app.state.store.path(doc_id) / "original.pdf", media_type="application/pdf", filename=doc.name, content_disposition_type="inline")

    @app.get("/api/documents/{doc_id}/content")
    def content(doc_id: str):
        doc = get_doc(doc_id)
        if doc.status != "ready":
            raise HTTPException(409, "Extraction is not ready.")
        path = app.state.store.path(doc_id) / "content.json"
        if not path.is_file():
            raise HTTPException(409, "Extracted content is missing. Delete and re-upload this PDF.")
        return FileResponse(path, media_type="application/json")

    @app.get("/api/documents/{doc_id}/pages/{page}/image")
    def page_image(doc_id: str, page: int):
        doc = get_doc(doc_id)
        if page < 1 or page > doc.page_count:
            raise HTTPException(404, "Page not found.")
        path = app.state.store.path(doc_id) / "pages" / f"{page}.png"
        if not path.is_file():
            raise HTTPException(409, "This page image is not available yet.")
        return FileResponse(path, media_type="image/png")

    return app


app = create_app()
