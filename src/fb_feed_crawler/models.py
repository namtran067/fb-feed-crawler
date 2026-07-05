"""Pydantic domain models used across providers, crawler and repositories."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Raw extracted entities (provider output)
# ---------------------------------------------------------------------------

class SharedPostInfo(BaseModel):
    id: str = ""
    url: str | None = None
    text: str = ""
    author_name: str | None = None
    is_memory: bool = False
    is_own_post: bool = False


class CommentData(BaseModel):
    comment_id: str
    post_id: str = ""
    parent_comment_id: str | None = None
    author_id: str | None = None
    author_name: str | None = None
    text: str = ""
    created_time: int | None = None
    reaction_count: int = 0


class MediaItem(BaseModel):
    media_type: str = "image"  # image | video
    url: str
    position: int = 0


class CrawledPost(BaseModel):
    """Normalised post produced by any provider."""
    post_id: str
    url: str | None = None
    text: str = ""
    created_time: int | None = None
    author_id: str | None = None
    author_name: str | None = None
    reactions: dict[str, int] = Field(default_factory=dict)
    reaction_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    shared_post: SharedPostInfo | None = None
    is_memory: bool = False
    media: list[MediaItem] = Field(default_factory=list)
    comments: list[CommentData] = Field(default_factory=list)
    source_provider: str = ""


class TargetInfo(BaseModel):
    id: int | None = None
    fb_url: str
    fb_type: str = "page"  # page | group
    fb_slug: str | None = None
    display_name: str | None = None
    enabled: bool = True
    schedule: str = "daily"
    max_posts: int = 50
    max_comments: int = 100
    last_crawled_at: datetime | None = None
    last_status: str | None = None


class CrawlResult(BaseModel):
    """What a provider chain returns for one target."""
    posts: list[CrawledPost] = Field(default_factory=list)
    provider_used: str = ""
    blocked: bool = False
    access_denied: bool = False
    error: str = ""
