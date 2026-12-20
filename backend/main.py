import asyncio
import hashlib
import json
import logging
import re
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from backend.config import Settings
from backend.observability import configure_logging
from backend.parser import InvalidPDF, Parser, validate_pdf
from backend.calculations import EvidenceError
from backend.reasoning import ModelError, Reasoner
from backend.retrieval import IndexUnavailable, InvalidQuery, Retriever
from backend.schemas import AnswerResponse, AskRequest, Document, SearchRequest, UploadResult
from backend.storage import Store, StoredDataError
from backend.visuals import VisualProcessor

log = logging.getLogger(__name__)


class Health(BaseModel):
    status: Literal["ok"] = "ok"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.data_dir)
        store.recover()
        parser = Parser(settings)
        visuals = VisualProcessor(settings)
        retriever = Retriever(settings)
        app.state.retriever = retriever
        app.state.reasoner = Reasoner(settings, retriever)
        queue = asyncio.Queue(maxsize=settings.ingestion_queue_size)
        app.state.store = store
        app.state.queue = queue
        app.state.upload_lock = asyncio.Lock()

        async def worker():
            while True:
                job = await queue.get()
                try:
                    if job is None:
                        return
                    stage, doc_id = job
                    if stage == "ingestion":
                        await run_in_threadpool(parser.run, store, doc_id)
                    if stage in ("ingestion", "visuals") and store.get(doc_id).status == "ready":
                        await run_in_threadpool(visuals.run, store, doc_id)
                    if store.get(doc_id).status == "ready":
                        await run_in_threadpool(retriever.build, store, doc_id)
                    else:
                        doc = store.get(doc_id)
                        doc.index_status = "failed"
                        doc.index_error = "Indexing requires successful document ingestion."
                        await run_in_threadpool(store.save, doc)
                except Exception:
                    log.exception("document_worker_failed job=%s", job)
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
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings

    @app.middleware("http")
    async def request_metrics(request, call_next):
        started = perf_counter()
        response = await call_next(request)
        if request.method != "GET" or response.status_code >= 400:
            log.info("http_request", extra={"fields": {"method": request.method, "path": request.url.path,
                "status": response.status_code, "latency_ms": round((perf_counter() - started) * 1000, 2)}})
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        log.error("unhandled_request_error", extra={"fields": {"path": request.url.path, "error_type": type(exc).__name__}})
        return JSONResponse(status_code=500, content={"detail": "An internal processing error occurred. Check server logs and retry."})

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
        except StoredDataError as exc:
            raise HTTPException(409, str(exc)) from None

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
                doc.index_status = "pending"
                await run_in_threadpool(store.save, doc)
                app.state.queue.put_nowait(("ingestion", doc.doc_id))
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
        if (doc.status == "processing" or doc.visual_status in ("pending", "processing")
                or doc.index_status in ("pending", "processing")):
            raise HTTPException(409, "The document is still processing.")
        app.state.store.delete(doc_id)

    @app.get("/api/documents/{doc_id}/file")
    def original(doc_id: str):
        doc = get_doc(doc_id)
        path = app.state.store.path(doc_id) / "original.pdf"
        if not path.is_file():
            raise HTTPException(409, "The original PDF is missing. Restore it or re-upload the document.")
        return FileResponse(path, media_type="application/pdf", filename=doc.name, content_disposition_type="inline")

    @app.get("/api/documents/{doc_id}/content")
    def content(doc_id: str):
        doc = get_doc(doc_id)
        if doc.status != "ready":
            raise HTTPException(409, "Extraction is not ready.")
        path = app.state.store.path(doc_id) / "content.json"
        if not path.is_file():
            raise HTTPException(409, "Extracted content is missing. Delete and re-upload this PDF.")
        return FileResponse(path, media_type="application/json")

    @app.post("/api/documents/{doc_id}/visuals", response_model=Document, status_code=202)
    async def process_visuals(doc_id: str):
        if not settings.gemini_api_key.get_secret_value().strip():
            raise HTTPException(503, "Configure GEMINI_API_KEY and restart the server.")
        async with app.state.upload_lock:
            doc = get_doc(doc_id)
            if (doc.status != "ready" or doc.visual_status in ("pending", "processing")
                    or doc.index_status in ("pending", "processing")):
                raise HTTPException(409, "The document is still processing or ingestion failed.")
            if app.state.queue.full():
                raise HTTPException(429, "The processing queue is full. Try again shortly.")
            doc.visual_status = "processing"
            doc.visual_error = None
            doc.index_status = "pending"
            await run_in_threadpool(app.state.store.save, doc)
            app.state.queue.put_nowait(("visuals", doc_id))
        return doc

    @app.post("/api/documents/{doc_id}/index", response_model=Document, status_code=202)
    async def build_index(doc_id: str):
        async with app.state.upload_lock:
            doc = get_doc(doc_id)
            if (doc.status != "ready" or doc.visual_status in ("pending", "processing")
                    or doc.index_status in ("pending", "processing")):
                raise HTTPException(409, "Document processing has not completed.")
            if app.state.queue.full():
                raise HTTPException(429, "The processing queue is full. Try again shortly.")
            doc.index_status, doc.index_error = "pending", None
            await run_in_threadpool(app.state.store.save, doc)
            app.state.queue.put_nowait(("index", doc_id))
        return doc

    @app.post("/api/documents/{doc_id}/search")
    def search(doc_id: str, request: SearchRequest):
        doc = get_doc(doc_id)
        if (doc.status != "ready" or doc.index_status != "ready"
                or doc.visual_status in ("pending", "processing")):
            raise HTTPException(409, "Index is not ready. Wait for processing or use POST /api/documents/{doc_id}/index.")
        try:
            return app.state.retriever.search(
                app.state.store, doc_id, request.query, request.top_k, request.expand_context,
            )
        except IndexUnavailable as exc:
            raise HTTPException(409, str(exc)) from exc
        except InvalidQuery as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            log.error("search_failed doc_id=%s error_type=%s", doc_id, type(exc).__name__)
            raise HTTPException(503, "Retrieval failed. Check embedding model availability and server logs.") from None

    @app.get("/api/documents/{doc_id}/visuals")
    def visual_regions(doc_id: str):
        get_doc(doc_id)
        path = app.state.store.path(doc_id) / "visuals.json"
        if not path.is_file():
            raise HTTPException(409, "Visual extraction is not available yet.")
        return FileResponse(path, media_type="application/json")

    @app.post("/api/documents/{doc_id}/ask", response_model=AnswerResponse)
    def ask(doc_id: str, request: AskRequest):
        doc = get_doc(doc_id)
        if (doc.status != "ready" or doc.index_status != "ready"
                or doc.visual_status in ("pending", "processing")):
            raise HTTPException(409, "Document ingestion and indexing must complete before asking questions.")
        try:
            return app.state.reasoner.ask(app.state.store, doc_id, request.question)
        except IndexUnavailable as exc:
            raise HTTPException(409, str(exc)) from exc
        except InvalidQuery as exc:
            raise HTTPException(422, str(exc)) from exc
        except ModelError as exc:
            log.warning("answer_service_failed doc_id=%s status=%s", doc_id, exc.status)
            raise HTTPException(exc.status, str(exc)) from None
        except EvidenceError:
            raise HTTPException(409, "Stored evidence is invalid. Retry processing and indexing this document.") from None
        except FileNotFoundError:
            raise HTTPException(409, "Document evidence is missing. Retry document processing.") from None
        except Exception as exc:
            log.error("answer_failed doc_id=%s error_type=%s", doc_id, type(exc).__name__)
            raise HTTPException(503, "Question processing failed. Check server logs and retry.") from None

    @app.get("/api/documents/{doc_id}/regions/{region_id}/image")
    def region_image(doc_id: str, region_id: str):
        get_doc(doc_id)
        if not re.fullmatch(r"v[1-9][0-9]*", region_id):
            raise HTTPException(404, "Visual region not found.")
        folder = app.state.store.path(doc_id)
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
