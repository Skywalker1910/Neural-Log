"""Write every account's weekly review on Sunday at 9 PM US Eastern.

Until this, a review was written when its owner opened the Feed - so the people
who would most benefit from a nudge, the ones who had stopped opening the app,
never got one. Now each week closes on its own: Monday to Sunday evening is
reviewed at 9 PM Eastern, for every active account (synthetic ones included, so
the test cohort exercises the same path real people do).

How it runs. There is no cron in the container and no queue, so a daemon
thread in each Gunicorn worker wakes once a minute and asks "is a week due that
has not been done?". Most minutes the answer is one indexed lookup. When a week
is due, the workers race for a lease in SQLite; the winner writes the reviews
one account at a time, renewing the lease as it goes, and records the run.

What makes that safe:
- one finished run per week: weekly_review_runs.finished_at is checked before
  anything;
- one writer at a time: the lease, which expires, so a worker that dies
  mid-run (Gunicorn recycles workers) hands over within minutes;
- one review per account: write_review() claims the weekly_posts row exactly
  as the Feed does, and skips accounts that already have this week's review;
- catch-up: if the box was down at 9 PM, the run happens when it comes back -
  for the most recent week only, never a backlog of old ones;
- retries: a run where any account failed (an expired key, the provider down,
  a budget reached) is not finished. It runs again after 15 minutes, then 30,
  1 h, 2 h, 4 h and 6 h. Accounts already written are skipped without an AI
  call, so a retry only costs what the failed accounts cost. After
  MAX_ATTEMPTS the week is closed; `python weekly_reviews.py --retry` reopens it.

Everything a person's own request is held to still applies, including their AI
budget. A week with fewer than three recorded days is printed from a template
(weekly_template.py) without the AI. A week with nothing recorded gets a short
"quiet week" edition, unless the account did not exist yet.
"""

import logging
import os
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

REVIEW_TZ = ZoneInfo('America/New_York')
REVIEW_HOUR = 21                  # 9 PM, local to REVIEW_TZ
SUNDAY = 6
LEASE_NAME = 'weekly_reviews'
LEASE_SECONDS = 300
POLL_SECONDS = 60
RETRY_FIRST_MINUTES = 15          # then doubling...
RETRY_MAX_MINUTES = 360           # ...up to six hours apart
MAX_ATTEMPTS = 8                  # about a day of retries
_STAMP = '%Y-%m-%d %H:%M:%S'

_started = False
_start_lock = threading.Lock()


def due_week_end(now=None):
    """The Sunday whose review should exist by `now` (a UTC-aware datetime).

    Sunday before 9 PM Eastern, that is the previous Sunday; from 9 PM on, it
    is today. Eastern time is used in full, so daylight saving moves the UTC
    hour and the review stays at 9 PM on the clock people in Eastern time read.
    """
    local = (now or datetime.now(timezone.utc)).astimezone(REVIEW_TZ)
    days_since_sunday = (local.weekday() - SUNDAY) % 7
    sunday = local.date() - timedelta(days=days_since_sunday)
    if days_since_sunday == 0 and local.hour < REVIEW_HOUR:
        sunday -= timedelta(days=7)
    return sunday


def _acquire(conn, holder):
    acquired = conn.execute(
        'INSERT INTO job_leases (name, holder, expires_at) '
        "VALUES (?, ?, datetime('now', ?)) "
        'ON CONFLICT(name) DO UPDATE SET holder = excluded.holder, expires_at = excluded.expires_at '
        "WHERE job_leases.expires_at < datetime('now') OR job_leases.holder = excluded.holder",
        (LEASE_NAME, holder, f'+{LEASE_SECONDS} seconds'),
    ).rowcount
    conn.commit()
    return bool(acquired)


def _release(conn, holder):
    conn.execute('DELETE FROM job_leases WHERE name = ? AND holder = ?', (LEASE_NAME, holder))
    conn.commit()


def retry_delay(attempts):
    """How long after attempt number `attempts` (1-based) the next one may run."""
    return timedelta(minutes=min(RETRY_MAX_MINUTES, RETRY_FIRST_MINUTES * 2 ** (attempts - 1)))


def _not_due(conn, week_end, now):
    """Why this week should not run now - finished, or waiting to retry - or None."""
    row = conn.execute('SELECT finished_at, attempts, last_attempt_at FROM weekly_review_runs '
                       'WHERE week_end = ?', (week_end.isoformat(),)).fetchone()
    if not row:
        return None
    if row['finished_at']:
        return 'finished'
    if row['attempts'] and row['last_attempt_at']:
        last = datetime.strptime(row['last_attempt_at'], _STAMP).replace(tzinfo=timezone.utc)
        if now < last + retry_delay(row['attempts']):
            return 'waiting to retry'
    return None


def run_due(get_db_connection, now=None, holder=None, force=False):
    """Write the due week's reviews if nobody has. Returns the tally, or None.

    Safe to call from any number of processes at once, and as often as you
    like: once a week is finished, or waiting for its next retry, a call is a
    cheap no-op. `force` runs it anyway (the manual `--retry`).
    """
    from assistant import config
    import feed_api

    now = now or datetime.now(timezone.utc)
    week_end = due_week_end(now)
    holder = holder or f'{os.getpid()}-{uuid.uuid4().hex[:8]}'
    conn = get_db_connection()
    try:
        # Nothing to write with: check again next minute, record nothing, so
        # configuring the assistant on a Monday still gets that week written.
        if not config.is_configured() or (not force and _not_due(conn, week_end, now)):
            return None
        if not _acquire(conn, holder):
            return None
        # Another worker may have run it between the check and the lease.
        if not force and _not_due(conn, week_end, now):
            return None

        conn.execute('INSERT OR IGNORE INTO weekly_review_runs (week_end) VALUES (?)',
                     (week_end.isoformat(),))
        conn.commit()
        accounts = [row['id'] for row in conn.execute(
            'SELECT id FROM users WHERE COALESCE(is_active, 1) = 1 ORDER BY id')]
        tally = {'accounts': len(accounts), 'written': 0, 'templated': 0, 'already_written': 0,
                 'no_activity': 0, 'failed': 0}

        for user_id in accounts:
            if not _acquire(conn, holder):        # renew; lost it means stop
                log.warning('weekly reviews: lease lost at user %s', user_id)
                return None
            try:
                status, body = feed_api.write_review(conn, user_id, week_end, scheduled=True)
            except Exception:  # noqa: BLE001 - one account must not stop the rest
                log.exception('weekly reviews: user %s failed', user_id)
                status, body = 500, {}
            key = {201: 'written', 200: 'already_written', 422: 'no_activity'}.get(status, 'failed')
            if key == 'written' and body.get('source') == 'template':
                key = 'templated'
            tally[key] += 1

        # The counts describe this attempt: on a retry, accounts written last
        # time show up as already_written.
        attempts = conn.execute('SELECT attempts FROM weekly_review_runs WHERE week_end = ?',
                                (week_end.isoformat(),)).fetchone()['attempts'] + 1
        finished = tally['failed'] == 0 or attempts >= MAX_ATTEMPTS
        conn.execute(
            "UPDATE weekly_review_runs SET finished_at = CASE WHEN ? THEN datetime('now') END, "
            'attempts = ?, last_attempt_at = ?, accounts = ?, written = ?, templated = ?, '
            'already_written = ?, no_activity = ?, failed = ? WHERE week_end = ?',
            (finished, attempts, now.astimezone(timezone.utc).strftime(_STAMP), tally['accounts'],
             tally['written'], tally['templated'], tally['already_written'], tally['no_activity'],
             tally['failed'], week_end.isoformat()),
        )
        conn.commit()
        if tally['failed'] and finished:
            log.warning('weekly reviews for %s: giving up after %s attempts: %s', week_end, attempts, tally)
        elif tally['failed']:
            log.warning('weekly reviews for %s: attempt %s, retrying in %s: %s',
                        week_end, attempts, retry_delay(attempts), tally)
        else:
            log.info('weekly reviews for %s: %s', week_end, tally)
        return {'week_end': week_end.isoformat(), 'attempt': attempts, 'finished': finished, **tally}
    finally:
        try:
            _release(conn, holder)
        finally:
            conn.close()


def start(get_db_connection):
    """Start the once-a-minute check in this process. Idempotent.

    Called from Gunicorn's post_fork hook, so it runs in each worker and never
    in the dev server or the tests. NEURAL_LOG_WEEKLY_REVIEWS=0 turns it off.
    """
    global _started
    if os.environ.get('NEURAL_LOG_WEEKLY_REVIEWS', '1') == '0':
        return
    with _start_lock:
        if _started:
            return
        _started = True

    holder = f'{os.getpid()}-{uuid.uuid4().hex[:8]}'

    def loop():
        stop = threading.Event()
        # Spread the workers out so they do not all knock at the same second.
        stop.wait(random.uniform(5, 30))
        while True:
            try:
                run_due(get_db_connection, holder=holder)
            except Exception:  # noqa: BLE001 - the thread must outlive one bad minute
                log.exception('weekly reviews: check failed')
            stop.wait(POLL_SECONDS)

    threading.Thread(target=loop, name='weekly-reviews', daemon=True).start()


if __name__ == '__main__':
    # By hand, e.g. after configuring the assistant: write the due week now.
    #   docker compose exec app python weekly_reviews.py
    # --retry runs it even if it is finished or waiting for its next retry,
    # e.g. right after replacing an expired key. Written accounts are skipped.
    import sys
    logging.basicConfig(level=logging.INFO)
    import app
    print(run_due(app.get_db_connection, force='--retry' in sys.argv[1:])
          or 'nothing due (finished, waiting to retry, or the assistant is not configured)')
