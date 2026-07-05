"""Health / monitoring endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from ...repositories import ProviderHealthRepository

router = APIRouter()


@router.get("/providers")
async def providers_health():
    """Snapshot of circuit-breaker state persisted in DB."""
    return await ProviderHealthRepository.snapshot()
