-- Proactive Pulse: notes it leaves without being asked.
--
-- Until now Pulse only ever answered. These tables let it speak first, in the
-- smallest way that is useful: a short note (a morning brief, "no lunch logged
-- yet", "your streak ends at midnight"), written by the once-a-minute scheduler
-- in assistant/proactive.py. Background work is read-only: a note is the only
-- thing it writes. A note can carry a suggested action, which opens Pulse with
-- a prefilled message, so any change still goes through a proposal and Undo.
--
-- One note per kind per person per local day (the UNIQUE key is the dedupe),
-- and the scheduler stops at three a day.
CREATE TABLE IF NOT EXISTS pulse_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    -- brief | wrapup | streak | lunch | study | goal | task
    kind TEXT NOT NULL,
    -- The person's own calendar date, in their time zone, that the note is for.
    local_date TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    -- Optional suggested action, JSON: {"label": "...", "message": "...", "mode": "general"|"today"}
    action TEXT,
    -- rule (SQL, no model) | model (luna) | template (the brief without a model)
    source TEXT NOT NULL DEFAULT 'rule',
    -- What the note is about, e.g. 'goal:12', so the same goal is not
    -- announced every day of its last week.
    ref TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    read_at TEXT,
    dismissed_at TEXT,
    pushed_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id),
    UNIQUE (user_id, kind, local_date)
);

CREATE INDEX IF NOT EXISTS idx_pulse_notes_user ON pulse_notes (user_id, dismissed_at, id);

-- Per-person settings. No row means the defaults below, so existing accounts
-- need no backfill. Time zone defaults to US Eastern, the zone the Sunday
-- reviews already run in.
CREATE TABLE IF NOT EXISTS pulse_preferences (
    user_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    brief_enabled INTEGER NOT NULL DEFAULT 1,
    wrapup_enabled INTEGER NOT NULL DEFAULT 0,
    streak_enabled INTEGER NOT NULL DEFAULT 1,
    lunch_enabled INTEGER NOT NULL DEFAULT 1,
    study_enabled INTEGER NOT NULL DEFAULT 1,
    goal_enabled INTEGER NOT NULL DEFAULT 1,
    task_enabled INTEGER NOT NULL DEFAULT 1,
    brief_time TEXT NOT NULL DEFAULT '07:30',
    wrapup_time TEXT NOT NULL DEFAULT '21:00',
    quiet_start TEXT NOT NULL DEFAULT '22:00',
    quiet_end TEXT NOT NULL DEFAULT '07:00',
    time_zone TEXT NOT NULL DEFAULT 'America/New_York',
    push_enabled INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- Web Push, opt-in, one row per browser or installed app. The endpoint is
-- unique: a device belongs to whoever subscribed on it last.
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    user_agent TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_success_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions (user_id);
