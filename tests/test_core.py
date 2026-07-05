"""Unit tests for pure-Python components (no network, no DB)."""
from fb_feed_crawler.providers.circuit_breaker import CircuitBreaker
from fb_feed_crawler.providers.merger import merge_posts
from fb_feed_crawler.models import CrawledPost, CommentData, MediaItem


def test_circuit_breaker_opens_and_recovers():
    cb = CircuitBreaker(fail_threshold=3, cooldown_sec=0.01)
    assert cb.allow()
    cb.record_failure()
    cb.record_failure()
    assert cb.allow()  # still closed at 2
    cb.record_failure()  # 3 -> open
    assert not cb.allow()
    cb.record_success()
    assert cb.allow() and cb.state == "closed"


def test_merge_posts_dedup_and_union():
    a = CrawledPost(post_id="1", text="hello", reaction_count=5, media=[MediaItem(url="u1")])
    b = CrawledPost(post_id="1", text="", reaction_count=7, media=[MediaItem(url="u2")],
                    comments=[CommentData(comment_id="c1", post_id="1", text="hi")])
    c = CrawledPost(post_id="2", text="second")
    merged = merge_posts([a, b], [c])
    assert len(merged) == 2
    p1 = next(p for p in merged if p.post_id == "1")
    assert p1.text == "hello"
    assert p1.reaction_count == 7
    assert {m.url for m in p1.media} == {"u1", "u2"}
    assert len(p1.comments) == 1


def test_graph_parser_minimal():
    from fb_feed_crawler.providers.graph import parse_feed

    payload = {
        "data": {
            "node": {
                "timeline_list_feed_units": {
                    "edges": [
                        {
                            "node": {
                                "__typename": "Story",
                                "post_id": "p100",
                                "creation_time": 1700000000,
                                "message": {"text": "sample post"},
                                "actors": [{"id": "u1", "name": "Tester"}],
                                "permalink_url": "https://www.facebook.com/x/posts/p100",
                                "feedback": {
                                    "reaction_count": {"count": 12},
                                    "share_count": {"count": 3},
                                    "comment_rendering_instance": {
                                        "comments": {"total_count": 2}
                                    },
                                },
                            }
                        }
                    ]
                }
            }
        }
    }
    posts, _ = parse_feed(payload)
    assert len(posts) == 1
    assert posts[0].post_id == "p100"
    assert posts[0].text == "sample post"
    assert posts[0].reaction_count == 12
    assert posts[0].share_count == 3
    assert posts[0].comment_count == 2
