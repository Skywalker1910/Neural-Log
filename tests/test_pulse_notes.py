"""Proactive Pulse: notes written by the scheduler, never by a request.

A fake clock (the `now` argument), a fake model client and a fake push sender
throughout: nothing here talks to the real API or a real push service.
"""
import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from assistant import config, proactive, push
from conftest import login, register

# Thursday 2026-12-17 in New York is EST, UTC-5.
TODAY, YESTERDAY, TWO_DAYS_AGO = '2026-12-17', '2026-12-16', '2026-12-15'


def ny(hour, minute=0, day=17):
    """A UTC instant that is hour:minute on 2026-12-`day` in New York."""
    total = hour + 5
    return datetime(2026, 12, day + total // 24, total % 24, minute, tzinfo=timezone.utc)


class FakeClient:
    def __init__(self, text='Two tasks are due today. Start with the report, then take a walk.', error=None):
        self.text, self.error, self.requests = text, error, []
        self.responses = self

    def with_options(self, **options):
        assert options['max_retries'] == 0 and options['timeout'] <= 20
        return self

    def create(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        return SimpleNamespace(output_text=self.text, status='completed',
                               usage=SimpleNamespace(input_tokens=420, output_tokens=60,
                                                     input_tokens_details=SimpleNamespace(cached_tokens=0)))


class FakeSender:
    def __init__(self, status=201):
        self.status, self.sent = status, []

    def send(self, subscription, payload):
        self.sent.append((subscription['endpoint'], json.loads(payload)))
        return self.status


@pytest.fixture
def pulse(client, app_module, monkeypatch):
    """alice, signed in, with the assistant configured and the fakes installed.

    The inbox's clock is noon on TODAY, so notes written for TODAY are live.
    """
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    monkeypatch.setattr(proactive, 'utcnow', lambda: ny(12))
    monkeypatch.setattr(proactive, '_last_prune', None)
    register(client, username='alice')
    fake = FakeClient()

    class World:
        app = app_module
        model = fake
        http = client

        def db(self):
            return app_module.get_db_connection()

        def uid(self, name='alice'):
            conn = self.db()
            try:
                return conn.execute('SELECT id FROM users WHERE username = ?', (name,)).fetchone()['id']
            finally:
                conn.close()

        def sql(self, statement, params=()):
            conn = self.db()
            try:
                cursor = conn.execute(statement, params)
                conn.commit()
                return cursor.lastrowid
            finally:
                conn.close()

        def run(self, now, holder='worker-1', sender=None):
            return proactive.run_due(app_module.get_db_connection, now=now, holder=holder,
                                     push_sender=sender, client_factory=lambda: fake)

        def notes(self, name='alice'):
            conn = self.db()
            try:
                return [dict(row) for row in conn.execute(
                    'SELECT * FROM pulse_notes WHERE user_id = ? ORDER BY id', (self.uid(name),))]
            finally:
                conn.close()

        def kinds(self, name='alice'):
            return [note['kind'] for note in self.notes(name)]

        def prefs(self, name='alice', **changes):
            conn = self.db()
            try:
                proactive.save_preferences(conn, self.uid(name), changes)
            finally:
                conn.close()

    world = World()
    # Only the kind under test, unless a test says otherwise.
    world.prefs(brief_enabled=False)
    return world


def only(world, kind, name='alice'):
    world.prefs(name, **{f'{k}_enabled': k == kind for k in proactive.KINDS})


def activity(world, day, name='alice'):
    world.sql('INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, ?)',
              (world.uid(name), day, 'Check-in'))


def food(world, day, meal, name='alice'):
    conn = world.db()
    try:
        food_id = conn.execute('SELECT id FROM foods LIMIT 1').fetchone()['id']
    finally:
        conn.close()
    world.sql('INSERT INTO food_entries (user_id, date, meal, food_id, grams) VALUES (?, ?, ?, ?, 100)',
              (world.uid(name), day, meal, food_id))


# --- the rules ------------------------------------------------------------------

def test_streak_at_risk_at_eight_pm_when_today_is_not_logged(pulse):
    only(pulse, 'streak')
    activity(pulse, TWO_DAYS_AGO)
    activity(pulse, YESTERDAY)

    pulse.run(ny(19, 59))
    assert pulse.notes() == []

    pulse.run(ny(20, 0))
    [note] = pulse.notes()
    assert note['kind'] == 'streak' and note['local_date'] == TODAY
    assert note['title'] == 'Your 2-day streak ends at midnight'
    assert json.loads(note['action']) == {'label': 'Check in now', 'mode': 'today'}


def test_no_streak_note_once_today_is_logged_or_with_no_streak(pulse):
    only(pulse, 'streak')
    pulse.run(ny(20, 5))                       # no streak at all
    activity(pulse, YESTERDAY)
    activity(pulse, TODAY)
    pulse.run(ny(20, 10))                      # streak, but today is logged
    assert pulse.notes() == []


def test_no_lunch_by_three_pm_for_someone_who_logs_food(pulse):
    only(pulse, 'lunch')
    pulse.run(ny(15, 5))
    assert pulse.notes() == []                 # never logs food: no nagging

    food(pulse, YESTERDAY, 'lunch')
    food(pulse, TODAY, 'breakfast')
    pulse.run(ny(14, 59))
    assert pulse.notes() == []
    pulse.run(ny(15, 0))
    assert pulse.kinds() == ['lunch']
    assert json.loads(pulse.notes()[0]['action'])['message'] == 'Help me log lunch.'


def test_lunch_already_logged_means_no_note(pulse):
    only(pulse, 'lunch')
    food(pulse, YESTERDAY, 'dinner')
    food(pulse, TODAY, 'lunch')
    pulse.run(ny(15, 30))
    assert pulse.notes() == []


def _plan(world, name='alice', done=False):
    uid = world.uid(name)
    plan = world.sql("INSERT INTO study_plans (user_id, title, subject, start_date, end_date, hours_per_week) "
                     "VALUES (?, 'DSA in 4 weeks', 'Algorithms', '2026-12-14', '2027-01-10', 5)", (uid,))
    world.sql("INSERT INTO study_plan_items (plan_id, user_id, week, title, done_at) VALUES (?, ?, 1, 'Arrays', ?)",
              (plan, uid, '2026-12-15' if done else None))


def test_study_plan_session_due_today(pulse):
    only(pulse, 'study')
    _plan(pulse)
    pulse.run(ny(16, 59))
    assert pulse.notes() == []
    pulse.run(ny(17, 0))
    [note] = pulse.notes()
    assert note['kind'] == 'study' and 'DSA in 4 weeks' in note['body'] and 'Arrays' in note['body']


def test_no_study_note_after_studying_today_or_with_the_week_done(pulse):
    only(pulse, 'study')
    _plan(pulse, done=True)
    pulse.run(ny(17, 5))
    assert pulse.notes() == []
    _plan(pulse)
    pulse.sql("INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, 30)",
              (pulse.uid(), TODAY))
    pulse.run(ny(17, 10))
    assert pulse.notes() == []


def test_goal_deadline_within_seven_days_and_not_every_day(pulse):
    only(pulse, 'goal')
    uid = pulse.uid()
    pulse.sql("INSERT INTO goals (user_id, title, target_date, metric_name, target_value, current_value) "
              "VALUES (?, 'Run 50 km', '2026-12-22', 'km', 50, 32)", (uid,))
    pulse.sql("INSERT INTO goals (user_id, title, target_date) VALUES (?, 'Far away', '2027-03-01')", (uid,))

    pulse.run(ny(9, 0))
    [note] = pulse.notes()
    assert note['title'] == 'Goal deadline in 5 days'
    assert note['body'] == 'Run 50 km is due in 5 days. 32 of 50 km so far.'
    assert note['ref'].startswith('goal:')

    pulse.run(ny(9, 0, day=18))                # the next day: already announced
    pulse.run(ny(9, 0, day=19))
    assert len(pulse.notes()) == 1
    pulse.run(ny(9, 0, day=20))                # three days on, once more
    assert pulse.notes()[-1]['title'] == 'Goal deadline in 2 days'


def test_open_tasks_due_today(pulse):
    only(pulse, 'task')
    uid = pulse.uid()
    for title, due, done in (('File taxes', TODAY, None), ('Call mum', TODAY, None),
                             ('Done already', TODAY, TODAY), ('Tomorrow', '2026-12-18', None)):
        pulse.sql('INSERT INTO tasks (user_id, title, due_date, completed_on) VALUES (?, ?, ?, ?)',
                  (uid, title, due, done))
    pulse.run(ny(9, 30))
    [note] = pulse.notes()
    assert note['title'] == '2 tasks due today'
    assert note['body'] == 'File taxes, Call mum.'


# --- quiet hours, time zones, limits ----------------------------------------------

def test_quiet_hours_wrap_midnight():
    assert proactive.in_quiet_hours('23:30', '22:00', '07:00')
    assert proactive.in_quiet_hours('06:59', '22:00', '07:00')
    assert not proactive.in_quiet_hours('07:00', '22:00', '07:00')
    assert proactive.in_quiet_hours('13:00', '12:00', '14:00')
    assert not proactive.in_quiet_hours('13:00', '12:00', '12:00')


def test_nothing_is_written_in_quiet_hours(pulse):
    only(pulse, 'streak')
    pulse.prefs(quiet_start='19:00', quiet_end='21:00')
    activity(pulse, YESTERDAY)
    pulse.run(ny(20, 30))
    assert pulse.notes() == []
    pulse.run(ny(21, 0))                       # quiet hours over, still in the window
    assert pulse.kinds() == ['streak']


def test_each_person_is_judged_in_their_own_time_zone(pulse, client):
    client.post('/logout')
    register(client, username='priya')
    only(pulse, 'streak')
    only(pulse, 'streak', 'priya')
    pulse.prefs('priya', time_zone='Asia/Kolkata', quiet_start='23:30', quiet_end='06:00')
    activity(pulse, YESTERDAY)
    activity(pulse, '2026-12-17', 'priya')     # priya's "yesterday"

    # 14:35 UTC on the 18th: 20:05 in Kolkata, 09:35 in New York.
    pulse.run(datetime(2026, 12, 18, 14, 35, tzinfo=timezone.utc))
    assert pulse.notes() == []
    [note] = pulse.notes('priya')
    assert note['kind'] == 'streak' and note['local_date'] == '2026-12-18'


def test_an_unknown_time_zone_is_refused(pulse):
    response = pulse.http.put('/api/pulse/preferences', json={'time_zone': 'Mars/Olympus'})
    assert response.status_code == 400
    assert pulse.http.put('/api/pulse/preferences', json={'brief_time': '7am'}).status_code == 400
    assert pulse.http.put('/api/pulse/preferences', json={'lunch_enabled': 'yes'}).status_code == 400
    assert pulse.http.put('/api/pulse/preferences', json={'bogus': True}).status_code == 400


def _everything_due(world):
    """Every rule's condition true for today."""
    uid = world.uid()
    activity(world, YESTERDAY)
    food(world, YESTERDAY, 'lunch')
    _plan(world)
    world.sql("INSERT INTO goals (user_id, title, target_date) VALUES (?, 'Ship it', '2026-12-19')", (uid,))
    world.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (uid, 'Report', TODAY))


def test_at_most_three_notes_a_day_and_one_per_kind(pulse):
    pulse.prefs(**{f'{k}_enabled': True for k in proactive.KINDS}, quiet_start='23:59', quiet_end='23:59')
    _everything_due(pulse)
    for hour in range(6, 24):
        for minute in (0, 30):
            pulse.run(ny(hour, minute))
    kinds = pulse.kinds()
    assert len(kinds) == 3
    assert len(set(kinds)) == 3
    assert kinds[0] == 'brief'
    # Folded into the brief, so not announced separately.
    assert 'task' not in kinds and 'goal' not in kinds

    pulse.run(ny(8, 0, day=18))                # a new day starts a new count
    assert len(pulse.notes()) == 4


def test_running_the_same_minute_twice_writes_once(pulse):
    only(pulse, 'task')
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    pulse.run(ny(10, 0))
    pulse.run(ny(10, 0))
    pulse.run(ny(11, 0))
    assert pulse.kinds() == ['task']


def test_catch_up_is_for_today_only_never_a_backlog(pulse):
    only(pulse, 'lunch')
    food(pulse, '2026-12-15', 'lunch')
    # Down all of the 16th; back on the 17th after lunch's window closed.
    pulse.run(ny(19, 0))
    assert pulse.notes() == []
    # Back inside the window: written late, but once.
    pulse.run(ny(15, 40, day=18))
    assert [(n['kind'], n['local_date']) for n in pulse.notes()] == [('lunch', '2026-12-18')]


def test_switched_off_means_nothing(pulse):
    _everything_due(pulse)
    pulse.prefs(enabled=False, brief_enabled=True)
    for hour in (8, 9, 15, 17, 20):
        pulse.run(ny(hour))
    assert pulse.notes() == []


def test_nothing_runs_without_an_api_key(pulse, monkeypatch):
    monkeypatch.setattr(config, 'is_configured', lambda: False)
    only(pulse, 'task')
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    assert pulse.run(ny(10)) is None
    assert pulse.notes() == []


# --- one writer -------------------------------------------------------------------

def test_only_the_lease_holder_writes(pulse):
    only(pulse, 'task')
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    assert pulse.run(ny(8, 59), holder='worker-1') == {'users': 1, 'notes': 0}
    # worker-1 keeps the lease between minutes; worker-2 does nothing.
    assert pulse.run(ny(10, 0), holder='worker-2') is None
    assert pulse.notes() == []
    assert pulse.run(ny(10, 0), holder='worker-1')['notes'] == 1


def test_an_expired_lease_is_taken_over(pulse):
    pulse.sql("INSERT INTO job_leases (name, holder, expires_at) VALUES ('pulse_notes', 'dead', "
              "datetime('now', '-1 minute'))")
    assert pulse.run(ny(10), holder='worker-2') is not None


def test_the_pulse_lease_is_separate_from_the_weekly_reviews(pulse):
    pulse.sql("INSERT INTO job_leases (name, holder, expires_at) VALUES ('weekly_reviews', 'other', "
              "datetime('now', '+5 minutes'))")
    assert pulse.run(ny(10), holder='worker-1') is not None


# --- the morning brief ------------------------------------------------------------

def _usage(world, feature):
    conn = world.db()
    try:
        return [dict(row) for row in conn.execute(
            'SELECT feature, model, ok FROM ai_usage WHERE feature = ? ORDER BY id', (feature,))]
    finally:
        conn.close()


def test_the_brief_is_one_luna_call_at_the_chosen_time(pulse):
    only(pulse, 'brief')
    pulse.prefs(brief_time='07:45')
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    pulse.http.put(f'/api/lifestyle/{YESTERDAY}', json={'journal': 'PRIVATE', 'steps': 1200})

    pulse.run(ny(7, 44))
    assert pulse.notes() == []
    pulse.run(ny(7, 45))
    pulse.run(ny(7, 46))
    [note] = pulse.notes()
    assert note['source'] == 'model' and note['title'] == 'Your Thursday'
    assert note['body'].startswith('Two tasks are due today.')
    [request] = pulse.model.requests
    assert request['model'] == config.EXTRACTION_MODEL and request['store'] is False
    sent = json.loads(request['input'])
    assert sent['tasks_due_today'] == ['Report'] and sent['today'] == TODAY
    assert 'PRIVATE' not in request['input']
    assert _usage(pulse, 'pulse_brief') == [{'feature': 'pulse_brief', 'model': config.EXTRACTION_MODEL, 'ok': 1}]


def test_a_spent_budget_gets_the_template_without_a_call(pulse):
    only(pulse, 'brief')
    pulse.sql("INSERT INTO ai_usage (user_id, feature, model, estimated_cost_usd) VALUES (?, 'chat', 'x', 99)",
              (pulse.uid(),))
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    pulse.run(ny(8))
    [note] = pulse.notes()
    assert note['source'] == 'template'
    assert 'Due today: Report.' in note['body']
    assert pulse.model.requests == []
    assert _usage(pulse, 'pulse_brief') == []


def test_a_provider_failure_falls_back_to_the_template_and_is_recorded(pulse):
    only(pulse, 'brief')
    pulse.model.error = RuntimeError('provider down')
    pulse.run(ny(8))
    [note] = pulse.notes()
    assert note['source'] == 'template' and note['body']
    assert _usage(pulse, 'pulse_brief') == [{'feature': 'pulse_brief', 'model': config.EXTRACTION_MODEL, 'ok': 0}]


def test_an_overlong_reply_is_not_trusted(pulse):
    only(pulse, 'brief')
    pulse.model.text = 'x' * 2000
    pulse.run(ny(8))
    assert pulse.notes()[0]['source'] == 'template'


def test_the_evening_wrap_up_is_off_by_default_and_works_when_on(pulse):
    pulse.run(ny(21, 5))
    assert pulse.notes() == []
    only(pulse, 'wrapup')
    food(pulse, TODAY, 'breakfast')
    pulse.model.error = RuntimeError('down')
    pulse.run(ny(21, 5))
    [note] = pulse.notes()
    assert note['kind'] == 'wrapup' and note['body'] == 'Today you logged 1 meal.'


def test_synthetic_accounts_never_spend(pulse):
    only(pulse, 'brief')
    pulse.sql('UPDATE users SET is_synthetic = 1 WHERE id = ?', (pulse.uid(),))
    pulse.run(ny(8))
    assert pulse.notes()[0]['source'] == 'template'
    assert pulse.model.requests == []


# --- read-only --------------------------------------------------------------------

ALLOWED_WRITES = {'pulse_notes', 'ai_usage', 'job_leases', 'push_subscriptions', 'sqlite_sequence'}


def _fingerprint(world):
    conn = world.db()
    try:
        tables = [row['name'] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        out = {}
        for table in tables:
            if table in ALLOWED_WRITES:
                continue
            # Sorted here, not ORDER BY rowid: the journal search index's shadow
            # tables (journal_fts_*) are WITHOUT ROWID.
            rows = sorted(repr(tuple(r)) for r in conn.execute(f'SELECT * FROM "{table}"'))
            out[table] = hashlib.sha256(repr(rows).encode()).hexdigest()
        return out
    finally:
        conn.close()


def test_background_runs_write_no_user_data(pulse):
    pulse.prefs(**{f'{k}_enabled': True for k in proactive.KINDS}, quiet_start='23:59', quiet_end='23:59',
                push_enabled=True)
    _everything_due(pulse)
    pulse.sql("INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) VALUES (?, ?, 'k', 'a')",
              (pulse.uid(), 'https://fcm.googleapis.com/fcm/send/x'))
    before = _fingerprint(pulse)
    for day in (17, 18):
        for hour in range(0, 24):
            pulse.run(ny(hour, 0, day=day), sender=FakeSender())
    assert pulse.notes()
    assert _fingerprint(pulse) == before


# --- the API: isolation, inbox, preferences ---------------------------------------

def _mallory_with_a_note(world, client):
    only(world, 'task')
    world.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (world.uid(), 'Alice task', TODAY))
    world.run(ny(10))
    alice_note = world.notes()[0]['id']
    client.post('/logout')
    register(client, username='mallory')
    return alice_note


def test_alice_cannot_see_or_touch_mallorys_notes(pulse, client):
    alice_note = _mallory_with_a_note(pulse, client)
    assert client.get('/api/pulse/notes').get_json() == {'notes': [], 'waiting': 0, 'unread': 0}
    assert client.post(f'/api/pulse/notes/{alice_note}/read').status_code == 404
    assert client.post(f'/api/pulse/notes/{alice_note}/dismiss').status_code == 404
    client.post('/api/pulse/notes/read-all')
    [note] = pulse.notes('alice')
    assert note['read_at'] is None and note['dismissed_at'] is None


def test_the_inbox_reads_marks_and_dismisses(pulse, client):
    only(pulse, 'task')
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    pulse.sql("INSERT INTO pulse_notes (user_id, kind, local_date, title, body) VALUES (?, 'lunch', ?, 't', 'b')",
              (pulse.uid(), TODAY))
    pulse.run(ny(10))
    body = client.get('/api/pulse/notes').get_json()
    assert body['unread'] == 2 and [n['kind'] for n in body['notes']] == ['task', 'lunch']
    assert body['notes'][0]['action'] == {'label': 'See tasks', 'message': 'Show my tasks for today.'}
    assert client.get('/api/assistant/state').get_json()['pulse_unread'] == 2

    first = body['notes'][0]['id']
    assert client.post(f'/api/pulse/notes/{first}/read').get_json()['unread'] == 1
    assert client.post(f'/api/pulse/notes/{first}/dismiss').status_code == 200
    assert [n['kind'] for n in client.get('/api/pulse/notes').get_json()['notes']] == ['lunch']
    assert client.post('/api/pulse/notes/read-all').get_json()['unread'] == 0


def test_preferences_round_trip(pulse, client):
    body = client.get('/api/pulse/preferences').get_json()
    assert body['preferences']['time_zone'] == 'America/New_York'
    assert body['preferences']['wrapup_enabled'] is False
    assert body['push']['available'] is False and body['push']['public_key'] is None
    saved = client.put('/api/pulse/preferences', json={'brief_time': '06:15', 'time_zone': 'Europe/London',
                                                       'lunch_enabled': False}).get_json()['preferences']
    assert (saved['brief_time'], saved['time_zone'], saved['lunch_enabled']) == ('06:15', 'Europe/London', False)
    assert client.get('/api/pulse/preferences').get_json()['preferences']['brief_time'] == '06:15'


def test_preferences_are_per_person(pulse, client):
    client.put('/api/pulse/preferences', json={'brief_time': '05:00'})
    client.post('/logout')
    register(client, username='mallory')
    assert client.get('/api/pulse/preferences').get_json()['preferences']['brief_time'] == '07:30'


# --- push ---------------------------------------------------------------------------

SUBSCRIPTION = {'endpoint': 'https://fcm.googleapis.com/fcm/send/abc123',
                'keys': {'p256dh': 'B' + 'A' * 86, 'auth': 'A' * 22}}


@pytest.fixture
def push_on(monkeypatch):
    monkeypatch.setenv('PULSE_VAPID_PUBLIC_KEY', 'BPUBLIC')
    monkeypatch.setenv('PULSE_VAPID_PRIVATE_KEY', 'never-shown')
    monkeypatch.setenv('PULSE_VAPID_SUBJECT', 'mailto:owner@example.com')


def test_push_is_unavailable_without_keys(pulse, client):
    assert client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION).status_code == 409


def test_subscribing_then_a_note_is_pushed(pulse, client, push_on):
    response = client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION)
    assert response.status_code == 201
    state = client.get('/api/pulse/preferences').get_json()
    assert state['push'] == {'available': True, 'public_key': 'BPUBLIC', 'devices': 1}
    assert state['preferences']['push_enabled'] is True
    assert 'never-shown' not in json.dumps(state)

    only(pulse, 'task')
    pulse.prefs(push_enabled=True)
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    sender = FakeSender()
    pulse.run(ny(10), sender=sender)
    [(endpoint, message)] = sender.sent
    assert endpoint == SUBSCRIPTION['endpoint']
    note = pulse.notes()[0]
    assert message == {'title': '1 task due today', 'body': 'Report.', 'url': f'/?pulse_note={note["id"]}',
                       'tag': 'pulse-task'}
    assert note['pushed_at'] is not None


def test_an_expired_subscription_is_deleted(pulse, client, push_on):
    client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION)
    only(pulse, 'task')
    pulse.prefs(push_enabled=True)
    pulse.sql('INSERT INTO tasks (user_id, title, due_date) VALUES (?, ?, ?)', (pulse.uid(), 'Report', TODAY))
    pulse.run(ny(10), sender=FakeSender(status=410))
    assert client.get('/api/pulse/preferences').get_json()['push']['devices'] == 0
    assert pulse.notes()[0]['pushed_at'] is None


def test_only_real_push_services_are_accepted(pulse, client, push_on):
    for endpoint in ('http://fcm.googleapis.com/x', 'https://169.254.169.254/latest', 'https://evil.example/x',
                     'https://fcm.googleapis.com.evil.example/x'):
        assert client.post('/api/pulse/push/subscribe',
                           json={**SUBSCRIPTION, 'endpoint': endpoint}).status_code == 400
    assert client.post('/api/pulse/push/subscribe', json={**SUBSCRIPTION, 'keys': {'p256dh': 'x', 'auth': 'y'}}
                       ).status_code == 400
    assert client.post('/api/pulse/push/subscribe', json={
        **SUBSCRIPTION, 'endpoint': 'https://web.push.apple.com/QAbc'}).status_code == 201


def test_unsubscribe_and_sign_out_stop_pushes(pulse, client, push_on):
    client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION)
    assert client.post('/api/pulse/push/unsubscribe', json={'endpoint': SUBSCRIPTION['endpoint']}
                       ).get_json()['push']['devices'] == 0
    assert client.get('/api/pulse/preferences').get_json()['preferences']['push_enabled'] is False

    client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION)
    client.post('/logout')
    login(client, 'alice')
    assert client.get('/api/pulse/preferences').get_json()['push']['devices'] == 0


def test_mallory_cannot_unsubscribe_alices_device(pulse, client, push_on):
    # Alice's phone, subscribed elsewhere (signing out here would forget it).
    pulse.sql('INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) VALUES (?, ?, ?, ?)',
              (pulse.uid(), SUBSCRIPTION['endpoint'], SUBSCRIPTION['keys']['p256dh'], SUBSCRIPTION['keys']['auth']))
    client.post('/logout')
    register(client, username='mallory')
    client.post('/api/pulse/push/unsubscribe', json={'endpoint': SUBSCRIPTION['endpoint']})
    client.post('/api/pulse/push/unsubscribe', json={})
    conn = pulse.db()
    try:
        assert conn.execute('SELECT user_id FROM push_subscriptions').fetchone()['user_id'] == pulse.uid()
    finally:
        conn.close()


def test_the_real_sender_encrypts_and_posts_without_the_network(monkeypatch):
    pytest.importorskip('pywebpush')
    import requests
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from scripts.generate_vapid_keys import _b64url, generate

    public, private = generate()
    monkeypatch.setenv('PULSE_VAPID_PUBLIC_KEY', public)
    monkeypatch.setenv('PULSE_VAPID_PRIVATE_KEY', private)
    monkeypatch.setenv('PULSE_VAPID_SUBJECT', 'mailto:owner@example.com')
    device = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    posted = []

    def fake_post(url, data=None, headers=None, timeout=None, **_):
        posted.append((url, data, headers))
        return SimpleNamespace(status_code=201, text='', headers={})

    monkeypatch.setattr(requests, 'post', fake_post)
    status = push.WebPushSender().send({'endpoint': 'https://fcm.googleapis.com/fcm/send/abc',
                                        'p256dh': _b64url(device), 'auth': _b64url(b'0123456789abcdef')},
                                       json.dumps({'title': 'hello'}))
    assert status == 201
    [(url, data, headers)] = posted
    assert url.startswith('https://fcm.googleapis.com/')
    assert b'hello' not in data                          # encrypted
    assert headers['content-encoding'] == 'aes128gcm'
    assert 'vapid' in headers['authorization'].lower() or 'webpush' in headers['authorization'].lower()


# --- account deletion and the installable shell ------------------------------------

def test_deleting_an_account_removes_its_notes_preferences_and_devices(pulse, client, push_on, admin_client):
    client.post('/logout')
    register(client, username='bob')
    client.put('/api/pulse/preferences', json={'brief_time': '06:00'})
    client.post('/api/pulse/push/subscribe', json=SUBSCRIPTION)
    bob = pulse.uid('bob')
    pulse.sql("INSERT INTO pulse_notes (user_id, kind, local_date, title, body) VALUES (?, 'task', ?, 't', 'b')",
              (bob, TODAY))
    assert admin_client.delete(f'/api/admin/users/{bob}').get_json()['success'] is True
    conn = pulse.db()
    try:
        for table in ('pulse_notes', 'pulse_preferences', 'push_subscriptions'):
            assert conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id = ?', (bob,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_the_manifest_and_service_worker_are_served_when_built(client, app_module, tmp_path, monkeypatch):
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'manifest.webmanifest').write_text('{"name": "Neural Log"}', encoding='utf-8')
    (dist / 'sw.js').write_text('self.addEventListener("push", () => {})', encoding='utf-8')
    monkeypatch.setattr(app_module, 'FRONTEND_DIST', dist)

    manifest = client.get('/manifest.webmanifest')
    assert manifest.status_code == 200 and manifest.mimetype == 'application/manifest+json'
    worker = client.get('/sw.js')
    assert worker.status_code == 200 and worker.mimetype == 'text/javascript'
    assert 'no-cache' in worker.headers['Cache-Control']


# --- expiry, priority, and pruning -------------------------------------------------

def _note_on(world, kind, day, user='alice', read=False):
    return world.sql(
        'INSERT INTO pulse_notes (user_id, kind, local_date, title, body, read_at) VALUES (?, ?, ?, ?, ?, ?)',
        (world.uid(user), kind, day, f'{kind} {day}', 'b', '2026-12-17 12:00:00' if read else None))


def _inbox(client):
    return client.get('/api/pulse/notes').get_json()


def test_a_days_notes_expire_when_that_day_ends(pulse, client, monkeypatch):
    for kind in ('brief', 'streak', 'lunch', 'study', 'task'):
        _note_on(pulse, kind, YESTERDAY)
    _note_on(pulse, 'brief', TODAY)

    body = _inbox(client)
    assert [n['title'] for n in body['notes']] == [f'brief {TODAY}']
    assert body['unread'] == 1
    assert client.get('/api/assistant/state').get_json()['pulse_unread'] == 1

    # 11:59 PM is still today; a minute past midnight it has gone too.
    monkeypatch.setattr(proactive, 'utcnow', lambda: ny(23, 59))
    assert len(_inbox(client)['notes']) == 1
    monkeypatch.setattr(proactive, 'utcnow', lambda: ny(0, 1, day=18))
    assert _inbox(client) == {'notes': [], 'waiting': 0, 'unread': 0}


def test_expiry_follows_the_persons_own_time_zone(pulse, client, monkeypatch):
    _note_on(pulse, 'brief', TODAY)
    # 1 AM on the 18th in New York is still the 17th in Los Angeles.
    monkeypatch.setattr(proactive, 'utcnow', lambda: ny(1, day=18))
    assert _inbox(client)['notes'] == []
    pulse.sql("UPDATE users SET time_zone = 'America/Los_Angeles' WHERE id = ?", (pulse.uid(),))
    assert len(_inbox(client)['notes']) == 1


def test_the_wrapup_lasts_a_day_more_and_a_goal_two(pulse, client):
    _note_on(pulse, 'wrapup', YESTERDAY)
    _note_on(pulse, 'goal', TWO_DAYS_AGO)
    _note_on(pulse, 'wrapup', TWO_DAYS_AGO)
    _note_on(pulse, 'goal', '2026-12-14')
    assert [n['title'] for n in _inbox(client)['notes']] == [f'goal {TWO_DAYS_AGO}', f'wrapup {YESTERDAY}']


def test_four_most_pressing_are_shown_and_the_next_comes_in_on_dismissal(pulse, client):
    for kind in ('wrapup', 'lunch', 'study', 'goal', 'brief', 'task', 'streak'):
        _note_on(pulse, kind, TODAY)

    body = _inbox(client)
    assert [n['kind'] for n in body['notes']] == ['streak', 'task', 'brief', 'goal']
    assert body['waiting'] == 3 and body['unread'] == 7

    client.post(f"/api/pulse/notes/{body['notes'][0]['id']}/dismiss")
    body = _inbox(client)
    assert [n['kind'] for n in body['notes']] == ['task', 'brief', 'goal', 'study']
    assert body['waiting'] == 2


def test_todays_note_outranks_an_older_one_of_the_same_kind(pulse, client):
    _note_on(pulse, 'goal', YESTERDAY)
    _note_on(pulse, 'goal', TODAY)
    assert [n['title'] for n in _inbox(client)['notes']] == [f'goal {TODAY}', f'goal {YESTERDAY}']


def test_expired_notes_are_deleted_and_live_ones_kept(pulse):
    keep = [_note_on(pulse, 'brief', '2026-12-15'), _note_on(pulse, 'goal', '2026-12-13'),
            _note_on(pulse, 'brief', TODAY)]
    _note_on(pulse, 'brief', '2026-12-14')
    _note_on(pulse, 'streak', '2026-12-01')
    _note_on(pulse, 'goal', '2026-12-12')
    _note_on(pulse, 'brief', '2026-12-10', user='alice', read=True)

    pulse.run(ny(9))

    assert sorted(row['id'] for row in pulse.notes()) == sorted(keep)


def test_pruning_runs_about_once_an_hour(pulse):
    pulse.run(ny(9))
    _note_on(pulse, 'brief', '2026-12-01')
    pulse.run(ny(9, 30))
    assert len(pulse.notes()) == 1
    pulse.run(ny(10, 1))
    assert pulse.notes() == []


def test_a_pruned_goal_is_not_announced_again_too_soon(pulse):
    only(pulse, 'goal')
    pulse.sql("INSERT INTO goals (user_id, title, target_date, status) VALUES (?, 'Marathon', '2026-12-20', 'active')",
              (pulse.uid(),))
    pulse.run(ny(10, day=14))
    assert [row['kind'] for row in pulse.notes()] == ['goal']
    for day in (15, 16, 17):
        pulse.run(ny(10, day=day))
    # Announced on the 14th, again after three days on the 17th, never deleted in between.
    assert [row['local_date'] for row in pulse.notes()] == ['2026-12-14', '2026-12-17']

