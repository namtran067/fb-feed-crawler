"""Target (Page/Group) management endpoints."""
from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...config import settings
from ...models import TargetInfo
from ...repositories import TargetRepository

router = APIRouter()


def _detect_type(url: str) -> str:
    path = urlparse(url).path.strip("/")
    return "group" if path.startswith("groups/") else "page"


def _slug(url: str) -> str:
    path = urlparse(url).path.strip("/")
    if path.startswith("groups/"):
        parts = path.split("/")
        return parts[1] if len(parts) > 1 else "unknown"
    return path.split("/")[0] if path else "unknown"


class TargetIn(BaseModel):
    fb_url: str
    fb_type: str | None = None
    display_name: str | None = None
    max_posts: int | None = None
    max_comments: int | None = None
    enabled: bool = True


@router.post("")
async def add_target(body: TargetIn):
    t = TargetInfo(
        fb_url=body.fb_url,
        fb_type=body.fb_type or _detect_type(body.fb_url),
        fb_slug=_slug(body.fb_url),
        display_name=body.display_name,
        max_posts=body.max_posts or settings.default_max_posts,
        max_comments=body.max_comments or settings.default_max_comments,
        enabled=body.enabled,
    )
    tid = await TargetRepository.add(t)
    return {"status": "ok", "id": tid}


@router.get("")
async def list_targets():
    return [t.model_dump(mode="json") for t in await TargetRepository.list_enabled()]


@router.delete("/{target_id}")
async def delete_target(target_id: int):
    await TargetRepository.remove(target_id)
    return {"status": "ok"}
