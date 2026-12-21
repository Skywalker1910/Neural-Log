-- Email: one outbox, confirmed addresses, preferences, and account requests.
--
-- Neural Log starts sending email: invitations, confirming an address, password
-- resets, the Sunday letter, account notices and product news. mailer.py owns
-- all of it; this migration is its storage.
--
-- ## The outbox
--
-- Nothing is sent inside a request. A request writes a row to email_outbox in
-- its own transaction - so an email exists exactly when the change it describes
-- does - and a background thread (mailer.start) sends it, retrying with backoff.
-- A slow or failing mail server can then never fail a sign-up or a reset. The
-- message is rendered when it is queued, so what was sent is what is stored.
-- `dedupe_key` makes a notice that must go once (the 7-day deletion reminder,
-- one letter per week) safe to queue twice.
--
-- ## Confirmed addresses
--
-- users.email has been optional and unchecked since the beginning. An address
-- only receives mail once its owner has clicked a link sent to it:
-- email_verified_at records when, for the address that is in users.email now.
-- Changing the address clears it.
--
-- ## Tokens are stored hashed, and links do not outlive their email
--
-- email_tokens holds the SHA-256 of each link's token, never the token itself,
-- so a copy of the database cannot reset anybody's password. Each token has one
-- purpose (confirm, reset), an expiry, and is spent on first use. The email
-- that carried the link is queued with it, so once that message is sent its
-- body is blanked in the outbox (mailer.Kind.has_link_secret).
--
-- ## Preferences
--
-- Essential mail (resets, security notices, account notices) always goes to a
-- confirmed address. The two optional kinds have a switch each:
--   weekly_letter   'off' | 'notice' (a link to the letter) | 'full' (its text)
--   product_news    1 | 0
-- No row means the defaults: the letter as a notice, news on. The letter is
-- about a person's health and habits, so its full text goes by email only when
-- they ask for it.
--
-- email_suppressions is the do-not-send list: addresses that bounced or
-- complained (SES also keeps its own) and addresses an admin blocked.
--
-- ## Account requests
--
-- The public "Request an account" form writes here; an admin approves (which
-- creates a single-use invite code and sends the invitation) or declines.
CREATE TABLE IF NOT EXISTS email_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, sender TEXT NOT NULL, to_address TEXT NOT NULL, user_id INTEGER, campaign_id INTEGER, subject TEXT NOT NULL, html_body TEXT NOT NULL, text_body TEXT NOT NULL, headers_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, last_error TEXT, message_id TEXT, dedupe_key TEXT UNIQUE, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, sent_at TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_email_outbox_due ON email_outbox (status, next_attempt_at);
CREATE INDEX IF NOT EXISTS idx_email_outbox_campaign ON email_outbox (campaign_id) WHERE campaign_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_email_outbox_user ON email_outbox (user_id);

ALTER TABLE users ADD COLUMN email_verified_at TIMESTAMP;

CREATE TABLE IF NOT EXISTS email_tokens (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, purpose TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, email TEXT NOT NULL, expires_at TIMESTAMP NOT NULL, used_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_email_tokens_user ON email_tokens (user_id, purpose);

CREATE TABLE IF NOT EXISTS email_preferences (user_id INTEGER PRIMARY KEY, weekly_letter TEXT NOT NULL DEFAULT 'notice', product_news INTEGER NOT NULL DEFAULT 1, updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS email_suppressions (address TEXT PRIMARY KEY, reason TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS email_campaigns (id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, body TEXT NOT NULL, created_by INTEGER, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, sent_at TIMESTAMP, recipients INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS account_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL, note TEXT, status TEXT NOT NULL DEFAULT 'pending', ip TEXT, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, decided_at TIMESTAMP, decided_by INTEGER, invite_code_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_account_requests_status ON account_requests (status, created_at);
CREATE INDEX IF NOT EXISTS idx_account_requests_email ON account_requests (email);
