"""Shared helpers for cookie parsing + browser config (used by providers)."""
from __future__ import annotations

from urllib.parse import urlparse


def parse_cookies_from_text(cookie_text: str, domain: str) -> list[dict]:
    """Parse 'name=value; name2=value2' into the dict list crawl4ai/Playwright expect."""
    cookies: list[dict] = []
    if not cookie_text:
        return cookies
    for part in cookie_text.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, val = part.split("=", 1)
        cookies.append(
            {
                "name": name.strip(),
                "value": val.strip(),
                "domain": domain,
                "path": "/",
            }
        )
    return cookies


def fb_domain() -> str:
    return urlparse("https://www.facebook.com").netloc
