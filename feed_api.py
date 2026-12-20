"""The weekly feed and review-before-save AI journal summaries."""
import json
from datetime import date as _date, datetime, timedelta

from flask import Blueprint, jsonify, request, session

import time_zones
import weekly_reviews
import weekly_template
from assistant import agent, config, usage, weekly
from api_support import deferred

feed_bp = Blueprint('feed', __name__)
_get_db = None
_login_required = None


def init_feed(app, get_db_connection, login_required):
    global _get_db, _login_required
    _get_db = get_db_connection
    _login_required = login_required
    app.register_blueprint(feed_bp)


_auth = deferred(lambda: _login_required)


def _day(raw=None):
    try:
        return datetime.strptime(raw, '%Y-%m-%d').date() if raw else _date.today()
    except (TypeError, ValueError):
        return _date.today()


def _weekly_data(conn, user_id, end):
    start = end - timedelta(days=6)
    dates = [(start + timedelta(days=offset)).isoformat() for offset in range(7)]
    nutrition = {
        row['date']: dict(row) for row in conn.execute(
            'SELECT e.date, SUM(f.kcal_per_100g * e.grams / 100.0) AS calories, '
            'SUM(f.protein_per_100g * e.grams / 100.0) AS protein '
            'FROM food_entries e JOIN foods f ON f.id = e.food_id '
            'WHERE e.user_id = ? AND e.date BETWEEN ? AND ? GROUP BY e.date',
            (user_id, dates[0], dates[-1]),
        )
    }
    training = {
        row['date']: dict(row) for row in conn.execute(
            'SELECT date, COUNT(*) AS sessions, SUM(total_sets) AS sets, '
            'SUM(total_volume) AS volume FROM workout_sessions '
            'WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY date',
            (user_id, dates[0], dates[-1]),
        )
    }
    sleep = {row['date']: dict(row) for row in conn.execute(
        'SELECT date, duration_minutes FROM sleep_entries WHERE user_id = ? AND date BETWEEN ? AND ?',
        (user_id, dates[0], dates[-1]),
    )}
    lifestyle = {row['date']: dict(row) for row in conn.execute(
        'SELECT date, water_ml, steps, mood, journal FROM lifestyle_days '
        'WHERE user_id = ? AND date BETWEEN ? AND ?', (user_id, dates[0], dates[-1]),
    )}
    learning = {row['date']: dict(row) for row in conn.execute(
        'SELECT date, SUM(duration_minutes) AS minutes FROM learning_sessions '
        'WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY date',
        (user_id, dates[0], dates[-1]),
    )}
    days = []
    for day in dates:
        food, workout, night, life, study = (
            nutrition.get(day), training.get(day), sleep.get(day), lifestyle.get(day), learning.get(day),
        )
        days.append({
            'date': day,
            'calories': round(float(food['calories']), 0) if food and food['calories'] is not None else None,
            'protein_g': round(float(food['protein']), 1) if food and food['protein'] is not None else None,
            'sessions': int(workout['sessions']) if workout else 0,
            'sets': int(workout['sets'] or 0) if workout else 0,
            'volume': round(float(workout['volume'] or 0)) if workout else 0,
            'sleep_minutes': int(night['duration_minutes']) if night else None,
            'water_ml': int(life['water_ml']) if life and life['water_ml'] is not None else None,
            'steps': int(life['steps']) if life and life['steps'] is not None else None,
            'mood': int(life['mood']) if life and life['mood'] is not None else None,
            'study_minutes': int(study['minutes']) if study and study['minutes'] is not None else 0,
        })
    return start, end, days


def _mean(days, key):
    values = [day[key] for day in days if day[key] is not None]
    return round(sum(values) / len(values), 1) if values else None


def _insights(days):
    logged_food = sum(day['calories'] is not None for day in days)
    logged_sleep = sum(day['sleep_minutes'] is not None for day in days)
    sessions = sum(day['sessions'] for day in days)
    session_label = 'session' if sessions == 1 else 'sessions'
    insights = [
        {
            'tone': 'info', 'title': 'Coverage first',
            'body': f'Food was logged on {logged_food}/7 days and sleep on {logged_sleep}/7. Gaps stay unknown rather than counting as zero.',
        },
        {
            'tone': 'success' if sessions >= 2 else 'warning',
            'title': 'Training',
            'body': f'{sessions} {session_label} and {sum(day['sets'] for day in days)} working sets recorded this week.',
        },
    ]
    if _mean(days, 'sleep_minutes') is not None:
        average = _mean(days, 'sleep_minutes')
        insights.append({
            'tone': 'info', 'title': 'Recovery',
            'body': f'Average recorded sleep was {int(average // 60)}h {int(average % 60):02d}m.',
        })
    return insights


@feed_bp.route('/api/feed/weekly')
@_auth
def weekly_feed():
    end = _day(request.args.get('end'))
    conn = _get_db()
    try:
        start, end, days = _weekly_data(conn, session.get('user_id'), end)
        totals = {
            'training_sessions': sum(day['sessions'] for day in days),
            'working_sets': sum(day['sets'] for day in days),
            'training_volume': sum(day['volume'] for day in days),
            'study_minutes': sum(day['study_minutes'] for day in days),
            'avg_calories': _mean(days, 'calories'),
            'avg_protein_g': _mean(days, 'protein_g'),
            'avg_sleep_minutes': _mean(days, 'sleep_minutes'),
            'avg_steps': _mean(days, 'steps'),
            'avg_water_ml': _mean(days, 'water_ml'),
        }
        return jsonify({
            'range': {'start': start.isoformat(), 'end': end.isoformat()},
            'days': days, 'totals': totals, 'insights': _insights(days),
        })
    finally:
        conn.close()


@feed_bp.route('/api/journal/summary', methods=['POST'])
@_auth
def journal_summary():
    data = request.json or {}
    day = _day(data.get('date'))
    conn = _get_db()
    try:
        if not config.is_configured():
            return jsonify({'error': 'The assistant is not configured on this instance.'}), 503
        allowed, message = usage.check_budget(conn, session.get('user_id'))
        if not allowed:
            return jsonify({'error': message}), 429
        if usage.rate_limited(conn, session.get('user_id')):
            return jsonify({'error': 'That is a lot of requests at once - give it a few seconds.'}), 429
        _, _, days = _weekly_data(conn, session.get('user_id'), day)
        facts = next(item for item in days if item['date'] == day.isoformat())
        prompt = (
            'Write a private journal entry of at most 110 words from these logged facts. '
            'Do not invent events, feelings, motivations, food names, or health advice. '
            'Use a calm first-person voice and say less when data is sparse. Facts: '
            + json.dumps(facts)
        )
        try:
            response = agent.build_client().responses.create(
                model=config.CHAT_MODEL, input=prompt, max_output_tokens=220,
                reasoning={'effort': 'low'}, store=False,
            )
            usage.record(conn, session.get('user_id'), 'journal', config.CHAT_MODEL,
                         agent._usage_from(response))
            summary = agent._text_of(response)
        except Exception as error:
            usage.record(conn, session.get('user_id'), 'journal', config.CHAT_MODEL, ok=False, error=error)
            return jsonify({'error': 'The assistant could not summarise this day right now.'}), 503
        return jsonify({'date': day.isoformat(), 'summary': summary})
    finally:
        conn.close()


def _post(row):
    return {
        'id': row['id'], 'week_end': row['week_end'], 'generated_at': row['generated_at'],
        'snapshot': json.loads(row['snapshot']), 'report': json.loads(row['report']),
        'source': 'template' if row['model'] == weekly_template.TEMPLATE_MODEL else 'assistant',
    }


def _snapshot(conn, user_id, end):
    start, _, days = _weekly_data(conn, user_id, end)
    _, _, previous = _weekly_data(conn, user_id, start - timedelta(days=1))
    return {'start': start.isoformat(), 'end': end.isoformat(), 'days': days, 'previous_days': previous}


def _has_observations(days):
    return any(
        day['sessions'] or day['study_minutes'] or any(
            day[key] is not None for key in ('calories', 'sleep_minutes', 'water_ml', 'steps', 'mood')
        ) for day in days
    )


@feed_bp.route('/api/feed/posts')
@_auth
def feed_posts():
    conn = _get_db()
    try:
        user_id = session['user_id']
        # The latest week whose letter is due: the one ending today from 8 AM
        # Sunday on the person's own clock, the same rule the scheduler uses.
        end = weekly_reviews.due_week_end(zone=time_zones.user_time_zone(conn, user_id))
        snapshot = _snapshot(conn, user_id, end)
        rows = conn.execute(
            'SELECT * FROM weekly_posts WHERE user_id = ? AND report IS NOT NULL '
            'ORDER BY week_end DESC LIMIT 52', (user_id,),
        ).fetchall()
        return jsonify({
            'posts': [_post(row) for row in rows], 'configured': config.is_configured(),
            'latest_week_end': end.isoformat(), 'has_data': _has_observations(snapshot['days']),
        })
    finally:
        conn.close()


@feed_bp.route('/api/feed/posts', methods=['POST'])
@_auth
def create_feed_post():
    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict) or not isinstance(data.get('end'), str):
            raise ValueError()
        end = _date.fromisoformat(data['end'])
        if end.weekday() != 6 or end.year < 2000:
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify({'error': 'Choose a completed week ending on a Sunday.'}), 400
    conn = _get_db()
    try:
        # A week is ready from 8 AM on its Sunday, on the person's own clock.
        if end > weekly_reviews.due_week_end(zone=time_zones.user_time_zone(conn, session['user_id'])):
            return jsonify({'error': 'Choose a completed week ending on a Sunday.'}), 400
        status, body = write_review(conn, session['user_id'], end, refresh=data.get('refresh') is True)
    finally:
        conn.close()
    return jsonify(body), status


def write_review(conn, user_id, end, refresh=False, scheduled=False):
    """Write (or return) one account's review of the week ending `end`.

    Returns `(http_status, body)`. Shared by the Feed's request and the Sunday
    scheduler (weekly_reviews.py), so a review written at 8 AM on Sunday is the
    same review the Feed would have written when opened - same budget check,
    same evidence, and the same claim on the row, so the two cannot both write
    it at once. `scheduled` skips only the per-person rate limit, which exists
    to stop someone hammering a button nobody pressed here.

    A week with fewer than weekly_template.SPARSE_DAYS recorded days is printed
    from a template instead (no AI call, so no key, budget or rate limit is
    involved). A week with nothing recorded gets a "quiet week" edition, unless
    it ended before the account existed: that week has nothing to report.
    """
    existing = conn.execute(
        'SELECT * FROM weekly_posts WHERE user_id = ? AND week_end = ?',
        (user_id, end.isoformat()),
    ).fetchone()
    if existing and existing['report'] and not refresh:
        return 200, _post(existing)
    snapshot = _snapshot(conn, user_id, end)
    if weekly_template.is_sparse(snapshot['days']):
        if not _has_observations(snapshot['days']) and _before_account(conn, user_id, end):
            return 422, {'error': 'There are no recorded observations for this week yet.'}
        return _print_template(conn, user_id, end, snapshot)
    if not config.is_configured():
        return 503, {'error': 'Weekly AI reviews are not configured on this instance.'}
    allowed, message = usage.check_budget(conn, user_id)
    if not allowed:
        return 429, {'error': message}
    if not scheduled and usage.rate_limited(conn, user_id):
        return 429, {'error': 'Give the assistant a moment before requesting another review.'}
    claimed = conn.execute(
        "INSERT INTO weekly_posts (user_id, week_end) VALUES (?, ?) "
        "ON CONFLICT(user_id, week_end) DO UPDATE SET status = 'pending', requested_at = datetime('now') "
        "WHERE (weekly_posts.report IS NULL OR ? = 1) AND "
        "(weekly_posts.status != 'pending' OR weekly_posts.requested_at < datetime('now', '-180 seconds'))",
        (user_id, end.isoformat(), int(refresh)),
    ).rowcount
    conn.commit()
    if not claimed:
        completed = conn.execute('SELECT * FROM weekly_posts WHERE user_id = ? AND week_end = ?',
                                 (user_id, end.isoformat())).fetchone()
        if completed and completed['report'] and not refresh:
            return 200, _post(completed)
        return 409, {'error': 'A review for this week is already being written. Try again shortly.'}
    try:
        report = weekly.generate(conn, user_id, snapshot)
    except Exception:
        conn.execute("UPDATE weekly_posts SET status = 'failed' WHERE user_id = ? AND week_end = ?",
                     (user_id, end.isoformat()))
        conn.commit()
        return 503, {'error': 'The weekly review could not be written. Please try again.'}
    conn.execute(
        "UPDATE weekly_posts SET status = 'ready', generated_at = datetime('now'), "
        'snapshot = ?, report = ?, model = ? WHERE user_id = ? AND week_end = ?',
        (json.dumps(snapshot), json.dumps(report), config.CHAT_MODEL, user_id, end.isoformat()),
    )
    conn.commit()
    row = conn.execute('SELECT * FROM weekly_posts WHERE user_id = ? AND week_end = ?',
                       (user_id, end.isoformat())).fetchone()
    return 201, _post(row)


def _before_account(conn, user_id, end):
    row = conn.execute('SELECT created_at FROM users WHERE id = ?', (user_id,)).fetchone()
    return bool(row and row['created_at'] and str(row['created_at'])[:10] > end.isoformat())


def _print_template(conn, user_id, end, snapshot):
    """Save the template edition for a sparse week. Same row, same claim rules."""
    report = weekly_template.build(snapshot)
    saved = conn.execute(
        "INSERT INTO weekly_posts (user_id, week_end, status, generated_at, snapshot, report, model) "
        "VALUES (?, ?, 'ready', datetime('now'), ?, ?, ?) "
        "ON CONFLICT(user_id, week_end) DO UPDATE SET status = 'ready', generated_at = excluded.generated_at, "
        'snapshot = excluded.snapshot, report = excluded.report, model = excluded.model '
        "WHERE weekly_posts.status != 'pending' OR weekly_posts.requested_at < datetime('now', '-180 seconds')",
        (user_id, end.isoformat(), json.dumps(snapshot), json.dumps(report), weekly_template.TEMPLATE_MODEL),
    ).rowcount
    conn.commit()
    if not saved:
        return 409, {'error': 'A review for this week is already being written. Try again shortly.'}
    row = conn.execute('SELECT * FROM weekly_posts WHERE user_id = ? AND week_end = ?',
                       (user_id, end.isoformat())).fetchone()
    return 201, _post(row)


@feed_bp.route('/api/journal/entries')
@_auth
def journal_entries():
    conn = _get_db()
    try:
        entries = conn.execute(
            "SELECT date, journal FROM lifestyle_days WHERE user_id = ? AND TRIM(COALESCE(journal, '')) != '' "
            'ORDER BY date DESC', (session['user_id'],),
        ).fetchall()
        return jsonify({'entries': [dict(entry) for entry in entries]})
    finally:
        conn.close()
