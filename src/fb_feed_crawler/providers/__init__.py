"""Multi-provider fallback framework.

Each Facebook data source (Crawl4AI, Scrapling, kevinzg) is wrapped behind a
common interface. A Router runs them as a fallback chain; a CircuitBreaker
protects against repeatedly hitting a failing source; a HealthRegistry persists
state across worker restarts.
"""
from .base import FacebookPostsProvider, ProviderContext
from .circuit_breaker import CircuitBreaker
from .health_registry import HealthRegistry
from .router import ProviderRouter
from .merger import merge_posts

__all__ = [
    "FacebookPostsProvider",
    "ProviderContext",
    "CircuitBreaker",
    "HealthRegistry",
    "ProviderRouter",
    "merge_posts",
]
