-- Indexes for the reads that got slow, and three that only ever cost writes.
--
-- The leaderboard sums every visible account's XP. idx_daily_xp_user_date
-- found each account's rows, but SUM(total_xp) then had to fetch every row from
-- the table to read one column. With total_xp in the index the sum is answered
-- from the index alone: on a 1,000-account benchmark the overall sum went from
-- about 60 ms to 16 ms, and the monthly one (now a date range rather than
-- LIKE, which no index can serve) to 4 ms.
--
-- The new index begins with (user_id, date), so it also serves every query the
-- old one did; the old one goes. daily_log and daily_scores each carried an
-- explicit (user_id, date) index on top of the identical one SQLite already
-- builds for their UNIQUE(user_id, date) constraint. A duplicate index is never
-- chosen over its twin; it is only extra work on every check-in, so those go
-- too.
--
-- routines had no index at all, so the Training page's routine list scanned
-- every account's routines.

CREATE INDEX IF NOT EXISTS idx_daily_xp_user_date_xp ON daily_xp (user_id, date, total_xp);
DROP INDEX IF EXISTS idx_daily_xp_user_date;

DROP INDEX IF EXISTS idx_daily_log_user_date;
DROP INDEX IF EXISTS idx_daily_scores_user_date;

CREATE INDEX IF NOT EXISTS idx_routines_user ON routines (user_id, archived);
