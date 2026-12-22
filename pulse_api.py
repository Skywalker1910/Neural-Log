"""Pulse notes, their settings, and Web Push subscriptions.

The notes are written by the scheduler in assistant/proactive.py; this
blueprint only lets their owner read, mark and dismiss them, change when they
arrive, and register a device for push. Every query is scoped by the session's
user id - a note id that belongs to somebody else is a 404, exactly like a
note that does not exist.
"""
import json
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request, session

from api_support import deferred
from assistant import proactive, push

pulse_bp = Blueprint('pulse', __name__)

_get_db = None
_login_required = None

#: Where a push subscription may point. The scheduler POSTs to the endpoint,
#: so an arbitrary URL would let any account make the server send requests
#: wherever it liked. These are the push services the major browsers use.
PUSH_HOSTS = (
    'fcm.googleapis.com', 'android.googleapis.com',      # Chrome, Edge on Android, Samsung
    'push.services.mozilla.com',                          # Firefox
    'push.apple.com',                                     # Safari, iPhone home-screen apps
    'notify.windows.com',                                 # Edge on Windows
)


def init_pulse(app, get_db_connection, login_required):
    global _get_db, _login_required
    _get_db = get_db_connection
    _login_required = login_required
    app.register_blueprint(pulse_bp)


_auth = deferred(lambda: _login_required)


def _uid():
    return session.get('user_id')


def _note(row):
    return {
        'id': row['id'], 'kind': row['kind'], 'local_date': row['local_date'],
        'title': row['title'], 'body': row['body'],
        'action': json.loads(row['action']) if row['action'] else None,
        'source': row['source'], 'created_at': row['created_at'],
        'read': row['read_at'] is not None,
    }


unread_count = proactive.unread_count


# --- notes -------------------------------------------------------------------

@pulse_bp.route('/api/pulse/notes')
@_auth
def list_notes():
    conn = _get_db()
    try:
        # Live notes only, most pressing first; a few at a time, the rest wait
        # for a dismissal (assistant/proactive.py, LIFETIME_DAYS and PRIORITY).
        rows = proactive.live_notes(conn, _uid())
        return jsonify({'notes': [_note(row) for row in rows[:proactive.SHOWN]],
                        'waiting': max(0, len(rows) - proactive.SHOWN),
                        'unread': sum(1 for row in rows if row['read_at'] is None)})
    finally:
        conn.close()


def _mark(note_id, column):
    conn = _get_db()
    try:
        changed = conn.execute(
            f"UPDATE pulse_notes SET {column} = COALESCE({column}, datetime('now')) WHERE id = ? AND user_id = ?",
            (note_id, _uid())).rowcount
        conn.commit()
        if not changed:
            return jsonify({'error': 'No such note.'}), 404
        return jsonify({'success': True, 'unread': unread_count(conn, _uid())})
    finally:
        conn.close()


@pulse_bp.route('/api/pulse/notes/<int:note_id>/read', methods=['POST'])
@_auth
def read_note(note_id):
    return _mark(note_id, 'read_at')


@pulse_bp.route('/api/pulse/notes/<int:note_id>/dismiss', methods=['POST'])
@_auth
def dismiss_note(note_id):
    return _mark(note_id, 'dismissed_at')


@pulse_bp.route('/api/pulse/notes/read-all', methods=['POST'])
@_auth
def read_all():
    conn = _get_db()
    try:
        conn.execute("UPDATE pulse_notes SET read_at = datetime('now') WHERE user_id = ? AND read_at IS NULL",
                     (_uid(),))
        conn.commit()
        return jsonify({'success': True, 'unread': 0})
    finally:
        conn.close()


# --- preferences ---------------------------------------------------------------

def _push_state(conn, user_id):
    return {
        'available': push.configured(),
        'public_key': push.public_key() if push.configured() else None,
        'devices': conn.execute('SELECT COUNT(*) FROM push_subscriptions WHERE user_id = ?',
                                (user_id,)).fetchone()[0],
    }


@pulse_bp.route('/api/pulse/preferences')
@_auth
def get_preferences():
    conn = _get_db()
    try:
        return jsonify({'preferences': proactive.preferences(conn, _uid()), 'push': _push_state(conn, _uid()),
                        'daily_cap': proactive.DAILY_CAP})
    finally:
        conn.close()


@pulse_bp.route('/api/pulse/preferences', methods=['PUT'])
@_auth
def put_preferences():
    conn = _get_db()
    try:
        try:
            prefs = proactive.save_preferences(conn, _uid(), request.get_json(silent=True))
        except ValueError as error:
            return jsonify({'error': str(error)}), 400
        return jsonify({'preferences': prefs, 'push': _push_state(conn, _uid()),
                        'daily_cap': proactive.DAILY_CAP})
    finally:
        conn.close()


# --- push subscriptions -------------------------------------------------------

def _valid_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    parts = urlsplit(endpoint)
    host = (parts.hostname or '').lower()
    return parts.scheme == 'https' and any(host == h or host.endswith('.' + h) for h in PUSH_HOSTS)


def _valid_key(value, low, high):
    return (isinstance(value, str) and low <= len(value) <= high
            and all(c.isalnum() or c in '-_=' for c in value))


@pulse_bp.route('/api/pulse/push/subscribe', methods=['POST'])
@_auth
def subscribe():
    if not push.configured():
        return jsonify({'error': 'Push notifications are not set up on this server.'}), 409
    body = request.get_json(silent=True) or {}
    endpoint = body.get('endpoint')
    keys = body.get('keys') or {}
    if not _valid_endpoint(endpoint):
        return jsonify({'error': 'That push endpoint is not one this server sends to.'}), 400
    if not (_valid_key(keys.get('p256dh'), 80, 100) and _valid_key(keys.get('auth'), 16, 30)):
        return jsonify({'error': 'The subscription keys are malformed.'}), 400
    conn = _get_db()
    try:
        # A device belongs to whoever subscribed on it last.
        conn.execute(
            'INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, user_agent) VALUES (?, ?, ?, ?, ?) '
            'ON CONFLICT(endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh, '
            "auth = excluded.auth, user_agent = excluded.user_agent, created_at = datetime('now')",
            (_uid(), endpoint, keys['p256dh'], keys['auth'], (request.headers.get('User-Agent') or '')[:200]))
        conn.commit()
        proactive.save_preferences(conn, _uid(), {'push_enabled': True})
        # Remembered so signing out on this device stops its pushes.
        session['pulse_push_endpoint'] = endpoint
        return jsonify({'success': True, 'push': _push_state(conn, _uid())}), 201
    finally:
        conn.close()


@pulse_bp.route('/api/pulse/push/unsubscribe', methods=['POST'])
@_auth
def unsubscribe():
    body = request.get_json(silent=True) or {}
    endpoint = body.get('endpoint')
    conn = _get_db()
    try:
        if isinstance(endpoint, str):
            conn.execute('DELETE FROM push_subscriptions WHERE user_id = ? AND endpoint = ?', (_uid(), endpoint))
        else:
            conn.execute('DELETE FROM push_subscriptions WHERE user_id = ?', (_uid(),))
        conn.commit()
        state = _push_state(conn, _uid())
        if not state['devices']:
            proactive.save_preferences(conn, _uid(), {'push_enabled': False})
        session.pop('pulse_push_endpoint', None)
        return jsonify({'success': True, 'push': state})
    finally:
        conn.close()


def forget_device(conn, user_id, endpoint):
    """Called on sign-out: this device stops receiving this account's pushes."""
    if user_id and endpoint:
        conn.execute('DELETE FROM push_subscriptions WHERE user_id = ? AND endpoint = ?', (user_id, endpoint))
        conn.commit()


def delete_account(conn, user_id):
    """Everything Pulse notes keep about a person. The caller commits."""
    for table in ('pulse_notes', 'pulse_preferences', 'push_subscriptions'):
        conn.execute(f'DELETE FROM {table} WHERE user_id = ?', (user_id,))
