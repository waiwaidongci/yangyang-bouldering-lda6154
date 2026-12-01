from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.domain.contract import Observation


class DatasetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    rows: list[Observation] = Field(min_length=1, max_length=5000)


class CorrectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=120, pattern=r"^[^/\\]+$")
    note: str = Field(min_length=8, max_length=600)
    rows: list[Observation] = Field(min_length=1, max_length=5000)


class DatasetItem(BaseModel):
    id: UUID
    name: str
    family: str
    revision: int
    superseded_by: UUID | None
    checksum: str
    row_count: int
    created_at: datetime


class DatasetDetail(DatasetItem):
    preview: list[dict[str, Any]]
    corrections: list[dict[str, Any]]


class CorrectionResult(BaseModel):
    dataset: DatasetItem
    revision: int
    changed_routes: list[str]
    changed_walls: list[str]
    affected_tickets: dict[str, list[UUID]]
    created: bool
