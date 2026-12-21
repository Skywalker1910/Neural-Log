-- The admin center becomes its own application, with its own accounts.
--
-- Until now an admin was an app account with users.is_admin = 1, signed in
-- with the same session as the daily check-in, and the admin's endpoints were
-- served by the same server as everyone else's. docs/admin/ADMIN-CENTER.md has
-- the whole argument; in short, the admin center now runs in its own container
-- on its own host, reachable from one enrolled device, behind a password and a
-- TOTP code - and admins are not users at all.
--
-- ## admins
--
-- One row per admin. totp_secret is encrypted (Fernet, NEURAL_LOG_ADMIN_KEY),
-- so a copy of the database alone does not yield working codes.
-- totp_last_counter is the time step of the last code accepted, so a code
-- cannot be replayed within its window. device_fingerprint is the SHA-256 of
-- the one client certificate this admin may sign in from. Rows are made by
-- `python -m admin.cli`, never over HTTP.
--
-- ## admin_sessions
--
-- The session cookie carries a random token; this table holds its SHA-256.
-- A session is bound to the device fingerprint it was created on and ends 15
-- minutes idle or 8 hours after it began, whichever comes first.
-- stepped_up_until is the moment a fresh TOTP code stops covering dangerous
-- actions.
--
-- ## admin_audit
--
-- Every admin action, including failed and refused ones, with who, what, the
-- target and where from. Never deleted by the app.
--
-- ## admin_login_attempts
--
-- Failed admin sign-ins, for rate limiting and for the Security zone. Kept
-- apart from login_attempts so the app's sign-in throttle and the admin's do
-- not lock each other out.
--
-- users.is_admin is dropped by 043, together with the code that read it.
CREATE TABLE IF NOT EXISTS admins (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, totp_secret TEXT NOT NULL, totp_last_counter INTEGER NOT NULL DEFAULT 0, email TEXT, device_fingerprint TEXT, device_label TEXT, disabled_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, last_login_at TIMESTAMP);

CREATE TABLE IF NOT EXISTS admin_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE, admin_id INTEGER NOT NULL, device_fingerprint TEXT, ip TEXT, user_agent TEXT, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, last_seen_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, expires_at TIMESTAMP NOT NULL, stepped_up_until TIMESTAMP, revoked_at TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_admin ON admin_sessions (admin_id, revoked_at);

CREATE TABLE IF NOT EXISTS admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, action TEXT NOT NULL, target_type TEXT, target_id TEXT, detail TEXT NOT NULL DEFAULT '{}', outcome TEXT NOT NULL DEFAULT 'ok', ip TEXT, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_admin_audit_created ON admin_audit (created_at);

CREATE TABLE IF NOT EXISTS admin_login_attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, ip TEXT, reason TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_admin_login_attempts ON admin_login_attempts (created_at);

