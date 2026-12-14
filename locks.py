"""The 7-day edit window for logged activity.

A log is a record of what happened, and the scores, streaks, XP and weekly
reviews are all computed from it. Letting last spring's workouts be rewritten
today would let any of those be rewritten too, so a logged entry can be
corrected for a week after its date and is then fixed.

What is locked: workouts, meals, sleep, lifestyle days, study sessions, body
measurements and daily check-ins - things with a date that already passed.
What is not: goals and tasks, which are plans rather than records.

The rule is enforced here, on the server, for every path that writes a log -
the SPA's routes, the legacy /api/activities endpoints and the assistant's
proposals. The frontend shows the same rule so people are not offered an edit
the server will refuse, but it is a convenience; this is the guarantee.

Time zones: the server knows only UTC, and a person in New York at 9 PM is
already "tomorrow" in UTC. A one-day grace absorbs that, so the server never
locks a day before the person's own calendar says it should. The frontend uses
the local date without the grace, so it locks at or before the server does and
never offers an edit that would bounce.
"""

from datetime import date, datetime, timedelta, timezone

LOCK_DAYS = 7
TZ_GRACE_DAYS = 1

LOCKED_STATUS = 423


class EntryLocked(Exception):
    """A write touched a date older than the edit window."""

    def __init__(self, day):
        self.day = day
        super().__init__(
            f'Entries from {day} are locked. Logs can be changed for '
            f'{LOCK_DAYS} days after their date, then they are kept as recorded.'
        )

    def payload(self):
        return {
            'error': str(self),
            'code': 'locked',
            'date': self.day,
            'lock_days': LOCK_DAYS,
        }


def server_today():
    return datetime.now(timezone.utc).date()


def editable_from(today=None):
    """The earliest date that can still be written, as YYYY-MM-DD."""
    today = today or server_today()
    if isinstance(today, str):
        today = date.fromisoformat(today)
    return (today - timedelta(days=LOCK_DAYS + TZ_GRACE_DAYS)).isoformat()


def is_locked(day, today=None):
    """True when `day` is older than the edit window.

    A value that is not a date is never "locked": validating it is the caller's
    job, and answering a malformed date with "locked" would hide the real error.
    """
    try:
        parsed = date.fromisoformat(str(day).strip()[:10])
    except (TypeError, ValueError):
        return False
    return parsed.isoformat() < editable_from(today)


def ensure_editable(day, today=None):
    if is_locked(day, today):
        raise EntryLocked(str(day).strip()[:10])


def locked_response(day, today=None):
    """(json, 423) if `day` is locked, else None - for routes that hold a connection."""
    from flask import jsonify

    if is_locked(day, today):
        return jsonify(EntryLocked(str(day).strip()[:10]).payload()), LOCKED_STATUS
    return None
