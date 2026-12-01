from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from src.cache import write_allowed
from src.domain.contract import RESOURCE
from src.enums import Role
from src.errors import Problem
from src.security import current_user, require
from src.schemas.datasets import CorrectionInput, CorrectionResult, DatasetDetail, DatasetInput, DatasetItem
from src.services import datasets


router = APIRouter(prefix=f"/{RESOURCE}", tags=["Observation batches"])


@router.get("", response_model=list[DatasetItem])
def list_batches(
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    _user=Depends(current_user),
):
    return datasets.list_batches(limit, offset)


@router.post("", response_model=DatasetItem, status_code=201)
def ingest(data: DatasetInput, user=Depends(require(Role.ANALYST))):
    if not write_allowed(f"ingest:{user['id']}", 12):
        raise Problem(429, "ingest_limited", "Ingestion quota reached.")
    return datasets.ingest(data, user["id"])


@router.post("/{name}/corrections", response_model=CorrectionResult, status_code=201)
def correct(name: str, data: CorrectionInput, user=Depends(require(Role.ANALYST))):
    if data.name != name:
        raise Problem(422, "name_mismatch", "The path name and the body name must match.")
    if not write_allowed(f"correct:{user['id']}", 12):
        raise Problem(429, "correction_limited", "Correction quota reached.")
    return datasets.correct(data, user["id"])


@router.get("/{dataset_id}", response_model=DatasetDetail)
def inspect(dataset_id: UUID, _user=Depends(current_user)):
    return datasets.detail(dataset_id)
