"""Common provider interface + shared context."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..models import CrawlResult, TargetInfo


@dataclass
class ProviderContext:
    """Inputs passed to a provider for one target."""
    target: TargetInfo
    cookie: str
    account_id: int
    max_posts: int
    max_comments: int


class FacebookPostsProvider(ABC):
    """A single Facebook posts source.

    Implementations MUST return ``None`` (or an empty/error CrawlResult) on
    failure rather than raising — the Router treats exceptions as failures but
    catching them keeps the chain resilient.
    """

    name: str = "base"
    cost_tier: int = 0  # 0 = cheapest/free; higher = more expensive

    @abstractmethod
    async def fetch_posts(self, ctx: ProviderContext) -> CrawlResult | None:
        """Return a CrawlResult for the target, or None if this provider failed."""

    @abstractmethod
    async def health_check(self) -> bool:
        """Quick probe — is the underlying engine usable right now?"""
