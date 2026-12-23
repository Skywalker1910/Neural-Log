"""The "What Pulse remembers" page's endpoints, and the background memory sweep.

Its own blueprint, injected like the others so it never imports app. Every
route reads the user id from the session and passes it to assistant/memory.py,
where every query filters by it: an id belonging to someone else is a 404, not
a 403, so the response does not even confirm the memory exists.
"""
import logging
import threading
from datetime import date as _date

from flask import Blueprint, current_app, has_app_context, jsonify, request, session

from api_support import deferred
import time_zones
from assistant import actions as action_log, memory

memory_bp = Blueprint('memory', __name__)

_get_db = None
_login_required = None


def init_memory(app, get_db_connection, login_required):
    global _get_db, _login_required
    _get_db = get_db_connection
    _login_required = login_required
    app.register_blueprint(memory_bp)


_auth = deferred(lambda: _login_required)


def _today(conn=None, user_id=None):
    """The person's own date (time_zones.py); the UTC date without an account."""
    if conn is not None and user_id:
        return time_zones.local_today(conn, user_id).isoformat()
    return _date.today().strftime('%Y-%m-%d')


# --- the background sweep ---------------------------------------------------------

def _run_sweep(get_db, user_id, today):
    conn = get_db()
    try:
        memory.sweep(conn, user_id, today=today)
    except Exception:  # noqa: BLE001 - a background job must never take a worker down
        logging.getLogger(__name__).exception('Memory sweep failed for user %s', user_id)
    finally:
        conn.close()


def _dispatch(job):
    """Run a job off the request thread. Tests replace this to run it inline.

    In the test suite (TESTING) jobs are dropped unless a test opts in, so a
    scripted fake provider is never consumed by a sweep nobody asked for.
    """
    if has_app_context() and current_app.config.get('TESTING'):
        return
    threading.Thread(target=job, name='memory-sweep', daemon=True).start()


def schedule_sweep(user_id):
    """Read finished conversations for memories, in the background.

    Called when a conversation ends - "New chat", or a message that starts a
    fresh one because the last went idle. Costs nothing when there is nothing
    to read, and one extraction-model call per finished conversation otherwise.
    """
    if _get_db is None or not user_id:
        return
    get_db = _get_db
    conn = get_db()
    try:
        today = _today(conn, user_id)
    finally:
        conn.close()
    _dispatch(lambda: _run_sweep(get_db, user_id, today))


# --- the page ---------------------------------------------------------------------

def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@memory_bp.route('/api/memories')
@_auth
def list_memories():
    """Everything Pulse remembers or suggests about you. Patterns are found here
    too: SQL only, so opening the page costs nothing."""
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        memory.detect_patterns(conn, user_id, _today(conn, user_id))
        items = memory.list_memories(conn, user_id)
    finally:
        conn.close()
    return jsonify({'memories': items, 'kinds': list(memory.KINDS)})


@memory_bp.route('/api/memories', methods=['POST'])
@_auth
def create_memory():
    data = _body()
    conn = _get_db()
    try:
        memory_id, _ = memory.add(conn, session.get('user_id'), data.get('text'),
                                  kind=data.get('kind') or 'fact', source='manual')
        row = memory.get(conn, session.get('user_id'), memory_id)
    except memory.MemoryInvalid as error:
        return jsonify({'error': str(error)}), 400
    finally:
        conn.close()
    return jsonify(memory.describe(row)), 201


@memory_bp.route('/api/memories/<int:memory_id>', methods=['PUT'])
@_auth
def update_memory(memory_id):
    """Edit text or kind, pin or unpin, keep or dismiss a suggestion."""
    data = _body()
    status = data.get('status')
    if status is not None and status not in ('confirmed', 'dismissed'):
        return jsonify({'error': 'Status is confirmed or dismissed.'}), 400
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        item = memory.update(
            conn, user_id, memory_id,
            text=data.get('text'), kind=data.get('kind'),
            pinned=data.get('pinned') if isinstance(data.get('pinned'), bool) else None,
            status=status,
        )
        if item is not None and (data.get('text') is not None or data.get('kind') is not None):
            # A change by hand to something Pulse remembered: Undo of the
            # remember would now throw the edit away, so it is refused.
            action_log.note_change(conn, user_id, 'ai_memories', memory_id)
    except memory.MemoryInvalid as error:
        return jsonify({'error': str(error)}), 400
    finally:
        conn.close()
    if item is None:
        return jsonify({'error': 'No such memory.'}), 404
    return jsonify(item)


@memory_bp.route('/api/memories/<int:memory_id>', methods=['DELETE'])
@_auth
def delete_memory(memory_id):
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        before = memory.delete(conn, user_id, memory_id)
        if before is not None:
            action_log.note_change(conn, user_id, 'ai_memories', memory_id)
    finally:
        conn.close()
    if before is None:
        return jsonify({'error': 'No such memory.'}), 404
    return jsonify({'success': True})


@memory_bp.route('/api/memories/forget-all', methods=['POST'])
@_auth
def forget_everything():
    """Every memory, gone. Needs `{"confirm": true}` so a stray POST cannot."""
    if _body().get('confirm') is not True:
        return jsonify({'error': 'Send confirm: true to forget everything.'}), 400
    conn = _get_db()
    try:
        count = memory.forget_all(conn, session.get('user_id'))
    finally:
        conn.close()
    return jsonify({'success': True, 'forgotten': count})
