"""The first-run walkthrough's server-side progress (tutorial_api.py)."""
import pytest

from conftest import login, register


def _put(client, **body):
    return client.put('/api/tutorial', json=body)


def test_needs_a_session(client):
    response = client.get('/api/tutorial')
    assert response.status_code in (302, 401)


def test_a_new_account_is_offered_the_tour(client):
    register(client)
    state = client.get('/api/tutorial').get_json()
    assert state == {
        'version': 1, 'last_step': None, 'completed_at': None,
        'skipped_at': None, 'pulse_completed_at': None, 'should_start': True,
    }


def test_steps_are_remembered_and_the_tour_still_resumes(client):
    register(client)
    state = _put(client, event='step', step='pulse-try').get_json()
    assert state['last_step'] == 'pulse-try'
    assert state['should_start'] is True
    assert client.get('/api/tutorial').get_json()['last_step'] == 'pulse-try'


@pytest.mark.parametrize('step', [None, '', 'Home', 'x' * 41, '../etc', 'a b', 7])
def test_step_ids_are_short_slugs_only(client, step):
    register(client)
    assert _put(client, event='step', step=step).status_code == 400


@pytest.mark.parametrize('event', [None, 'finish', 'DROP TABLE'])
def test_unknown_events_are_refused(client, event):
    register(client)
    assert _put(client, event=event).status_code == 400


def test_completing_ends_the_offer_and_runs_the_achievements_check(client, app_module, monkeypatch):
    import tutorial_api

    calls = []

    def fake_evaluate(conn, user_id):
        calls.append(user_id)
        return [{'code': 'tour-guide', 'name': 'Tour guide', 'xp_reward': 10}]

    monkeypatch.setattr(tutorial_api, '_evaluate_badges', fake_evaluate)
    register(client)
    state = _put(client, event='complete').get_json()
    assert state['completed_at'] and state['last_step'] == 'done'
    assert state['should_start'] is False
    assert state['newly_earned'] == [{'code': 'tour-guide', 'name': 'Tour guide'}]
    assert len(calls) == 1

    first = state['completed_at']
    assert _put(client, event='complete').get_json()['completed_at'] == first


def test_the_real_achievements_check_runs_cleanly(client):
    """evaluate_badges from app.py, injected for real: no errors, a list back."""
    register(client)
    assert _put(client, event='complete').status_code == 200
    state = _put(client, event='pulse_complete').get_json()
    assert state['pulse_completed_at']
    assert isinstance(state['newly_earned'], list)


def test_skipping_ends_the_offer(client):
    register(client)
    state = _put(client, event='skip').get_json()
    assert state['skipped_at'] and state['should_start'] is False
    assert state['completed_at'] is None


def test_pulse_step_is_recorded_on_its_own(client):
    register(client)
    state = _put(client, event='pulse_complete').get_json()
    assert state['pulse_completed_at']
    assert state['completed_at'] is None and state['should_start'] is True


def test_restart_clears_the_skip_but_keeps_what_was_earned(client):
    register(client)
    _put(client, event='pulse_complete')
    _put(client, event='complete')
    _put(client, event='skip')
    state = _put(client, event='restart').get_json()
    assert state['skipped_at'] is None and state['last_step'] is None
    assert state['completed_at'] and state['pulse_completed_at']


def test_progress_is_per_account(client):
    register(client)
    _put(client, event='skip')
    client.post('/logout')
    register(client, username='bob')
    login(client, username='bob')
    assert client.get('/api/tutorial').get_json()['should_start'] is True


def test_deleting_an_account_removes_its_tutorial_row(client, app_module, admin_client):
    register(client)  # an ordinary member, who stays
    conn = app_module.get_db_connection()
    conn.execute("INSERT INTO users (username, password_hash) VALUES ('victim', 'x')")
    victim = conn.execute("SELECT id FROM users WHERE username = 'victim'").fetchone()['id']
    conn.execute('INSERT INTO user_tutorials (user_id, completed_at) VALUES (?, CURRENT_TIMESTAMP)', (victim,))
    conn.commit()
    conn.close()

    assert admin_client.delete(f'/api/admin/users/{victim}').status_code == 200

    conn = app_module.get_db_connection()
    assert conn.execute('SELECT COUNT(*) FROM user_tutorials WHERE user_id = ?', (victim,)).fetchone()[0] == 0
    conn.close()
