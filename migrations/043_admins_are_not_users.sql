-- Admins are not users (docs/admin/ADMIN-CENTER.md).
--
-- Admins now live in their own table (042), so users.is_admin goes. Three
-- tables recorded which user acted as admin: invite_codes.created_by,
-- account_requests.decided_by and email_campaigns.created_by. Each gains a
-- *_by_name column with the acting admin's username, backfilled from the user
-- id it held, so the history keeps reading correctly. From now on the id
-- columns hold an admins.id.
--
-- invite_codes.created_by also carried a foreign key to users, which no longer
-- describes it, and was NOT NULL. SQLite cannot drop a constraint in place, so
-- the table is rebuilt with the same columns, the redeemer's key kept, and
-- created_by free of both. The copy keeps ids, so nothing pointing at a code
-- (account_requests.invite_code_id) moves.
ALTER TABLE invite_codes ADD COLUMN created_by_name TEXT;
UPDATE invite_codes SET created_by_name = (SELECT username FROM users WHERE users.id = invite_codes.created_by);

CREATE TABLE invite_codes_new (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT    UNIQUE NOT NULL,
    label           TEXT,
    created_by      INTEGER,
    used_by         INTEGER,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    used_at         TIMESTAMP,
    revoked         INTEGER DEFAULT 0,
    created_by_name TEXT,
    FOREIGN KEY (used_by) REFERENCES users (id)
);
INSERT INTO invite_codes_new (id, code, label, created_by, used_by, created_at, used_at, revoked, created_by_name)
    SELECT id, code, label, NULL, used_by, created_at, used_at, revoked, created_by_name FROM invite_codes;
DROP TABLE invite_codes;
ALTER TABLE invite_codes_new RENAME TO invite_codes;

ALTER TABLE account_requests ADD COLUMN decided_by_name TEXT;
UPDATE account_requests SET decided_by_name = (SELECT username FROM users WHERE users.id = account_requests.decided_by),
                            decided_by = NULL
    WHERE decided_by IS NOT NULL;

ALTER TABLE email_campaigns ADD COLUMN created_by_name TEXT;
UPDATE email_campaigns SET created_by_name = (SELECT username FROM users WHERE users.id = email_campaigns.created_by),
                           created_by = NULL
    WHERE created_by IS NOT NULL;

ALTER TABLE users DROP COLUMN is_admin;
