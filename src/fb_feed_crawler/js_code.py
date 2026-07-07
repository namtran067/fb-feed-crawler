"""JavaScript executed inside the browser to scroll & expand the feed.

The actual data extraction happens server-side from captured /api/graphql/
network responses (see providers/graph). This JS only needs to:
  - find the feed container (works for both Page timeline and Group feed)
  - scroll posts into view to trigger lazy-load (persistently, for deep backfill)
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
    const STUCK_LIMIT = __STUCK_LIMIT__;          // consecutive no-progress rounds before giving up
    const countArticles = () => feed.querySelectorAll("[role='article']").length;

    // Scroll BOTH the feed container and the window to trigger lazy-load.
    const scrollToBottom = () => {
        const articles = feed.querySelectorAll("[role='article']");
        const last = articles[articles.length - 1] || feed;
        try { last.scrollIntoView({behavior: "instant", block: "end"}); } catch (e) {}
        try { window.scrollTo(0, document.body.scrollHeight); } catch (e) {}
    };

    // Click "Xem thêm" expanders on newly loaded articles (text + captions).
    const expandSeeMore = (fromIdx) => {
        const articles = feed.querySelectorAll("[role='article']");
        for (let i = fromIdx; i < articles.length && i < MAX; i++) {
            const a = articles[i];
            if (!a) continue;
            try { a.scrollIntoView({behavior: "instant", block: "center"}); } catch (e) {}
            const btns = Array.from(a.querySelectorAll('div[role="button"]'))
                .filter(b => (b.textContent || "").trim() === "Xem thêm");
            for (const b of btns) { try { b.click(); } catch (e) {} }
        }
    };

    // Find any explicit "more posts" loader button (FB sometimes shows one).
    const clickMoreLoader = () => {
        const m = Array.from(document.querySelectorAll('div[role="button"], a[role="button"]'))
            .find(b => /xem thêm bài viết|see more posts|xem thêm/i.test((b.textContent || "").trim()));
        if (m) { try { m.click(); return true; } catch (e) {} }
        return false;
    };

    let seen = 0;
    let stuck = 0;
    while (seen < MAX) {
        const count = countArticles();
        if (count <= seen) {
            stuck++;
            if (stuck > STUCK_LIMIT) break;        // FB stopped feeding older posts -> stop
            scrollToBottom();
            clickMoreLoader();
            await delay(2);
            continue;
        }
        stuck = 0;
        expandSeeMore(seen);
        seen = count;
        scrollToBottom();                           // pre-load next batch while progressing
        await delay(1);
    }

    return { ok: true, count: seen };
})();
"""


def build_scroll_js(max_posts: int, stuck_limit: int = 15) -> str:
    return (
        JS_SCROLL_FEED
        .replace("__MAX_POSTS__", str(max_posts))
        .replace("__STUCK_LIMIT__", str(stuck_limit))
    )
