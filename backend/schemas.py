from typing import Literal

from pydantic import BaseModel, Field


class Page(BaseModel):
    page: int
    width: float
    height: float
    needs_ocr: bool
    image_url: str


class Document(BaseModel):
    doc_id: str
    name: str
    file_hash: str
    size_bytes: int
    page_count: int
    status: Literal["processing", "ready", "failed"]
    stage: Literal["ingestion"] = "ingestion"
    created_at: str
    pages: list[Page]
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    content_count: int = 0
    timings: dict[str, float] = Field(default_factory=dict)


class UploadResult(Document):
    duplicate: bool = False
