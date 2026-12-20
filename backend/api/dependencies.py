from fastapi import HTTPException, Request

from backend.schemas import Document
from backend.storage import StoredDataError


def get_doc(request: Request, doc_id: str) -> Document:
    try:
        return request.app.state.store.get(doc_id)
    except FileNotFoundError:
        raise HTTPException(404, "Document not found.") from None
    except StoredDataError as exc:
        raise HTTPException(409, str(exc)) from None
