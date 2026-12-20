import logging

from fastapi import APIRouter, HTTPException, Request

from .dependencies import get_doc
from backend.schemas import AnswerResponse, AskRequest, SearchRequest
from backend.reasoning import ModelError
from backend.reasoning.calculations import EvidenceError
from backend.retrieval import IndexUnavailable, InvalidQuery


log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["questions"])

@router.post("/{doc_id}/search")
def search(request: Request, doc_id: str, body: SearchRequest):
    doc = get_doc(request, doc_id)
    if (doc.status != "ready" or doc.index_status != "ready"
            or doc.visual_status in ("pending", "processing")):
        raise HTTPException(409, "Index is not ready. Wait for processing or use POST /api/documents/{doc_id}/index.")
    try:
        return request.app.state.retriever.search(
            request.app.state.store, doc_id, body.query, body.top_k, body.expand_context,
        )
    except IndexUnavailable as exc:
        raise HTTPException(409, str(exc)) from exc
    except InvalidQuery as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        log.error("search_failed doc_id=%s error_type=%s", doc_id, type(exc).__name__)
        raise HTTPException(503, "Retrieval failed. Check embedding model availability and server logs.") from None


@router.post("/{doc_id}/ask", response_model=AnswerResponse)
def ask(request: Request, doc_id: str, body: AskRequest):
    doc = get_doc(request, doc_id)
    if (doc.status != "ready" or doc.index_status != "ready"
            or doc.visual_status in ("pending", "processing")):
        raise HTTPException(409, "Document ingestion and indexing must complete before asking questions.")
    try:
        return request.app.state.reasoner.ask(request.app.state.store, doc_id, body.question)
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
