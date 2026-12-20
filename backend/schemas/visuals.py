from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
