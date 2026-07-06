# context.md — fb-feed-crawler

Design context and rationale. The "why" behind the architecture. Start here to
understand the trade-offs, then read `AGENTS.md` for how to work in the repo.

## Origin / relationship to customer-lens

This repo was split out of [`customer-lens`](../customer-lens), the Facebook
**Profile → AI Customer Insights** pipeline. `customer-lens` crawls a single
personal profile and runs AI analysis (Ollama Gemma4) to produce a customer
insight report.

`fb-feed-crawler` is the **complement**: it crawls many public **Pages / Groups**
(not personal profiles) and stores only **raw data** — no AI. Both repos borrow
patterns from each other (cookie handling, JS GraphQL interception, crash
recovery) but have separate schemas, configs, and deploy targets.

The full original design plan lives at
`customer-lens/.kilo/plans/1783271281548-fb-feed-crawler-plan.md`.

## Core problem

Facebook constantly breaks scrapers: UI changes, GraphQL schema drift, anti-bot
blocks, cookie bans. Any single extraction method fails eventually. **The
defining design choice of this project is that no single method is trusted —
stability comes from chaining independent engines behind a fallback.**

## Architecture decisions

### Two processes sharing PostgreSQL (not one)

```
worker (APScheduler daily cron)  ─┐
                                  ├──►  PostgreSQL  ◄──┐
api (FastAPI management surface)  ─┘                   │
                                                       │
              api injects targets/cookies ─────────────┘
              worker reads them on next tick
```

- Crawl runs are long (hours, overnight) and must not block the API.
- The API injects targets/cookies instantly; the worker picks them up via the DB
  on the next schedule tick (or immediately via `run-now`). No IPC needed.
- Everything is DB-backed so a worker restart resumes mid-run.

### Multi-provider fallback chain (the heart of the system)

Each target's posts are fetched by trying providers in cost-tier order, returning
the first success:

| Tier | Provider | Mechanism | Role |
|---|---|---|---|
| **P1** | Crawl4AI + GraphQL interception | real browser, captures `/api/graphql/` (`timeline_list_feed_units` / `group_feed_units`) + JSON-in-DOM parse | default, richest fields |
| **P2** | Scrapling `StealthyFetcher` *(opt-in, excluded by default)* | alternative browser engine + anti-bot bypass | when P1 blocked |
| **P3** | kevinzg `facebook-scraper` | mbasic HTML | robust; **best at comments** |

**Why P2 is excluded by default**: Scrapling pins `lxml>=6.1.1` while Crawl4AI
needs `lxml~=5.3`. Across all current versions these are incompatible — a
fundamental, unfixable in-environment conflict. The default image ships
**Crawl4AI → kevinzg** (two genuinely different engines: GraphQL browser vs
mbasic HTML). The P2 code stays in place and is skipped gracefully when
Scrapling isn't importable; to enable it, use a separate venv/image per
`requirements-scrapling.txt`.

**Provider contract** (`providers/base.py`): a provider's `fetch_posts()`
returns `list[Post]` on success or `None` on failure — **it never raises** for
crawl failures. This lets the router uniformly try the next provider without
`try/except` noise. Only programmer errors raise.

**CircuitBreaker**: 3 states (closed/open/half-open). After `CB_FAIL_THRESHOLD`
(3) consecutive failures a provider's breaker opens for `CB_COOLDOWN_SEC` (300s),
auto-recovering via a half-open probe. State is persisted by `HealthRegistry`
into the `provider_health` table so it survives restarts.

**Router** (`providers/router.py`): walks the chain in tier order, skips any
provider whose breaker is open, returns the first success or merges partial
results.

**CommentsEnricher**: posts that come back without comments are back-filled by
`KevinzgCommentsEnricher` (kevinzg is the strongest comment source). This
guarantees the "full comments & replies" requirement even when P1/P2 only
capture posts.

### Shared GraphQL parser (`providers/graph/`)

P1 (Crawl4AI) and P2 (Scrapling) both intercept Facebook GraphQL and would
otherwise drift apart as FB changes its schema. They share **one parser** so
when FB breaks the response shape, there's a single place to fix. P3 (kevinzg)
parses mbasic HTML independently and typically survives GraphQL changes — which
is exactly why it's the last-resort tier.

### Cookie pool with health scoring

- `accounts` table holds real, logged-in Facebook sessions (`xs`, `c_user`, `fr`
  minimum). Multiple accounts rotate to spread load and avoid bans.
- Each account has a `health_score` (starts 100), `ok_count`/`fail_count`, and a
  status: `active` | `resting` | `banned`.
- After `ACCOUNT_FAIL_THRESHOLD` (10) failures an account rests for
  `ACCOUNT_REST_HOURS` (24h), then is eligible again.
- The orchestrator picks an account via the repository's rotation logic.

### Incremental crawling + dedup

- Re-crawling a target only inserts **new** posts. `posts` PK is
  `(post_id, target_id)`; upsert skips existing. `first_seen_at` is set once.
- Comments dedup by `comment_id`.
- A re-run never produces duplicates — this is what makes daily monitoring cheap.

### Crash recovery

At startup, any `crawl_runs` row with `status='running'` (a run interrupted by a
crash/restart) is reset to `queued` and re-enqueued. Mirrors the
`recover_stuck_profiles` pattern from customer-lens.

## Data model

7 tables (see `sql/migrations/001_init.sql`):

| Table | Purpose |
|---|---|
| `accounts` | cookie pool + health score + resting/banned states |
| `targets` | Pages/Groups to crawl (type, caps, schedule, enabled) |
| `crawl_runs` | per-target run history + crash-recovery state |
| `posts` | posts, dedup by `(post_id, target_id)` |
| `comments` | comments + replies, dedup by `comment_id` |
| `post_media` | image/video **URLs only** (no download) |
| `provider_health` | persisted circuit-breaker state |

Schema is applied automatically at startup via `db.ensure_schema()` (idempotent).
The migration has been validated against PostgreSQL 16.

## Out of scope (deliberate)

- **AI analysis / insights** — that's `customer-lens`.
- **Media download** — URLs only, to stay light on storage/bandwidth.
- **Private groups** (require membership) — detected and marked `access_denied`,
  not crashed.
- **Paid scraping services** (Apify etc.) — 100% OSS.
- **Distributed multi-machine queue** — single-process async is enough for the
  target scale of 50–500 targets.

## Config knobs

All in `config.py` (`Settings` dataclass), set via env (see `.env.example`):

| Knob | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | — | asyncpg/postgres connection string |
| `DAILY_CRON_HOUR` / `DAILY_CRON_MINUTE` / `SCHEDULE_TZ` | 2 / 0 / Asia/Ho_Chi_Minh | daily run schedule |
| `MAX_CONCURRENT_TARGETS` | 3 | parallel browser sessions (~300MB RAM each) |
| `DEFAULT_MAX_POSTS` / `DEFAULT_MAX_COMMENTS` | 50 / 100 | per-target caps |
| `ACCOUNT_FAIL_THRESHOLD` / `ACCOUNT_REST_HOURS` | 10 / 24 | cookie resting |
| `CB_FAIL_THRESHOLD` / `CB_COOLDOWN_SEC` | 3 / 300 | circuit breaker |
| `BEARER_TOKEN` | — | API auth |
| `SENTRY_DSN` | — | optional error tracking |

## Page vs Group handling

`fb_type` is detected from the URL (`/groups/<id>` → group, else page). The
GraphQL endpoint and the kevinzg `group=` parameter differ by type, so each
provider has a per-type branch. Private groups are detected and the target is
marked `access_denied` (skipped, not a crash).

## Stability strategy summary

1. **Three independent engines** (browser-GraphQL, alt-browser, mbasic-HTML) so
   no single FB change takes down all paths.
2. **Circuit breakers** stop hammering a dead provider and auto-recover.
3. **Cookie pool rotation + resting** avoids account bans.
4. **Shared GraphQL parser** localizes FB-schema drift to one file.
5. **DB-backed state + crash recovery** so restarts never lose progress.
6. **Incremental dedup** keeps daily re-rruns cheap and idempotent.
