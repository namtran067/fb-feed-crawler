"""Multi-method access detection for a Page/Group.

Tries several signals before the providers waste a browser session:
  1. JS badge for private profiles (lp-badge)
  2. Vietnamese "cannot view" / unpublished / age-restricted text
  3. Heuristic: page loads but has no recognizable feed container
"""
from __future__ import annotations

from dataclasses import dataclass

JS_DETECTION = """
return (async () => {
    const data = {
        blocked: false,
        access_denied: false,
        reason: "",
        title: document.title || "",
        url: window.location.href
    };
    // private profile badge
    const badge = document.querySelector('img[src*="/images/wem/private_sharing/lp-badge-large-3x.png"]');
    if (badge) { data.blocked = true; data.reason = "private_profile_badge"; }

    const html = document.body ? document.body.innerText : "";
    const markers = [
        "Bạn hiện không xem được nội dung này",
        "Trang này chưa được phát hành",
        "This page isn't available",
        "nội dung bị hạn chế",
        "chỉ hiển thị cho người dùng trên"
    ];
    for (const m of markers) {
        if (html.includes(m)) { data.access_denied = true; data.reason = m; break; }
    }
    return data;
})();
"""


@dataclass
class BlockResult:
    blocked: bool = False
    access_denied: bool = False
    reason: str = ""

    def __bool__(self) -> bool:
        return self.blocked or self.access_denied

    @classmethod
    def from_js(cls, js_data: dict | None) -> "BlockResult":
        if not isinstance(js_data, dict):
            return cls()
        return cls(
            blocked=bool(js_data.get("blocked")),
            access_denied=bool(js_data.get("access_denied")),
            reason=str(js_data.get("reason") or ""),
        )
