from typing import Literal

from pydantic import BaseModel, Field, model_validator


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
    stage: Literal["ingestion", "multimodal", "retrieval"] = "ingestion"
    created_at: str
    pages: list[Page]
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    content_count: int = 0
    timings: dict[str, float] = Field(default_factory=dict)
    visual_status: Literal["pending", "processing", "ready", "failed", "unavailable"] = "unavailable"
    visual_count: int = 0
    visual_error: str | None = None
    visual_usage: list[dict] = Field(default_factory=list)
    visual_cost_usd: float | None = None
    index_status: Literal["missing", "pending", "processing", "ready", "failed"] = "missing"
    index_error: str | None = None
    chunk_count: int = 0


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    expand_context: bool = True

    @model_validator(mode="after")
    def check_query(self):
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("Query cannot be blank.")
        return self


class UploadResult(Document):
    duplicate: bool = False
