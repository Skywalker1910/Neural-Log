-- Which accounts are test fixtures rather than people.
--
-- Synthetic accounts are created by scripts/synthetic_accounts.py to exercise
-- the app with realistic, varied data and to benchmark it. They live in the
-- same database as real accounts, so anything that reports on "users" - admin
-- stats, research exports, growth numbers - needs a reliable way to leave them
-- out. A username prefix is a convention; a column is a fact.
--
-- Nothing in the app sets this. Registration always creates a real account
-- (the default 0), and only the seeding script writes 1.
ALTER TABLE users ADD COLUMN is_synthetic INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_users_is_synthetic ON users (is_synthetic);
