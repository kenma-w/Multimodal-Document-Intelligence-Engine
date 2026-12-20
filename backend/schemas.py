from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class VisualValue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    category: str
    series: str
    value: float | None
    unit: str
    precision: Literal["exact", "approximate", "unreadable"]
    visible_label: str

    @model_validator(mode="after")
    def check_value(self):
        if self.precision == "unreadable":
            self.value = None
        if self.precision == "exact" and not self.visible_label.strip():
            raise ValueError("An exact value requires a readable printed label.")
        if self.precision != "unreadable" and self.value is None:
            raise ValueError("A readable value must include a number.")
        return self


class Relation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    relationship: str
    observation: str


class VisualDescription(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["chart", "diagram", "image", "table", "text"]
    meaningful: bool
    readable: bool
    title: str
    summary: str
    observations: list[str] = Field(max_length=40)
    labels: list[str] = Field(max_length=100)
    x_axis: str
    y_axis: str
    legend: list[str] = Field(max_length=40)
    values: list[VisualValue] = Field(max_length=100)
    relationships: list[Relation] = Field(max_length=60)
    limitations: list[str] = Field(max_length=20)
