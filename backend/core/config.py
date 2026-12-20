from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    gemini_api_key: SecretStr = SecretStr("")
    demo_access_token: SecretStr = SecretStr("")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2", min_length=1
    )
    max_file_size_mb: int = Field(default=50, gt=0)
    max_pages: int = Field(default=100, gt=0)
    top_k: int = Field(default=8, gt=0, le=20)
    chunk_tokens: int = Field(default=180, ge=32, le=500)
    chunk_overlap: int = Field(default=24, ge=0, le=100)
    semantic_min_score: float = Field(default=0.2, ge=-1, le=1)
    ingestion_queue_size: int = Field(default=3, gt=0)
    parse_timeout_seconds: int = Field(default=300, gt=0)
    render_dpi: int = Field(default=120, ge=72, le=200)
    visual_workers: int = Field(default=2, ge=1, le=4)
    max_visual_regions: int = Field(default=80, ge=1, le=500)
    gemini_timeout_seconds: int = Field(default=90, ge=5, le=180)
    gemini_attempts: int = Field(default=3, ge=1, le=5)
    gemini_thinking_level: Literal["LOW", "MEDIUM", "HIGH", "default"] = "LOW"
    answer_concurrency: int = Field(default=2, ge=1, le=4)
    answer_max_images: int = Field(default=4, ge=1, le=6)
    answer_context_chars: int = Field(default=32000, ge=4000, le=80000)
    data_dir: Path = ROOT / "data"
    frontend_origin: AnyHttpUrl = AnyHttpUrl("http://localhost:5173")
    gemini_input_usd_per_million: float | None = Field(default=None, ge=0)
    gemini_output_usd_per_million: float | None = Field(default=None, ge=0)

    @field_validator("data_dir")
    @classmethod
    def resolve_data_dir(cls, path: Path) -> Path:
        return (ROOT / path).resolve()

    @model_validator(mode="after")
    def check_overlap(self):
        if self.chunk_overlap >= self.chunk_tokens:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_TOKENS.")
        return self
