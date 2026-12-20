"""Each account's time zone: one setting, read by everything that asks "when?".

The server's clock is UTC, which is tomorrow for an American every evening and
already Sunday morning in Kolkata while New York is still on Saturday. Several
things need the person's own clock: the Sunday letter (weekly_reviews.py, at
8 AM local), Pulse notes (assistant/proactive.py), the "today" a connected app
logs to (mcp_server.py) and the server's fallback "today" when a browser sends
none (app.client_today).

They used to read `pulse_preferences.time_zone`, a Pulse-notes setting, and the
weekly letter ignored zones altogether. Now there is one store,
`users.time_zone` (migration 039), and one way to read it: user_time_zone().
NULL means "never chosen", which reads as DEFAULT_TIME_ZONE; the API says so,
so the Settings card can offer the device's zone instead of pretending the
default was a choice. The old pulse_preferences column is left in place but
nothing reads or writes it any more.

Zone names are IANA names (Europe/London), validated against zoneinfo.
"""
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from flask import Blueprint, jsonify, request, session

from api_support import deferred

DEFAULT_TIME_ZONE = 'America/New_York'

time_zone_bp = Blueprint('time_zone', __name__)
_get_db = None
_login_required = None


@lru_cache(maxsize=1)
def _known():
    return frozenset(available_timezones())


def is_valid(name):
    """Whether `name` is an IANA zone this server knows."""
    return isinstance(name, str) and name in _known()


@lru_cache(maxsize=512)
def zone_info(name):
    """A ZoneInfo for `name`, or for the default if it is missing or unknown."""
    if is_valid(name):
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo(DEFAULT_TIME_ZONE)


def resolve(name):
    """The zone name to use for a stored value: itself if valid, else the default."""
    return name if is_valid(name) else DEFAULT_TIME_ZONE


def user_time_zone(conn, user_id):
    """The account's IANA zone name. Never None; the default if unset or unknown."""
    row = conn.execute('SELECT time_zone FROM users WHERE id = ?', (user_id,)).fetchone()
    return resolve(row['time_zone'] if row else None)


def _chosen(conn, user_id):
    row = conn.execute('SELECT time_zone FROM users WHERE id = ?', (user_id,)).fetchone()
    return bool(row and is_valid(row['time_zone']))


def set_user_time_zone(conn, user_id, name):
    """Store a new zone and commit. Raises ValueError for an unknown name."""
    if not is_valid(name):
        raise ValueError('Unknown time zone.')
    conn.execute('UPDATE users SET time_zone = ? WHERE id = ?', (name, user_id))
    conn.commit()
    return name


def local_now(conn, user_id, now=None):
    """`now` (UTC-aware; default the real clock) on the account's own clock."""
    return (now or datetime.now(timezone.utc)).astimezone(zone_info(user_time_zone(conn, user_id)))


def local_today(conn, user_id, now=None):
    """The account's own calendar date."""
    return local_now(conn, user_id, now).date()


# --- API ------------------------------------------------------------------------

def _payload(conn, user_id):
    name = user_time_zone(conn, user_id)
    return {
        'time_zone': name,
        'chosen': _chosen(conn, user_id),
        'default': DEFAULT_TIME_ZONE,
        'today': datetime.now(timezone.utc).astimezone(zone_info(name)).date().isoformat(),
    }


def init_time_zone(app, get_db_connection, login_required):
    global _get_db, _login_required
    _get_db = get_db_connection
    _login_required = login_required
    app.register_blueprint(time_zone_bp)


_auth = deferred(lambda: _login_required)


@time_zone_bp.route('/api/account/time-zone')
@_auth
def get_time_zone():
    conn = _get_db()
    try:
        return jsonify(_payload(conn, session['user_id']))
    finally:
        conn.close()


@time_zone_bp.route('/api/account/time-zone', methods=['PUT'])
@_auth
def put_time_zone():
    data = request.get_json(silent=True)
    name = data.get('time_zone') if isinstance(data, dict) else None
    if not is_valid(name):
        return jsonify({'error': 'Choose a time zone from the list, like Europe/London.'}), 400
    conn = _get_db()
    try:
        set_user_time_zone(conn, session['user_id'], name)
        return jsonify(_payload(conn, session['user_id']))
    finally:
        conn.close()
