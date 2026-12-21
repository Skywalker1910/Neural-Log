"""Regression tests for the December 2026 security review.

Each test is named for the attack it stops and reproduces it the way it was
demonstrated against a local server: the same request, from an account that
should not be able to do it. The write-up is docs/security/SECURITY_REVIEW.md.

`test_security.py` covers the controls the app was built with. This file covers
the gaps found in them, so a test here failing means a hole has reopened.
"""
import json
from datetime import date, timedelta

import pytest

import security
from conftest import login, register
from test_assistant_api import call, sse, turn, use_fake


def switch(client, username, password='password123'):
    client.post('/logout')
    response = login(client, username, password)
    assert response.status_code == 200, response.get_json()


def two_accounts(client):
    """alice (the victim) and mallory (the attacker), mallory signed in."""
    register(client, username='alice')
    client.post('/logout')
    register(client, username='mallory')


# --- signing in ---------------------------------------------------------------

def test_signing_in_to_your_own_account_does_not_reset_a_lockout_on_someone_elses(client):
    """Nine guesses, one sign-in to your own account, nine more - forever.

    A successful sign-in used to clear every failure from the caller's address,
    including the ones against other usernames, so any account holder could
    reset both the per-username and the per-address limit at will.
    """
    two_accounts(client)
    client.post('/logout')

    guesses = 0
    for _ in range(2):
        for _ in range(security.MAX_FAILURES_PER_USERNAME - 1):
            client.post('/login', json={'username': 'alice', 'password': f'guess{guesses}'})
            guesses += 1
        assert login(client, 'mallory').status_code == 200
        client.post('/logout')

    response = client.post('/login', json={'username': 'alice', 'password': 'one more'})
    assert response.status_code == 429


def test_an_unknown_username_still_costs_a_password_hash(client, monkeypatch):
    """Answering an unknown name without hashing made response time a username oracle."""
    calls = []
    monkeypatch.setattr(security, 'check_password_hash',
                        lambda stored, given: calls.append(given) or False)

    client.post('/login', json={'username': 'nobody-here', 'password': 'hunter2'})

    assert calls == ['hunter2']


def test_a_login_body_that_is_not_an_object_is_refused_not_a_crash(client):
    response = client.post('/login', json=['alice'])
    assert response.status_code == 401


# --- sessions -----------------------------------------------------------------

def test_changing_your_password_signs_out_every_other_session(app_module):
    """A cookie stolen before the change used to stay valid for thirty days."""
    mine, stolen = app_module.app.test_client(), app_module.app.test_client()
    register(mine)
    login(stolen)
    assert stolen.get('/api/current-user').status_code == 200

    response = mine.post('/api/user/reset-password',
                         json={'current_password': 'password123', 'new_password': 'new-password-1'})

    assert response.get_json()['success'] is True
    assert mine.get('/api/current-user').status_code == 200
    assert stolen.get('/api/current-user').status_code == 302


def test_an_admin_password_reset_signs_the_account_out(app_module, admin_client):
    admin, victim = admin_client, app_module.app.test_client()
    register(victim, username='bob')
    bob_id = victim.get('/api/current-user').get_json()['user_id']

    assert admin.post(f'/api/admin/users/{bob_id}/reset-password',
                      json={'new_password': 'reset-by-admin'}).status_code == 200

    assert victim.get('/api/current-user').status_code == 302
    assert login(victim, 'bob', 'reset-by-admin').status_code == 200


def test_a_session_from_before_the_upgrade_keeps_working(client):
    """Cookies issued before migration 030 carry no version; they must not be signed out."""
    register(client)
    with client.session_transaction() as session:
        session.pop('session_version', None)

    assert client.get('/api/current-user').status_code == 200


# --- registration -------------------------------------------------------------

@pytest.mark.parametrize('username', [
    '<img src=x onerror=alert(document.cookie)>',
    '"><script>alert(1)</script>',
    'a b',
    'x',
    'a' * 33,
])
def test_a_username_cannot_carry_markup(client, username):
    """The leaderboard shows every username to every account; the classic page
    rendered it with innerHTML, so a username was a stored XSS against the admin."""
    response = register(client, username=username)

    assert response.status_code == 400
    assert response.get_json()['message'] == security.USERNAME_RULE


def test_there_is_no_rename_route_left_to_smuggle_markup_through(client):
    """Renaming went with the classic dashboard (its only caller), so a username
    is only ever set at registration, where the rule above applies."""
    register(client)

    response = client.put('/api/user/profile', json={'username': '<svg onload=alert(1)>'})

    assert response.status_code in (404, 405)
    assert client.get('/api/leaderboard/overall').get_json()['entries'][0]['username'] == 'alice'


def test_registration_holds_the_same_password_minimum_as_a_password_change(client):
    response = register(client, username='weak', password='a')

    assert response.status_code == 400
    assert 'at least' in response.get_json()['message']


@pytest.mark.parametrize('body', ['null', '[]', '"alice"', '{"username": ["x"], "password": "password123"}'])
def test_a_malformed_registration_is_a_400_not_a_crash(client, body):
    response = client.post('/register', data=body, content_type='application/json')
    assert response.status_code == 400


def test_a_single_use_invite_cannot_be_spent_twice_by_racing_it(client, app_module, monkeypatch):
    """Two sign-ups that both pass the check before either redeems.

    The check is simulated as having passed for the second one, which is what a
    concurrent request sees; the claim has to fail and take the account with it.
    """
    monkeypatch.setenv('REGISTRATION_MODE', 'invite')
    conn = app_module.get_db_connection()
    conn.execute("INSERT INTO invite_codes (code, created_by_name) VALUES ('one-time', 'boss')")
    conn.commit()

    assert register(client, username='first', invite_code='one-time').status_code == 201
    client.post('/logout')

    monkeypatch.setattr(security, 'check_registration', lambda payload, conn=None: (True, None, None))
    response = register(client, username='second', invite_code='one-time')

    assert response.status_code == 403
    assert conn.execute("SELECT 1 FROM users WHERE username = 'second'").fetchone() is None
    conn.close()


def test_an_admins_username_is_no_way_into_the_admin_center(client, app_module):
    """Admins and users are separate tables: registering an app account with an
    admin's username (and even password) gives no admin session."""
    from conftest import ADMIN_PASSWORD, admin_code, fresh_admin_client, make_admin
    _, secret = make_admin(app_module, username='aditya')
    assert register(client, username='aditya', password=ADMIN_PASSWORD).status_code == 201

    admin = fresh_admin_client()
    assert admin.get('/api/admin/auth/session').get_json() == {'signed_in': False}
    assert admin.get('/api/admin/users').status_code == 401
    # The admin's own sign-in is still their own, untouched.
    assert admin.post('/api/admin/auth/login', json={
        'username': 'aditya', 'password': ADMIN_PASSWORD, 'code': admin_code(secret)}).status_code == 200


# --- other people's rows ------------------------------------------------------

def test_a_recipe_cannot_borrow_another_accounts_custom_food(client):
    """Walking food ids through a recipe listed everyone's private foods."""
    register(client, username='alice')
    secret = client.post('/api/foods', json={'name': 'Alice clinic shake', 'kcal_per_100g': 99}).get_json()
    client.post('/logout')
    register(client, username='mallory')

    response = client.post('/api/recipes', json={
        'name': 'probe', 'ingredients': [{'food_id': secret['id'], 'grams': 100}],
    })

    assert response.status_code == 400
    assert 'Alice clinic shake' not in response.get_data(as_text=True)


def test_a_study_session_cannot_be_refiled_under_another_accounts_topic(client):
    """It showed the victim's topic and area names, and inflated their totals."""
    register(client, username='alice')
    area = client.post('/api/learning/areas', json={'name': 'Alice private area'}).get_json()
    topic = client.post('/api/learning/topics', json={'name': 'Alice topic', 'area_id': area['id']}).get_json()
    client.post('/logout')
    register(client, username='mallory')
    session = client.post('/api/learning/sessions', json={
        'date': date.today().isoformat(), 'duration_minutes': 600,
    }).get_json()

    response = client.put(f'/api/learning/sessions/{session["id"]}', json={'topic_id': topic['id']})

    assert response.status_code == 404
    listed = client.get('/api/learning/sessions').get_json()['sessions']
    assert all(row['topic_name'] is None for row in listed)
    switch(client, 'alice')
    assert client.get('/api/learning/areas').get_json()['areas'][0]['total_minutes'] == 0


def test_a_workout_cannot_claim_another_accounts_routine(client):
    register(client, username='alice')
    routine = client.post('/api/routines', json={'name': 'Alice push'}).get_json()
    client.post('/logout')
    register(client, username='mallory')

    workout = client.post('/api/workouts', json={
        'date': date.today().isoformat(), 'routine_id': routine['id'],
    }).get_json()

    assert workout['routine_id'] is None
    assert workout['name'] == 'Workout'


# --- Pulse: an edited proposal is still checked ------------------------------

def custom_food_of(client, owner, name='Alice clinic shake'):
    switch(client, owner)
    food = client.post('/api/foods', json={'name': name, 'kcal_per_100g': 99}).get_json()
    return food['id']


def pending_proposal(client, monkeypatch, *calls):
    use_fake(monkeypatch, turn(calls=list(calls)), turn(text='Ready.'))
    events = sse(client.post('/api/assistant/chat', json={'message': 'please'}))
    return next(event for event in events if event['type'] == 'proposal')


def library_food(app_module):
    conn = app_module.get_db_connection()
    food_id = conn.execute("SELECT id FROM foods WHERE user_id IS NULL LIMIT 1").fetchone()['id']
    conn.close()
    return food_id


def test_an_edited_meal_cannot_log_another_accounts_food(client, app_module, monkeypatch):
    """The confirm payload is the person's copy: values are theirs to change,
    so a food id changed there must be checked again at apply time."""
    two_accounts(client)
    secret = custom_food_of(client, 'alice')
    switch(client, 'mallory')
    today = date.today().isoformat()
    proposal = pending_proposal(client, monkeypatch, call('propose_meal', {
        'date': today, 'meal': 'lunch', 'items': [{'food_id': library_food(app_module), 'grams': 100}],
    }))

    edited = proposal['actions']
    edited[0]['items'][0]['food_id'] = secret
    result = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply',
                         json={'actions': edited}).get_json()

    assert result['success'] is False
    day = client.get(f'/api/nutrition/{today}').get_data(as_text=True)
    assert 'Alice clinic shake' not in day


def test_an_edited_food_correction_cannot_point_at_another_accounts_food(client, app_module, monkeypatch):
    two_accounts(client)
    secret = custom_food_of(client, 'alice')
    switch(client, 'mallory')
    today = date.today().isoformat()
    client.post(f'/api/nutrition/{today}/entries', json={'food_id': library_food(app_module), 'grams': 50})
    entry = client.get(f'/api/nutrition/{today}').get_json()['entries'][0]
    proposal = pending_proposal(client, monkeypatch, call('propose_edit_food_entry', {
        'entry_id': entry['id'], 'grams': 60, 'meal': None, 'food_id': None,
    }))

    edited = proposal['actions']
    edited[0]['food_id'] = secret
    result = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply',
                         json={'actions': edited}).get_json()

    assert result['success'] is False
    assert 'Alice clinic shake' not in client.get(f'/api/nutrition/{today}').get_data(as_text=True)


@pytest.mark.edit_lock
@pytest.mark.parametrize('blank', [None, '', 'today'])
def test_blanking_a_proposals_date_does_not_skip_the_edit_lock(client, app_module, monkeypatch, blank):
    """Propose deleting today's entry, then confirm with the id of one from last
    month and the date blanked: the lock was only checked against the action's
    date, which the person controls."""
    register(client, username='mallory')
    user_id = client.get('/api/current-user').get_json()['user_id']
    today = date.today().isoformat()
    old = (date.today() - timedelta(days=40)).isoformat()
    food = library_food(app_module)
    conn = app_module.get_db_connection()
    old_id = conn.execute(
        "INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) "
        "VALUES (?, ?, 'lunch', ?, 100, 0)", (user_id, old, food)).lastrowid
    new_id = conn.execute(
        "INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) "
        "VALUES (?, ?, 'lunch', ?, 100, 1)", (user_id, today, food)).lastrowid
    conn.commit()
    proposal = pending_proposal(client, monkeypatch, call('propose_delete', {'kind': 'food_entry', 'id': new_id}))

    edited = proposal['actions']
    edited[0]['id'] = old_id
    edited[0]['date'] = today if blank == 'today' else blank
    result = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply',
                         json={'actions': edited}).get_json()

    assert result['success'] is False
    assert conn.execute('SELECT 1 FROM food_entries WHERE id = ?', (old_id,)).fetchone() is not None
    conn.close()


@pytest.mark.edit_lock
def test_a_logged_entry_with_no_date_is_refused(client, app_module, monkeypatch):
    register(client, username='mallory')
    proposal = pending_proposal(client, monkeypatch, call('propose_meal', {
        'date': date.today().isoformat(), 'meal': 'lunch',
        'items': [{'food_id': library_food(app_module), 'grams': 100}],
    }))

    edited = proposal['actions']
    edited[0]['date'] = ''
    result = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply',
                         json={'actions': edited}).get_json()

    assert result['success'] is False
    assert 'YYYY-MM-DD' in result['failed']


@pytest.mark.parametrize('tag', [
    '[[save_plan={sid}]]', '[[save_goal={sid}]]', '[[save_recipe={sid}]]', '[[pick_recipe={sid}]]',
    '[[quiz_done={sid} score=5]]', '[[task_done={task}]]', '[[study item={item}]] Minutes: 30',
    '[[study topic={topic}]] Minutes: 30', '[[repeat={workout}]]', '[[routine={routine}]]',
])
def test_a_forged_tap_tag_cannot_reach_another_accounts_rows(client, app_module, monkeypatch, tag):
    """Taps are answered without the model, from ids in the message. A typed
    message can carry any id, so every one of them must be scoped to the sender."""
    register(client, username='alice')
    alice = client.get('/api/current-user').get_json()['user_id']
    today = date.today().isoformat()
    task = client.post('/api/tasks', json={'title': 'Alice task'}).get_json()['id']
    area = client.post('/api/learning/areas', json={'name': 'A'}).get_json()['id']
    topic = client.post('/api/learning/topics', json={'name': 'Alice topic', 'area_id': area}).get_json()['id']
    routine = client.post('/api/routines', json={'name': 'Alice routine'}).get_json()['id']
    workout = client.post('/api/workouts', json={'date': today, 'name': 'Alice session'}).get_json()['id']
    conn = app_module.get_db_connection()
    sid = conn.execute("INSERT INTO ai_suggestions (user_id, kind, payload) VALUES (?, 'study_plan', ?)",
                       (alice, json.dumps({'title': 'Alice plan'}))).lastrowid
    plan = conn.execute("INSERT INTO study_plans (user_id, title, subject, start_date, end_date, hours_per_week) "
                        "VALUES (?, 'P', 'S', ?, ?, 3)", (alice, today, today)).lastrowid
    item = conn.execute("INSERT INTO study_plan_items (user_id, plan_id, week, title, minutes, position) "
                        "VALUES (?, ?, 1, 'Alice item', 30, 0)", (alice, plan)).lastrowid
    conn.commit()
    client.post('/logout')
    register(client, username='mallory')
    use_fake(monkeypatch, turn(text='(the model was asked)'))

    message = tag.format(sid=sid, task=task, item=item, topic=topic, workout=workout, routine=routine)
    events = sse(client.post('/api/assistant/chat', json={'message': message}))

    text = json.dumps(events)
    assert 'Alice' not in text
    assert not any(event['type'] in ('proposal', 'applied') for event in events)
    assert conn.execute('SELECT completed_on FROM tasks WHERE id = ?', (task,)).fetchone()[0] is None
    assert conn.execute('SELECT done_at FROM study_plan_items WHERE id = ?', (item,)).fetchone()[0] is None
    conn.close()


def test_undo_of_another_accounts_action_is_refused(client, app_module, monkeypatch):
    register(client, username='alice')
    alice = client.get('/api/current-user').get_json()['user_id']
    conn = app_module.get_db_connection()
    action = conn.execute(
        "INSERT INTO ai_actions (user_id, action_type, payload, result, effect, status) "
        "VALUES (?, 'meal', '{}', 'x', '{\"created\": {}}', 'applied')", (alice,)).lastrowid
    conn.commit()
    conn.close()
    client.post('/logout')
    register(client, username='mallory')

    response = client.post(f'/api/assistant/actions/{action}/undo')

    assert response.status_code == 400
    assert response.get_json()['message'] == 'No such action.'


# --- staying up -----------------------------------------------------------------

def test_a_goal_with_an_unreadable_date_is_refused_rather_than_breaking_the_page(client):
    """One bad date used to make every later GET /api/goals a 500."""
    register(client)

    assert client.post('/api/goals', json={'title': 'g', 'target_date': 'soon'}).status_code == 400
    goal = client.post('/api/goals', json={'title': 'g'}).get_json()
    assert client.put(f'/api/goals/{goal["id"]}', json={'target_date': 'later'}).status_code == 400
    assert client.get('/api/goals').status_code == 200


def test_the_excel_export_is_built_in_memory(client, app_module, tmp_path):
    """It was saved under a per-second filename: two exports in one second
    shared a file, and every export ever made stayed on the server."""
    register(client)

    response = client.get('/api/export/excel')

    assert response.status_code == 200
    assert response.data[:2] == b'PK'
    assert not (tmp_path / 'exports').exists()


def test_deleting_an_account_takes_its_assistant_history_with_it(client, app_module, admin_client):
    register(client, username='owner')
    client.post('/logout')
    register(client, username='bob')
    bob = client.get('/api/current-user').get_json()['user_id']
    conn = app_module.get_db_connection()
    conversation = conn.execute("INSERT INTO ai_conversations (user_id) VALUES (?)", (bob,)).lastrowid
    conn.execute("INSERT INTO ai_messages (conversation_id, role, content) VALUES (?, 'user', 'private')",
                 (conversation,))
    conn.execute("INSERT INTO ai_suggestions (user_id, kind, payload) VALUES (?, 'recipe', '{}')", (bob,))
    conn.execute("INSERT INTO weekly_posts (user_id, week_end) VALUES (?, '2026-11-01')", (bob,))
    conn.execute("INSERT INTO ai_traces (user_id, feature, outcome) VALUES (?, 'general', 'reply')", (bob,))
    conn.commit()
    assert admin_client.delete(f'/api/admin/users/{bob}').get_json()['success'] is True

    for table in ('ai_conversations', 'ai_suggestions', 'weekly_posts'):
        assert conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id = ?', (bob,)).fetchone()[0] == 0
    assert conn.execute('SELECT COUNT(*) FROM ai_messages WHERE conversation_id = ?',
                        (conversation,)).fetchone()[0] == 0
    # The trace stays for cost history, unlinked from the person.
    assert conn.execute('SELECT COUNT(*) FROM ai_traces WHERE user_id = ?', (bob,)).fetchone()[0] == 0
    assert conn.execute('SELECT COUNT(*) FROM ai_traces WHERE user_id IS NULL').fetchone()[0] == 1
    conn.close()


def test_responses_carry_the_security_headers_without_a_proxy(client):
    """Caddy adds these in production; the app now sends them itself, so a
    deployment without Caddy is not served frameable and sniffable."""
    response = client.get('/login')

    assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'
