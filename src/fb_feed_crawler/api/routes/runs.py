"""Run history endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Query

from ...repositories import RunRepository

router = APIRouter()


@router.get("")
async def recent_runs(limit: int = Query(50, ge=1, le=500)):
    return await RunRepository.recent(limit=limit)
