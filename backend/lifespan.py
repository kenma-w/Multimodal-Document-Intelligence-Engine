from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from backend.processing import Parser
from backend.reasoning import Reasoner
from backend.retrieval import Retriever
from backend.storage import Store
from backend.vision import VisualProcessor


log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings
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
