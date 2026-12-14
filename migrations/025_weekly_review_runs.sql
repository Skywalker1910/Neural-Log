-- Sunday reviews, written without anyone asking.
--
-- Every Sunday at 9 PM US Eastern the app writes each account's weekly review
-- (weekly_reviews.py). Gunicorn runs several worker processes and each one has
-- the scheduler thread, so they need a way to agree that exactly one of them
-- does the work: a lease, held for a few minutes and renewed while it runs.
--
-- weekly_review_runs records that a week was done, so a restart at 9:05 does
-- not start the same week again, and so "did Sunday's run happen?" has an
-- answer that is not a log file.
CREATE TABLE IF NOT EXISTS job_leases (
    name TEXT PRIMARY KEY,
    holder TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_review_runs (
    week_end TEXT PRIMARY KEY,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    accounts INTEGER NOT NULL DEFAULT 0,
    written INTEGER NOT NULL DEFAULT 0,
    already_written INTEGER NOT NULL DEFAULT 0,
    no_activity INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0
);
