# fb-feed-crawler

Multi-provider Facebook **Page / Group** post + comment crawler. Daily scheduled,
incremental, 100% open-source. Built for stability against Facebook's constant
changes by combining several extraction engines behind one fallback chain.

> Sibling project to `customer-lens` (which targets personal profiles + AI
> insights). This repo focuses purely on **raw data collection** from public
> Pages/Groups.

## Why it's stable

No single scraping method survives Facebook forever. This crawler chains three
independent engines, each behind a circuit breaker:

| Tier | Provider | Mechanism | Best at |
|---|---|---|---|
| P1 | **Crawl4AI** + GraphQL interception | real browser, captures `/api/graphql/` responses | richest fields |
| P2 | **Scrapling** `StealthyFetcher` *(opt-in, separate env)* | alternative browser engine, anti-bot bypass | when P1 is blocked |
| P3 | **kevinzg/facebook-scraper** | mbasic HTML | when desktop UI changes; best at **comments** |

A `ProviderRouter` tries P1 → P2 → P3, returns the first success, and a
`CircuitBreaker` opens for any provider that fails repeatedly (auto-recovering).
Comments that come back empty are back-filled by a `KevinzgCommentsEnricher`.

> **P2 (Scrapling) is optional and excluded from the default image.** Scrapling
> needs `lxml>=6.1.1` while crawl4ai needs `lxml~=5.3` — they cannot share one
> environment (fundamental conflict across all current versions). The default
> chain is **Crawl4AI → kevinzg**, two genuinely different engines (GraphQL
> browser vs mbasic HTML). To add P2, install it in a separate venv/image — see
> `requirements-scrapling.txt`. The provider code stays in place and is skipped
> gracefully when Scrapling isn't importable.

## Architecture

Two processes sharing PostgreSQL:

- **worker** — APScheduler fires a daily cron → loads enabled targets → crawls
  concurrently under a semaphore → stores incremental posts/comments. State is
  DB-backed so a crash mid-run resumes on restart.
- **api** — FastAPI surface to manage accounts/targets, view provider health,
  browse run history, and export data (JSON/CSV).

## Quick start

```bash
cp .env.example .env            # edit DATABASE_URL, BEARER_TOKEN, COOKIE_TEXT
docker compose up -d            # postgres + api + worker

# add a Facebook cookie account (required for reliable crawling)
curl -X POST localhost:8080/accounts \
  -H "auth-token: $BEARER_TOKEN" -H "Content-Type: application/json" \
  -d '{"label":"acc1","cookie":"xs=...;c_user=...;fr=..."}'

# register Pages/Groups to crawl
curl -X POST localhost:8080/targets \
  -H "auth-token: $BEARER_TOKEN" -H "Content-Type: application/json" \
  -d '{"fb_url":"https://www.facebook.com/SomePage"}'
curl -X POST localhost:8080/targets \
  -H "auth-token: $BEARER_TOKEN" -H "Content-Type: application/json" \
  -d '{"fb_url":"https://www.facebook.com/groups/123456"}'

# run immediately (otherwise the worker fires daily at DAILY_CRON_HOUR)
docker compose exec worker python -m fb_feed_crawler.cli run-now
```

## Running locally without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium

export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/fb_feed
python -m fb_feed_crawler.scheduler.worker     # worker (daily scheduler)
uvicorn fb_feed_crawler.api.app:app --port 8080  # api (separate terminal)
```

## CLI

```bash
python -m fb_feed_crawler.cli add-account acc1 --cookie "xs=..;c_user=.."
python -m fb_feed_crawler.cli add-target https://www.facebook.com/SomePage
python -m fb_feed_crawler.cli add-target https://www.facebook.com/groups/123 --type group
python -m fb_feed_crawler.cli run-now                 # crawl all targets now
python -m fb_feed_crawler.cli run-now --target 5      # crawl one target
python -m fb_feed_crawler.cli backfill --target 5
```

## Data model (PostgreSQL)

| Table | Purpose |
|---|---|
| `accounts` | cookie pool with health score + resting/banned states |
| `targets` | Pages/Groups to crawl (type, caps, schedule) |
| `crawl_runs` | per-target run history + crash-recovery state |
| `posts` | posts, dedup by `(post_id, target_id)` — incremental |
| `comments` | comments + replies, dedup by `comment_id` |
| `post_media` | image/video URLs (URL-only, no download) |
| `provider_health` | persisted circuit-breaker state |

Incremental: re-crawling a target only inserts **new** posts (`first_seen_at`
set once); comments are deduplicated by `comment_id`.

## Key design decisions

- **URL-only media** (no image/video download) — light on storage/bandwidth.
- **Full comments & replies** via inline GraphQL capture + kevinzg backfill.
- **Cookie pool rotation** with health scoring; failing accounts rest
  automatically (`ACCOUNT_REST_HOURS`).
- **Crash recovery**: `crawl_runs.status='running'` at startup → reset and
  re-run.
- **100% OSS** — no paid third-party scraping services.

## Configuration

See `.env.example`. Important knobs:

- `DAILY_CRON_HOUR` / `DAILY_CRON_MINUTE` / `SCHEDULE_TZ`
- `MAX_CONCURRENT_TARGETS` (parallel browser sessions; ~300MB RAM each)
- `DEFAULT_MAX_POSTS` / `DEFAULT_MAX_COMMENTS`
- `CB_FAIL_THRESHOLD` / `CB_COOLDOWN_SEC` (circuit breaker)
- `ACCOUNT_FAIL_THRESHOLD` / `ACCOUNT_REST_HOURS`

## Notes / caveats

- Cookie accounts must be real, logged-in Facebook sessions (`xs`, `c_user`,
  `fr` at minimum). Rotate several accounts to avoid bans.
- Public Groups work without membership; private groups (require membership) are
  detected and marked `access_denied` rather than crashing the run.
- Facebook may change its GraphQL schema; the shared parser
  (`providers/graph`) is the single place to fix when P1/P2 break (P3 mbasic
  typically survives).
