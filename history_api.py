"""Every logged entry of one kind, paged, sortable and filterable by date.

The workspaces show a handful of recent entries; this is the "see all" behind
them. One endpoint for every kind rather than one per workspace, because the
page that reads it is one page: a date filter, a sort, a list, and for each row
where to go to change it and whether it can still be changed.

Each row is reduced to the same small shape - id, date, title, detail, href,
locked - so the client renders one list for all of them and does not grow a
branch per kind. The workspace remains the place an entry is edited; the row
links there.
"""

from datetime import date as _date

from flask import Blueprint, jsonify, request, session

import locks

history_bp = Blueprint('history', __name__)

_get_db = None
_login_required = None

PER_PAGE_DEFAULT = 20
PER_PAGE_MAX = 100


def init_history(app, get_db_connection, login_required):
    global _get_db, _login_required
    _get_db = get_db_connection
    _login_required = login_required
    app.register_blueprint(history_bp)


def _auth(view):
    def wrapper(*args, **kwargs):
        return _login_required(view)(*args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


def _minutes(value):
    if not value:
        return None
    hours, minutes = divmod(int(value), 60)
    return f'{hours}h {minutes:02d}m' if hours else f'{minutes} min'


def _join(*parts):
    return ' · '.join(str(p) for p in parts if p not in (None, ''))


# Each kind: a query yielding (id, date, ...) for one user, and a function that
# turns one of its rows into a title, a detail line and a link.
KINDS = {
    'workouts': (
        'SELECT id, date, name, total_sets, total_volume, duration_seconds '
        'FROM workout_sessions WHERE user_id = ?',
        lambda r: (
            r['name'] or 'Workout',
            _join(f"{r['total_sets']} sets" if r['total_sets'] else None,
                  f"{round(r['total_volume']):,} kg" if r['total_volume'] else None,
                  _minutes((r['duration_seconds'] or 0) // 60)),
            f"/training/{r['id']}",
        ),
    ),
    'meals': (
        # One row per day: a day's meals are edited together, on its Nutrition page.
        'SELECT MIN(fe.id) AS id, fe.date, COUNT(*) AS entries, '
        'GROUP_CONCAT(DISTINCT fe.meal) AS meals, '
        'SUM(fe.grams * COALESCE(f.kcal_per_100g, 0) / 100.0) AS kcal '
        'FROM food_entries fe LEFT JOIN foods f ON f.id = fe.food_id '
        'WHERE fe.user_id = ? GROUP BY fe.date',
        lambda r: (
            f"{r['entries']} {'item' if r['entries'] == 1 else 'items'}",
            _join(f"{round(r['kcal']):,} kcal" if r['kcal'] else None,
                  ', '.join(sorted((r['meals'] or '').split(',')))),
            f"/nutrition?date={r['date']}",
        ),
    ),
    'sleep': (
        'SELECT id, date, bedtime, wake_time, duration_minutes, quality '
        'FROM sleep_entries WHERE user_id = ?',
        lambda r: (
            _minutes(r['duration_minutes']) or 'Night',
            _join(f"{r['bedtime']} → {r['wake_time']}" if r['bedtime'] and r['wake_time'] else None,
                  f"quality {r['quality']}/5" if r['quality'] else None),
            f"/lifestyle?date={r['date']}",
        ),
    ),
    'lifestyle': (
        'SELECT id, date, water_ml, steps, mood FROM lifestyle_days WHERE user_id = ?',
        lambda r: (
            _join(f"{r['steps']:,} steps" if r['steps'] else None,
                  f"{r['water_ml'] / 1000:.1f} L water" if r['water_ml'] else None) or 'Day',
            f"mood {r['mood']}/5" if r['mood'] else '',
            f"/lifestyle?date={r['date']}",
        ),
    ),
    'study': (
        'SELECT s.id, s.date, s.duration_minutes, s.focus_rating, t.name AS topic '
        'FROM learning_sessions s LEFT JOIN learning_topics t ON t.id = s.topic_id '
        'WHERE s.user_id = ?',
        lambda r: (
            r['topic'] or 'Study session',
            _join(_minutes(r['duration_minutes']),
                  f"focus {r['focus_rating']}/5" if r['focus_rating'] else None),
            '/learning',
        ),
    ),
    'measurements': (
        'SELECT id, date, metric, value, unit FROM body_measurements WHERE user_id = ?',
        lambda r: (
            (r['metric'] or '').replace('_', ' ').capitalize(),
            f"{r['value']:g} {r['unit'] or ''}".strip(),
            '/training',
        ),
    ),
    'checkins': (
        'SELECT MAX(dl.id) AS id, dl.date, MAX(dl.completion_pct) AS completion_pct, '
        'MAX(dl.items_completed) AS done, MAX(dl.items_total) AS total, '
        'MAX(ds.daily_score) AS daily_score '
        'FROM daily_log dl LEFT JOIN daily_scores ds '
        'ON ds.user_id = dl.user_id AND ds.date = dl.date '
        'WHERE dl.user_id = ? GROUP BY dl.date',
        lambda r: (
            f"Daily score {round(r['daily_score'])}" if r['daily_score'] is not None else 'Checked in',
            _join(f"{r['done']} of {r['total']} done" if r['total'] else None,
                  f"{round(r['completion_pct'])}% complete" if r['completion_pct'] is not None else None),
            f"/today?date={r['date']}",
        ),
    ),
}


def _date_arg(name):
    raw = (request.args.get(name) or '').strip()
    if not raw:
        return None
    try:
        return _date.fromisoformat(raw).isoformat()
    except ValueError:
        return False


def _int_arg(name, default, low, high):
    try:
        return max(low, min(high, int(request.args.get(name, default))))
    except (TypeError, ValueError):
        return default


@history_bp.route('/api/history/<kind>')
@_auth
def history(kind):
    if kind not in KINDS:
        return jsonify({'error': f'unknown kind; one of {", ".join(KINDS)}'}), 404

    start, end = _date_arg('from'), _date_arg('to')
    if start is False or end is False:
        return jsonify({'error': 'from and to must be YYYY-MM-DD'}), 400
    order = 'ASC' if request.args.get('sort') == 'asc' else 'DESC'
    per_page = _int_arg('per_page', PER_PAGE_DEFAULT, 1, PER_PAGE_MAX)
    page = _int_arg('page', 1, 1, 100000)

    inner, describe = KINDS[kind]
    where, params = ['1 = 1'], [session.get('user_id')]
    if start:
        where.append('date >= ?')
        params.append(start)
    if end:
        where.append('date <= ?')
        params.append(end)
    scoped = f'SELECT * FROM ({inner}) WHERE {" AND ".join(where)}'

    conn = _get_db()
    try:
        total = conn.execute(f'SELECT COUNT(*) FROM ({scoped})', params).fetchone()[0]
        rows = conn.execute(
            f'{scoped} ORDER BY date {order}, id {order} LIMIT ? OFFSET ?',
            [*params, per_page, (page - 1) * per_page],
        ).fetchall()
    finally:
        conn.close()

    items = []
    for row in rows:
        title, detail, href = describe(row)
        items.append({
            'id': row['id'],
            'date': row['date'],
            'title': title,
            'detail': detail,
            'href': href,
            'locked': locks.is_locked(row['date']),
        })

    return jsonify({
        'kind': kind,
        'items': items,
        'total': total,
        'page': page,
        'per_page': per_page,
        'editable_from': locks.editable_from(),
        'lock_days': locks.LOCK_DAYS,
    })
