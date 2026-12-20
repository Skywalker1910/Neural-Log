-- One time zone per account, and the weekly letter at 8 AM in it.
--
-- ## users.time_zone
--
-- The only stored zone used to be pulse_preferences.time_zone (033), a Pulse
-- notes setting that the weekly letter, which ran at 9 PM US Eastern for
-- everyone, never read. The zone is now an account setting in users.time_zone,
-- read through time_zones.user_time_zone() by the letter, Pulse notes, the MCP
-- server's "today" and the server's fallback "today". NULL means "never chosen"
-- and reads as America/New_York. Anyone who had saved Pulse notes settings
-- keeps the zone they had there. The old column stays (SQLite drops columns
-- only by rebuilding the table) but nothing reads or writes it now.
ALTER TABLE users ADD COLUMN time_zone TEXT;

UPDATE users SET time_zone = (
    SELECT p.time_zone FROM pulse_preferences p WHERE p.user_id = users.id
) WHERE time_zone IS NULL
  AND EXISTS (SELECT 1 FROM pulse_preferences p WHERE p.user_id = users.id AND p.time_zone IS NOT NULL);

-- ## weekly_review_accounts
--
-- The letter is now due at each person's own Sunday 08:00, so a week no
-- longer has one moment when everyone's letter is written: Kolkata's is due
-- about ten and a half hours before New York's. Retry state therefore moves
-- from the week (weekly_review_runs, 025/026, which stays as the per-week
-- summary) to the account and week. outcome is the last attempt's result:
-- written | templated | already_written | no_activity | failed | closed.
-- finished_at is set once the account needs nothing more for that week.
CREATE TABLE IF NOT EXISTS weekly_review_accounts (
    user_id INTEGER NOT NULL,
    week_end TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    outcome TEXT,
    finished_at TEXT,
    PRIMARY KEY (user_id, week_end)
);

-- The switch-over. The most recent week the old 9 PM job finished is closed
-- for everyone, so the new scheduler, which may find that week still "due" for
-- someone until their next Sunday 08:00, does not go back over it. Letters
-- written under the old rule are keyed by the same Sunday, so they are never
-- written twice either way (weekly_posts is UNIQUE on user and week_end). A
-- week the old job left unfinished, still retrying, is not closed: the new
-- scheduler picks up its failed accounts.
INSERT OR IGNORE INTO weekly_review_accounts (user_id, week_end, attempts, outcome, finished_at)
SELECT u.id, r.week_end, 0, 'closed', r.finished_at
FROM weekly_review_runs r CROSS JOIN users u
WHERE r.finished_at IS NOT NULL
  AND r.week_end = (SELECT MAX(week_end) FROM weekly_review_runs WHERE finished_at IS NOT NULL);
