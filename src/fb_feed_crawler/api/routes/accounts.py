"""Cookie/account management endpoints."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ...repositories import AccountRepository

router = APIRouter()


class AccountIn(BaseModel):
    label: str
    cookie: str


@router.post("")
async def add_account(body: AccountIn):
    aid = await AccountRepository.upsert_by_label(body.label, body.cookie)
    return {"status": "ok", "id": aid, "label": body.label}


@router.get("")
async def list_accounts():
    return await AccountRepository.list_all()
