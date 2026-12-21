-- Email on the account: one confirmed owner per address, and a throttle on
-- the requests that send mail.
--
-- account_email.py makes an email address part of signing up, confirms it with
-- a link, lets a person change it, and lets them reset a forgotten password
-- through it. Two things in that need storage beyond 040's.
--
-- ## A confirmed address belongs to one account
--
-- Password reset finds an account by its confirmed address, so two accounts
-- confirming the same one would make "forgot my password" ambiguous - and
-- would let a second account take over the first one's way back in. The index
-- below makes that impossible in the database, whatever the code does.
-- It covers confirmed addresses only: an address typed at sign-up and never
-- confirmed proves nothing and blocks nobody. lower() because addresses are
-- compared without case; account_email stores them lower-cased anyway. 040's
-- email_verified_at is new, so no existing row can break it.
--
-- ## email_requests
--
-- Each request that makes Neural Log send mail on somebody's say-so - sending
-- a confirmation link, asking for a password reset - is noted here, so the
-- endpoints can refuse a flood: a reset form that emails anyone on demand is a
-- way to fill a stranger's inbox, and every message costs sending reputation.
--   action    'confirm' | 'forgot'
--   user_id   the account it was for, when there was one
--   ip_hash   an HMAC of the caller's address under the app's secret key, so
--             the table can count requests per address without keeping any
--             (and the export, which skips *_hash columns, never shows them)
-- Rows older than a day are deleted whenever a new one is written, like
-- login_attempts (018): the table is the size of the window, not of history.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_confirmed_email
    ON users (lower(email)) WHERE email_verified_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS email_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    user_id INTEGER,
    ip_hash TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_email_requests_user ON email_requests (action, user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_email_requests_ip ON email_requests (action, ip_hash, created_at);
