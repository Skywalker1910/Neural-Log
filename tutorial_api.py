"""The first-run walkthrough's progress, kept on the server.

The tour itself runs in the SPA (frontend/src/components/tour). What lives here
is the small set of facts that have to outlast a reload or follow a person to a
second device: which step they last saw, and whether they finished, skipped, or
sent Pulse its sample message. Schema and the meaning of each column are in
migrations/037_tutorial.sql.

## The contract

    GET /api/tutorial  ->  the state, plus `should_start`
    PUT /api/tutorial  {event: 'step'|'complete'|'skip'|'pulse_complete'|'restart', step?}

`should_start` is decided here, not in the browser, so every client agrees: the
tour offers itself until it is finished or skipped, and never again after. The
browser adds one more condition of its own (onboarding must be over), because
that state already has an endpoint.

'complete' and 'pulse_complete' run the achievements check: another module's
"Technology" category reads this table, and an unlock should land the moment it
is earned rather than on the next check-in. `evaluate_badges` is injected from
app.py, like `login_required`, so this module never imports app.
"""
import re

from flask import Blueprint, jsonify, request, session

from api_support import deferred

tutorial_bp = Blueprint('tutorial', __name__)

#: Bump when the tour gains steps worth showing to people who finished it.
TOUR_VERSION = 1

EVENTS = frozenset({'step', 'complete', 'skip', 'pulse_complete', 'restart'})

#: Step ids are short slugs the SPA defines ("home", "pulse-try"). Anything else
#: is refused rather than stored, so the column never holds free text.
STEP_ID = re.compile(r'^[a-z0-9][a-z0-9_-]{0,39}$')

_get_db = None
_login_required = None
_evaluate_badges = None


def init_tutorial(app, get_db_connection, login_required, evaluate_badges):
    global _get_db, _login_required, _evaluate_badges
    _get_db = get_db_connection
    _login_required = login_required
    _evaluate_badges = evaluate_badges
    app.register_blueprint(tutorial_bp)


_auth = deferred(lambda: _login_required)


def _row(conn, user_id):
    return conn.execute('SELECT * FROM user_tutorials WHERE user_id = ?', (user_id,)).fetchone()


def _state(row):
    if row is None:
        return {
            'version': TOUR_VERSION, 'last_step': None, 'completed_at': None,
            'skipped_at': None, 'pulse_completed_at': None, 'should_start': True,
        }
    finished = row['completed_at'] is not None and row['version'] >= TOUR_VERSION
    return {
        'version': row['version'],
        'last_step': row['last_step'],
        'completed_at': row['completed_at'],
        'skipped_at': row['skipped_at'],
        'pulse_completed_at': row['pulse_completed_at'],
        'should_start': not finished and row['skipped_at'] is None,
    }


@tutorial_bp.route('/api/tutorial')
@_auth
def get_tutorial():
    conn = _get_db()
    try:
        return jsonify(_state(_row(conn, session['user_id'])))
    finally:
        conn.close()


# Each event is one UPDATE over a row that is guaranteed to exist. COALESCE keeps
# the first time a thing happened: finishing the tour twice is still one finish.
_UPDATES = {
    'step': 'last_step = ?',
    'complete': "completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP), "
                "last_step = 'done', version = ?",
    'skip': 'skipped_at = COALESCE(skipped_at, CURRENT_TIMESTAMP)',
    'pulse_complete': 'pulse_completed_at = COALESCE(pulse_completed_at, CURRENT_TIMESTAMP)',
    # A replay. Earned facts stay; only "where am I" and "I said no" are cleared.
    'restart': 'last_step = NULL, skipped_at = NULL',
}


@tutorial_bp.route('/api/tutorial', methods=['PUT'])
@_auth
def put_tutorial():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    event = data.get('event')
    if event not in EVENTS:
        return jsonify({'success': False,
                        'message': 'event must be one of: ' + ', '.join(sorted(EVENTS))}), 400

    params = []
    if event == 'step':
        step = data.get('step')
        if not isinstance(step, str) or not STEP_ID.match(step):
            return jsonify({'success': False, 'message': 'step must be a short step id.'}), 400
        params.append(step)
    elif event == 'complete':
        params.append(TOUR_VERSION)

    user_id = session['user_id']
    conn = _get_db()
    try:
        conn.execute('INSERT OR IGNORE INTO user_tutorials (user_id, version) VALUES (?, ?)',
                     (user_id, TOUR_VERSION))
        conn.execute(f'UPDATE user_tutorials SET {_UPDATES[event]}, updated_at = CURRENT_TIMESTAMP '
                     'WHERE user_id = ?', (*params, user_id))
        conn.commit()

        newly_earned = []
        if event in ('complete', 'pulse_complete') and _evaluate_badges is not None:
            newly_earned = _evaluate_badges(conn, user_id) or []

        state = _state(_row(conn, user_id))
        state['newly_earned'] = [
            {'code': entry.get('code'), 'name': entry.get('name')} for entry in newly_earned
        ]
        return jsonify(state)
    finally:
        conn.close()
