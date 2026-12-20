-- Self-service account deletion, with thirty days to change your mind.
--
-- Until now only an admin could delete an account, and deletion was immediate.
-- Somebody who wants to leave should be able to do it themselves, and somebody
-- who did it at 2 AM should be able to undo it in the morning.
--
-- So a request does not delete anything. It marks the account: is_active goes
-- to 0, which every job, the leaderboard and Pulse already skip, every session
-- and connected app is cut, and the rows stay exactly where they are. That is
-- the recovery snapshot - there is no copy to drift out of step with the
-- original. Signing in with the right password during the window lands on a
-- recovery page instead of the app. After purge_after, a background job
-- (account_api.py) deletes the account with the same code an admin uses.
--
-- ## Why two columns rather than a status
--
-- is_active = 0 alone already means "suspended by an admin", and a suspended
-- account must stay locked out. deletion_requested_at tells the two apart:
-- pending deletion is is_active = 0 AND deletion_requested_at IS NOT NULL.
-- purge_after is stored rather than computed so that changing the window later
-- does not move the date somebody was already told.
--
-- ## last_export_at
--
-- "Download my data" builds a ZIP with a PDF in it, which is the most expensive
-- request the app serves. One every few minutes per account is plenty for a
-- person and keeps a script from tying up a worker on a 1 GB box.
ALTER TABLE users ADD COLUMN deletion_requested_at TIMESTAMP;
ALTER TABLE users ADD COLUMN purge_after TIMESTAMP;
ALTER TABLE users ADD COLUMN last_export_at TIMESTAMP;

CREATE INDEX IF NOT EXISTS idx_users_purge_after ON users (purge_after)
    WHERE deletion_requested_at IS NOT NULL;
