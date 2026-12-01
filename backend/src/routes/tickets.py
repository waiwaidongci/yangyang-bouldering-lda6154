from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from src.cache import write_allowed
from src.enums import Role
from src.errors import Problem
from src.security import current_user, require_any
from src.services import tickets


class ReturnedCounts(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    sidepull_moves: int = Field(ge=0, le=30)
    stem_moves: int = Field(ge=0, le=30)
    heelhook_moves: int = Field(ge=0, le=30)
    toehook_moves: int = Field(ge=0, le=30)
    mantle_moves: int = Field(ge=0, le=30)
    sloper_moves: int = Field(ge=0, le=30)


class ReturnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_token: UUID
    counts: ReturnedCounts


router = APIRouter(prefix="/recount-tickets", tags=["Recount tickets"])

# Walking routes and returning counts is the analyst's job; reviewers own the gate.
WORKER = require_any(Role.ANALYST, Role.REVIEWER)


@router.get("/{ticket_id}")
def read(ticket_id: UUID, _user=Depends(current_user)):
    return tickets.read(ticket_id)


@router.post("/{ticket_id}/claim")
def claim(
    ticket_id: UUID,
    lease_minutes: Annotated[int, Query(ge=1, le=120)] = 20,
    user=Depends(WORKER),
):
    if not write_allowed(f"claim:{user['id']}", 40):
        raise Problem(429, "claim_limited", "Claim quota reached.")
    return tickets.claim(ticket_id, user["id"], lease_minutes)


@router.post("/{ticket_id}/return")
def returned(ticket_id: UUID, data: ReturnInput, user=Depends(WORKER)):
    return tickets.complete(ticket_id, user["id"], data.claim_token, data.counts)
