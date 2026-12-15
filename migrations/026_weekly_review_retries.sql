-- Retry a Sunday run that left accounts without their review.
--
-- The first version recorded a week as finished even when accounts failed
-- (an expired OpenAI key failed ten of them on Dec 13, 2026), so nobody got a
-- second try. Now a run with failures is retried with growing gaps, and the
-- week is only finished once nothing fails or the attempts run out.
--
-- templated counts the accounts whose week was too sparse for a written
-- review and got the template edition instead (weekly_template.py).
ALTER TABLE weekly_review_runs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE weekly_review_runs ADD COLUMN last_attempt_at TEXT;
ALTER TABLE weekly_review_runs ADD COLUMN templated INTEGER NOT NULL DEFAULT 0;
