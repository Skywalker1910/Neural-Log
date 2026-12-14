"""The 7-day edit window: logs can be corrected for a week, then they are fixed.

Every test here runs with the real window (the edit_lock marker); the rest of
the suite opens it, because it logs on fixed calendar dates. Dates are computed
from the server's own clock so the tests mean the same thing on any day.
"""
from datetime import timedelta

import pytest

import assistant.tools as tools
import locks
from conftest import register

pytestmark = pytest.mark.edit_lock

TODAY = locks.server_today()
RECENT = (TODAY - timedelta(days=3)).isoformat()
# Past the window and the one-day time-zone grace.
OLD = (TODAY - timedelta(days=locks.LOCK_DAYS + locks.TZ_GRACE_DAYS + 1)).isoformat()


@pytest.fixture()
def user(client):
    register(client)
    return client


def _insert(app_module, sql, params):
    conn = app_module.get_db_connection()
    cursor = conn.execute(sql, params)
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def _locked(response):
    body = response.get_json()
    return response.status_code == 423 and body['code'] == 'locked'


# --- the rule ---------------------------------------------------------------

def test_the_window_is_seven_days_plus_a_time_zone_day():
    today = '2026-12-14'
    assert locks.editable_from(today) == '2026-12-06'
    assert not locks.is_locked('2026-12-06', today)
    assert locks.is_locked('2026-12-05', today)
    # Malformed input is the caller's error to report, not "locked".
    assert not locks.is_locked('not-a-date', today)


# --- every write path refuses an old date -----------------------------------

def test_a_check_in_older_than_a_week_cannot_be_saved(user):
    assert user.put(f'/api/days/{RECENT}', json={'responses': {}}).status_code == 200
    assert _locked(user.put(f'/api/days/{OLD}', json={'responses': {}}))


def test_the_legacy_activity_endpoints_respect_the_lock(user, app_module):
    payload = {'date': OLD, 'activity_name': 'Reading', 'description': ''}
    assert _locked(user.post('/api/activities', json=payload))
    old_id = _insert(app_module, 'INSERT INTO activities (user_id, date, activity_name) VALUES (1, ?, ?)',
                     (OLD, 'Reading'))
    assert _locked(user.delete(f'/api/activities/{old_id}'))


def test_workouts_lock_on_create_edit_and_delete(user, app_module):
    assert _locked(user.post('/api/workouts', json={'date': OLD, 'name': 'Push'}))
    assert user.post('/api/workouts', json={'date': RECENT, 'name': 'Push'}).status_code == 201

    old_id = _insert(app_module, 'INSERT INTO workout_sessions (user_id, date, name) VALUES (1, ?, ?)',
                     (OLD, 'Pull'))
    assert user.get(f'/api/workouts/{old_id}').status_code == 200, 'reading stays allowed'
    assert _locked(user.put(f'/api/workouts/{old_id}', json={'name': 'Renamed'}))
    assert _locked(user.delete(f'/api/workouts/{old_id}'))


def test_measurements_sleep_and_lifestyle_refuse_old_dates(user):
    assert _locked(user.post('/api/measurements', json={'metric': 'weight', 'date': OLD, 'value': 80}))
    assert _locked(user.post('/api/sleep', json={'date': OLD, 'duration_minutes': 420}))
    assert _locked(user.put(f'/api/lifestyle/{OLD}', json={'water_ml': 2000}))
    assert user.put(f'/api/lifestyle/{RECENT}', json={'water_ml': 2000}).status_code == 200
    assert user.get(f'/api/lifestyle/{OLD}').status_code == 200, 'reading stays allowed'


def test_meal_entries_lock_on_add_edit_and_delete(user, app_module):
    food = user.get('/api/foods').get_json()['foods'][0]
    assert _locked(user.post(f'/api/nutrition/{OLD}/entries', json={'food_id': food['id'], 'grams': 100}))

    entry = _insert(app_module, 'INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) '
                    'VALUES (1, ?, ?, ?, ?, 0)', (OLD, 'lunch', food['id'], 100))
    assert _locked(user.put(f'/api/nutrition/entries/{entry}', json={'grams': 200}))
    assert _locked(user.delete(f'/api/nutrition/entries/{entry}'))


def test_study_sessions_lock_on_create_edit_and_delete(user, app_module):
    topic = user.post('/api/learning/topics', json={'name': 'Compilers'}).get_json()
    body = {'date': OLD, 'topic_id': topic['id'], 'duration_minutes': 30}
    assert _locked(user.post('/api/learning/sessions', json=body))

    old_id = _insert(app_module, 'INSERT INTO learning_sessions (user_id, date, topic_id, duration_minutes) '
                     'VALUES (1, ?, ?, 30)', (OLD, topic['id']))
    assert _locked(user.put(f'/api/learning/sessions/{old_id}', json={'duration_minutes': 45}))
    assert _locked(user.delete(f'/api/learning/sessions/{old_id}'))


def test_plans_are_not_logs_and_stay_editable(user):
    """Goals and tasks describe what you mean to do, so the lock leaves them alone."""
    task = user.post('/api/tasks', json={'title': 'File taxes', 'due_date': OLD}).get_json()
    task_id = task.get('id') or task.get('task', {}).get('id')
    assert user.put(f'/api/tasks/{task_id}', json={'title': 'File taxes today'}).status_code == 200


# --- the assistant cannot route around it -----------------------------------

def test_the_assistant_refuses_to_queue_an_old_day(user, app_module):
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY.isoformat())
    with pytest.raises(tools.ToolError, match='locked'):
        tools.TOOLS['propose_lifestyle']['handler'](ctx, date=OLD, water_ml=1500)
    ctx.conn.close()


def test_an_edited_card_cannot_apply_to_an_old_day(user, app_module):
    """The confirm card is editable, and a day can lock between proposal and confirm."""
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY.isoformat())
    with pytest.raises(locks.EntryLocked):
        tools.apply_action(ctx, {'type': 'sleep', 'date': OLD, 'bedtime': '23:00',
                                 'wake_time': '07:00', 'duration_minutes': None, 'quality': 3})
    assert ctx.conn.execute('SELECT COUNT(*) FROM sleep_entries').fetchone()[0] == 0
    ctx.conn.close()


# --- the history behind "see all" -------------------------------------------

def test_history_pages_sorts_filters_and_marks_locked_rows(user, app_module):
    for day in (OLD, RECENT, TODAY.isoformat()):
        _insert(app_module, 'INSERT INTO workout_sessions (user_id, date, name, total_sets) '
                'VALUES (1, ?, ?, 12)', (day, f'Session {day}'))

    newest_first = user.get('/api/history/workouts?per_page=2').get_json()
    assert newest_first['total'] == 3
    assert [i['date'] for i in newest_first['items']] == [TODAY.isoformat(), RECENT]
    assert newest_first['items'][0]['href'].startswith('/training/')

    page_two = user.get('/api/history/workouts?per_page=2&page=2').get_json()
    assert [(i['date'], i['locked']) for i in page_two['items']] == [(OLD, True)]

    oldest_first = user.get('/api/history/workouts?sort=asc').get_json()
    assert oldest_first['items'][0]['date'] == OLD

    one_day = user.get(f'/api/history/workouts?from={RECENT}&to={RECENT}').get_json()
    assert [i['title'] for i in one_day['items']] == [f'Session {RECENT}']
    assert one_day['items'][0]['detail'] == '12 sets'


def test_history_covers_every_logged_kind_and_only_your_own(user, client):
    for kind in ('workouts', 'meals', 'sleep', 'lifestyle', 'study', 'measurements', 'checkins'):
        body = user.get(f'/api/history/{kind}').get_json()
        assert body['items'] == [] and body['total'] == 0, kind
    assert user.get('/api/history/passwords').status_code == 404
    assert user.get('/api/history/workouts?from=yesterday').status_code == 400


def test_a_check_in_appears_in_history_with_its_score(user):
    user.put(f'/api/days/{RECENT}', json={'responses': {}})
    items = user.get('/api/history/checkins').get_json()['items']
    assert [i['date'] for i in items] == [RECENT]
    assert items[0]['href'] == f'/today?date={RECENT}' and items[0]['locked'] is False
