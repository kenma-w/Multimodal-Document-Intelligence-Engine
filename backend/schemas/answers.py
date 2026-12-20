from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def check_question(self):
        self.question = self.question.strip()
        if not self.question:
            raise ValueError("Question cannot be blank.")
        return self


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    quote: str
    row: int | None
    col: int | None


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    citations: list[Citation] = Field(min_length=1, max_length=8)


class Operand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    evidence_id: str
    quote: str
    value: str
    unit: str
    row: int | None
    col: int | None
    visual_index: int | None


class CalcStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["sum", "subtract", "multiply", "divide", "average", "percent", "percent_change", "min", "max", "compare"]
    inputs: list[str] = Field(min_length=1, max_length=64)


class Calculation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    operands: list[Operand] = Field(min_length=1, max_length=64)
    steps: list[CalcStep] = Field(min_length=1, max_length=8)


class AnswerPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["sufficient", "insufficient", "ambiguous"]
    claims: list[Claim] = Field(max_length=8)
    calculation: Calculation | None
    clarification: str
    missing_queries: list[str] = Field(max_length=2)

    @model_validator(mode="after")
    def check_status(self):
        if self.status == "sufficient":
            if not self.claims and not self.calculation:
                raise ValueError("A sufficient plan needs claims or a calculation.")
        elif self.claims or self.calculation:
            raise ValueError("Unsupported or ambiguous plans cannot include an answer.")
        if self.status == "ambiguous" and not self.clarification.strip():
            raise ValueError("An ambiguous plan needs a clarification.")
        return self


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supported: bool
    contradictory: bool
    reason: str


class AnswerResponse(BaseModel):
    answer: str
    source_pages: list[int]
    evidence: list[dict]
    evidence_status: Literal["sufficient", "insufficient", "ambiguous"]
    latency_ms: float
    estimated_cost_usd: float | None
    model: str
    usage: list[dict]
    timings: dict[str, float]
    calculation: dict | None = None
    warnings: list[str] = Field(default_factory=list)
