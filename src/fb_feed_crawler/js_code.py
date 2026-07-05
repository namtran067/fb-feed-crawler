"""JavaScript executed inside the browser to scroll & expand the feed.

The actual data extraction happens server-side from captured /api/graphql/
network responses (see providers/graph). This JS only needs to:
  - find the feed container (works for both Page timeline and Group feed)
  - scroll posts into view to trigger lazy-load
  - click "Xem thêm" to expand truncated text
  - return a minimal success signal
"""

JS_SCROLL_FEED = """
return (async () => {
    const delay = (s) => new Promise(r => setTimeout(r, s * 1000));
    await delay(3);

    // Locate the feed container: a [role='feed'] is the most reliable marker
    // on both Page timelines and Group feeds.
    let feed = document.querySelector("[role='feed']");
    if (!feed) {
        // Fallback: an article ancestor chain (Facebook wraps posts in [role='article'])
        const art = document.querySelector("[role='article']");
        if (art) {
            let n = art;
            for (let i = 0; i < 5 && n; i++) {
                if (n.querySelectorAll("[role='article']").length >= 2) { feed = n; break; }
                n = n.parentElement;
            }
        }
    }
    if (!feed) return { ok: false, reason: "feed_not_found", count: 0 };

    const MAX = __MAX_POSTS__;
    let seen = 0;
    let stuck = 0;

    while (seen < MAX) {
        const articles = feed.querySelectorAll("[role='article']");
        const count = articles.length;
        if (count <= seen) {
            stuck++;
            if (stuck > 4) break;
            // scroll the feed/window to trigger more
            const last = articles[articles.length - 1] || feed;
            if (last) last.scrollIntoView({behavior: "smooth", block: "end"});
            await delay(2);
            continue;
        }
        stuck = 0;
        // expand new articles' "Xem thêm" buttons
        for (let i = seen; i < count && i < MAX; i++) {
            const a = articles[i];
            if (a) a.scrollIntoView({behavior: "smooth", block: "center"});
            const btns = Array.from(a.querySelectorAll('div[role="button"]'))
                .filter(b => (b.textContent || "").trim() === "Xem thêm");
            for (const b of btns) { try { b.click(); } catch (e) {} }
            await delay(0.3);
        }
        seen = count;
        await delay(1);
    }

    return { ok: true, count: seen };
})();
"""


def build_scroll_js(max_posts: int) -> str:
    return JS_SCROLL_FEED.replace("__MAX_POSTS__", str(max_posts))
