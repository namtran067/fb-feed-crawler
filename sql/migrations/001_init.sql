-- fb-feed-crawler schema
-- Applied automatically by db.ensure_schema() on pool init.

CREATE TABLE IF NOT EXISTS accounts (
    id              SERIAL PRIMARY KEY,
    label           TEXT NOT NULL UNIQUE,
    cookie_text     TEXT NOT NULL,
    health_score    INTEGER NOT NULL DEFAULT 100,
    status          TEXT NOT NULL DEFAULT 'active',  -- active | resting | banned
    last_used_at    TIMESTAMPTZ,
    resting_until   TIMESTAMPTZ,
    ok_count        INTEGER NOT NULL DEFAULT 0,
    fail_count      INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS targets (
    id              SERIAL PRIMARY KEY,
    fb_url          TEXT NOT NULL UNIQUE,
    fb_type         TEXT NOT NULL DEFAULT 'page',   -- page | group
    fb_slug         TEXT,
    display_name    TEXT,
    enabled         BOOLEAN NOT NULL DEFAULT TRUE,
    schedule        TEXT NOT NULL DEFAULT 'daily',
    max_posts       INTEGER NOT NULL DEFAULT 50,
    max_comments    INTEGER NOT NULL DEFAULT 100,
    last_crawled_at TIMESTAMPTZ,
    last_status     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS crawl_runs (
    id              SERIAL PRIMARY KEY,
    target_id       INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    status          TEXT NOT NULL DEFAULT 'queued',  -- queued | running | done | error | partial
    provider_used   TEXT,
    account_id      INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    posts_new       INTEGER NOT NULL DEFAULT 0,
    posts_total     INTEGER NOT NULL DEFAULT 0,
    comments_new    INTEGER NOT NULL DEFAULT 0,
    error           TEXT,
    attempt         INTEGER NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_crawl_runs_status ON crawl_runs(status);
CREATE INDEX IF NOT EXISTS idx_crawl_runs_target ON crawl_runs(target_id);

CREATE TABLE IF NOT EXISTS posts (
    post_id         TEXT NOT NULL,
    target_id       INTEGER NOT NULL REFERENCES targets(id) ON DELETE CASCADE,
    url             TEXT,
    text            TEXT,
    created_time    BIGINT,
    author_id       TEXT,
    author_name     TEXT,
    reactions       JSONB,
    reaction_count  INTEGER NOT NULL DEFAULT 0,
    comment_count   INTEGER NOT NULL DEFAULT 0,
    share_count     INTEGER NOT NULL DEFAULT 0,
    shared_post     JSONB,
    is_memory       BOOLEAN NOT NULL DEFAULT FALSE,
    first_seen_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (post_id, target_id)
);
CREATE INDEX IF NOT EXISTS idx_posts_target_time ON posts(target_id, created_time DESC);

CREATE TABLE IF NOT EXISTS comments (
    comment_id          TEXT PRIMARY KEY,
    post_id             TEXT NOT NULL,
    target_id           INTEGER NOT NULL,
    parent_comment_id   TEXT,
    author_id           TEXT,
    author_name         TEXT,
    text                TEXT,
    created_time        BIGINT,
    reaction_count      INTEGER NOT NULL DEFAULT 0,
    first_seen_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id);
CREATE INDEX IF NOT EXISTS idx_comments_parent ON comments(parent_comment_id);

CREATE TABLE IF NOT EXISTS post_media (
    post_id     TEXT NOT NULL,
    target_id   INTEGER NOT NULL,
    media_type  TEXT NOT NULL,   -- image | video
    url         TEXT NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (post_id, target_id, url)
);

CREATE TABLE IF NOT EXISTS provider_health (
    provider    TEXT PRIMARY KEY,
    state       TEXT NOT NULL DEFAULT 'closed',  -- closed | open | half_open
    ok          INTEGER NOT NULL DEFAULT 0,
    fail        INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
