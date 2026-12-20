-- The first-run walkthrough: where each person is in it, and how it ended.
--
-- One row per account, written by tutorial_api.py as the tour moves. The tour
-- itself lives in the SPA (frontend/src/components/tour); the server only keeps
-- the facts that have to survive a reload or a second device:
--
--   last_step           the step the person last saw, so a closed tab resumes
--   completed_at        they reached the end
--   skipped_at          they ended it early (Skip tour, or Escape)
--   pulse_completed_at  they sent the sample message in the Pulse mini-tutorial
--
-- The three timestamps are facts, not a state machine: replaying the tour from
-- Help clears last_step and skipped_at but never completed_at or
-- pulse_completed_at, because achievements read those and an achievement, once
-- earned, stays earned.
--
-- `version` is the tour's own version. A later tour with new steps can bump it
-- and offer itself again to people who finished an older one.

CREATE TABLE IF NOT EXISTS user_tutorials (user_id INTEGER PRIMARY KEY, version INTEGER NOT NULL DEFAULT 1, last_step TEXT, completed_at TIMESTAMP, skipped_at TIMESTAMP, pulse_completed_at TIMESTAMP, updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);
