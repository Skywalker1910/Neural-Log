"""Write every account's weekly letter on Sunday at 8 AM, in that person's own time zone.

Until this, a review was written when its owner opened the Feed - so the people
who would most benefit from a nudge, the ones who had stopped opening the app,
never got one. Then every letter was written at 9 PM US Eastern on Sunday, for
everyone at once, which kept people waiting through their whole weekend (and
meant 6:30 AM Monday in Kolkata). Now each account's letter is written at
08:00 on Sunday on its own clock (users.time_zone, see time_zones.py), for
every active account (synthetic ones included, so the test cohort exercises
the same path real people do).

## Which week a letter covers

A letter is keyed by a Sunday, `week_end`, and covers Monday to that Sunday -
the same keys, snapshots and Feed archive as before. The letter written at
8 AM on Sunday is the one keyed by *that* Sunday: it reads Monday to Saturday
in full plus whatever Sunday already holds (usually last night's sleep). The
alternative, the Monday-to-Sunday that ended eight days earlier, would make
every letter a week stale, which is the opposite of what moving it to the
morning is for. Activity logged later on Sunday is not in that week's letter;
a person who wants it in can rewrite the week from the Feed.

So: from 08:00 local on Sunday the due week is the one ending today; before
that (and all week until next Sunday 08:00) it is the one ending last Sunday.
due_week_end() is that rule, and the Feed uses it too for its latest week.

## How it runs

There is no cron in the container and no queue, so a daemon thread in each
Gunicorn worker wakes once a minute and asks "is anyone's letter due that has
not been done?". That is two small queries: active accounts with their zones,
and those accounts' state for their due weeks. When something is due, the
workers race for a lease in SQLite; the winner writes the due letters one
account at a time, renewing the lease as it goes, and records each outcome.

What makes that safe:
- one letter per account and week: weekly_posts is UNIQUE on (user, week_end)
  and write_review() claims the row exactly as the Feed does, so an account
  that already has the week's letter is skipped without an AI call;
- one attempt record per account and week: weekly_review_accounts (039), whose
  finished_at is checked before anything;
- one writer at a time: the lease, which expires, so a worker that dies
  mid-run (Gunicorn recycles workers) hands over within minutes;
- catch-up: if the box was down at someone's 08:00, their letter is written
  when it comes back - for their most recent week only, never a backlog;
- retries: an account that failed (an expired key, the provider down, a
  budget reached) is tried again after 15 minutes, then 30, 1 h, 2 h, 4 h and
  6 h. After MAX_ATTEMPTS it is given up for that week;
  `python weekly_reviews.py --retry` tries everyone's due week again.
- a zone change: the due week is worked out from the zone at that minute. A
  change can only move someone's due moment by about a day, and the letter is
  keyed by the Sunday, so it can neither skip a week nor write one twice.

weekly_review_runs (025/026) stays as the per-week summary for operators:
how many accounts were written, templated, quiet or failed, and finished_at
once every account that has reached that week is done.

## The switch-over from 9 PM Eastern

Migration 039 closes the most recent week the old job finished for every
account, so nobody is written that week again. Letters from the old job use
the same Sunday keys, so the new scheduler finds them (200, no AI call) in
any case. Deployed on a Sunday before 9 PM Eastern, everyone whose 08:00 has
passed gets today's letter at once, and the rest at their 08:00.

Everything a person's own request is held to still applies, including their AI
budget. A week with fewer than three recorded days is printed from a template
(weekly_template.py) without the AI. A week with nothing recorded gets a short
"quiet week" edition, unless the account did not exist yet.

Once an account's letter for its due week exists, by this run or because the
Feed wrote it first, its email is queued (email_letter.py): a notice or the
full letter, by the person's choice, once per week, never at the letter's
expense.
"""

import logging
import os
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone

import email_letter
import time_zones

log = logging.getLogger(__name__)

REVIEW_HOUR = 8                   # 8 AM, on each account's own clock
SUNDAY = 6
LEASE_NAME = 'weekly_reviews'
LEASE_SECONDS = 300
POLL_SECONDS = 60
RETRY_FIRST_MINUTES = 15          # then doubling...
RETRY_MAX_MINUTES = 360           # ...up to six hours apart
MAX_ATTEMPTS = 8                  # about a day of retries
_STAMP = '%Y-%m-%d %H:%M:%S'
_OUTCOMES = {201: 'written', 200: 'already_written', 422: 'no_activity'}
_COUNTS = ('written', 'templated', 'already_written', 'no_activity', 'failed')

_started = False
_start_lock = threading.Lock()


def due_week_end(now=None, zone=time_zones.DEFAULT_TIME_ZONE):
    """The Sunday whose letter should exist by `now` (UTC-aware) for someone in `zone`.

    Sunday before 8 AM local, that is the previous Sunday; from 8 AM on, it is
    today. The zone is used in full, so daylight saving moves the UTC hour and
    the letter stays at 8 AM on the clock the person reads.
    """
    local = (now or datetime.now(timezone.utc)).astimezone(time_zones.zone_info(zone))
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


def _waiting(row, now):
    """Whether an account's state for a week means "not now": finished, or
    waiting for its next retry."""
    if not row:
        return False
    if row['finished_at']:
        return True
    if row['attempts'] and row['last_attempt_at']:
        last = datetime.strptime(row['last_attempt_at'], _STAMP).replace(tzinfo=timezone.utc)
        return now < last + retry_delay(row['attempts'])
    return False


def _due(conn, now, force=False):
    """[(user_id, week_end)] whose letter should be attempted now, in user order."""
    accounts = [(row['id'], due_week_end(now, row['time_zone'])) for row in conn.execute(
        'SELECT id, time_zone FROM users WHERE COALESCE(is_active, 1) = 1 ORDER BY id')]
    if force:
        return accounts
    weeks = sorted({week.isoformat() for _, week in accounts})
    if not weeks:
        return []
    state = {(row['user_id'], row['week_end']): row for row in conn.execute(
        'SELECT user_id, week_end, attempts, last_attempt_at, finished_at FROM weekly_review_accounts '
        f'WHERE week_end IN ({", ".join("?" for _ in weeks)})', weeks)}
    return [(user_id, week) for user_id, week in accounts
            if not _waiting(state.get((user_id, week.isoformat())), now)]


def _record(conn, user_id, week_end, outcome, now):
    """Store one attempt. Returns (attempts so far, finished)."""
    row = conn.execute('SELECT attempts FROM weekly_review_accounts WHERE user_id = ? AND week_end = ?',
                       (user_id, week_end.isoformat())).fetchone()
    attempts = (row['attempts'] if row else 0) + 1
    finished = outcome != 'failed' or attempts >= MAX_ATTEMPTS
    stamp = now.astimezone(timezone.utc).strftime(_STAMP)
    conn.execute(
        'INSERT INTO weekly_review_accounts (user_id, week_end, attempts, last_attempt_at, outcome, finished_at) '
        'VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_id, week_end) DO UPDATE SET attempts = excluded.attempts, '
        'last_attempt_at = excluded.last_attempt_at, outcome = excluded.outcome, finished_at = excluded.finished_at',
        (user_id, week_end.isoformat(), attempts, stamp, outcome, stamp if finished else None),
    )
    conn.commit()
    return attempts, finished


def _summarise(conn, week_end, now):
    """Refresh the week's row in weekly_review_runs from its accounts' outcomes."""
    key = week_end.isoformat()
    conn.execute('INSERT OR IGNORE INTO weekly_review_runs (week_end) VALUES (?)', (key,))
    rows = conn.execute('SELECT attempts, outcome, finished_at FROM weekly_review_accounts '
                        "WHERE week_end = ? AND outcome != 'closed'", (key,)).fetchall()
    counts = {name: sum(1 for row in rows if row['outcome'] == name) for name in _COUNTS}
    unfinished = any(not row['finished_at'] for row in rows)
    conn.execute(
        'UPDATE weekly_review_runs SET accounts = ?, written = ?, templated = ?, already_written = ?, '
        'no_activity = ?, failed = ?, attempts = ?, last_attempt_at = ?, '
        "finished_at = CASE WHEN ? THEN NULL ELSE COALESCE(finished_at, datetime('now')) END "
        'WHERE week_end = ?',
        (len(rows), *(counts[name] for name in _COUNTS), max((row['attempts'] for row in rows), default=0),
         now.astimezone(timezone.utc).strftime(_STAMP), unfinished, key),
    )
    conn.commit()


def run_due(get_db_connection, now=None, holder=None, force=False):
    """Write every letter that is due and not yet done. Returns this pass's tally, or None.

    Safe to call from any number of processes at once, and as often as you
    like: when every account's due week is finished or waiting for its next
    retry, a call is a cheap no-op. `force` tries everyone's due week anyway
    (the manual `--retry`); accounts with a letter are skipped without an AI call.

    The tally counts the accounts attempted in this pass: `attempt` is the
    highest attempt number among them and `finished` whether none of them
    needs another try. `week_end` is the latest week attempted.
    """
    from assistant import config
    import feed_api

    now = now or datetime.now(timezone.utc)
    holder = holder or f'{os.getpid()}-{uuid.uuid4().hex[:8]}'
    conn = get_db_connection()
    try:
        # Nothing to write with: check again next minute, record nothing, so
        # configuring the assistant on a Monday still gets that week written.
        if not config.is_configured() or not _due(conn, now, force):
            return None
        if not _acquire(conn, holder):
            return None
        # Another worker may have written some between the check and the lease.
        due = _due(conn, now, force)
        if not due:
            return None

        tally = {'accounts': len(due), **{name: 0 for name in _COUNTS}}
        attempt, finished_all, weeks = 0, True, set()
        for user_id, week_end in due:
            if not _acquire(conn, holder):        # renew; lost it means stop
                log.warning('weekly reviews: lease lost at user %s', user_id)
                break
            try:
                status, body = feed_api.write_review(conn, user_id, week_end, scheduled=True)
            except Exception:  # noqa: BLE001 - one account must not stop the rest
                log.exception('weekly reviews: user %s failed', user_id)
                status, body = 500, {}
            outcome = _OUTCOMES.get(status, 'failed')
            if outcome == 'written' and body.get('source') == 'template':
                outcome = 'templated'
            tally[outcome] += 1
            # The letter exists (just written, or opened in the Feed first):
            # queue its email, once per week. Committed with the record below;
            # it can never fail the letter (email_letter.queue_letter).
            if outcome in ('written', 'templated', 'already_written'):
                email_letter.queue_letter(conn, user_id, week_end, body)
            attempts, finished = _record(conn, user_id, week_end, outcome, now)
            attempt = max(attempt, attempts)
            finished_all = finished_all and finished
            weeks.add(week_end)
            if outcome == 'failed' and finished:
                log.warning('weekly reviews for %s: user %s, giving up after %s attempts',
                            week_end, user_id, attempts)
            elif outcome == 'failed':
                log.warning('weekly reviews for %s: user %s, attempt %s, retrying in %s',
                            week_end, user_id, attempts, retry_delay(attempts))

        for week_end in weeks:
            _summarise(conn, week_end, now)
        if not weeks:
            return None
        log.info('weekly reviews: %s', tally)
        return {'week_end': max(weeks).isoformat(), 'weeks': sorted(w.isoformat() for w in weeks),
                'attempt': attempt, 'finished': finished_all, **tally}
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
          or 'nothing due (all finished, waiting to retry, or the assistant is not configured)')
