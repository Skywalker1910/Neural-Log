"""The Pulse and Technology achievements, and that they unlock promptly.

Pulse badges are counted from `ai_actions`: applied changes made inside the app
(`via IS NULL`), never undone ones. Technology badges read the app tour
(`user_tutorials`, migration 037), connections (`oauth_grants`), push devices and
changes made from a connected app (`ai_actions.via`). Each one is checked earned,
not earned, and - where an undo is possible - not earned by an undone change.

The second half is timing. A Pulse apply and an MCP connect or write each run
evaluate_badges themselves, so nobody waits for tomorrow's check-in to see the
badge; and a failure in that evaluation never fails the save.
"""
import json
from datetime import date

import pytest

import achievements
import assistant_api
import mcp_server
from conftest import register
from test_assistant_api import call as model_call, food_id, sse, turn, use_fake
from test_mcp import call as mcp_call, connect, user_id

TUTORIALS_SCHEMA = (
    'CREATE TABLE IF NOT EXISTS user_tutorials (user_id INTEGER PRIMARY KEY, version INTEGER, '
    'last_step TEXT, completed_at TIMESTAMP, skipped_at TIMESTAMP, pulse_completed_at TIMESTAMP, '
    'updated_at TIMESTAMP)'
)
CHATGPT_CALLBACK = 'https://chatgpt.com/connector_platform_oauth_redirect'

NEW_CODES = {
    'pulse-first-change', 'pulse-meal', 'pulse-photo-meal', 'pulse-workout', 'pulse-checkin',
    'pulse-memory', 'pulse-study-plan', 'pulse-changes-50', 'pulse-changes-250',
    'tour-complete', 'pulse-tutorial', 'push-enabled', 'connect-claude', 'connect-chatgpt',
    'connect-both', 'remote-first-change', 'remote-changes-25',
}


@pytest.fixture()
def me(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    uid = conn.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()['id']
    yield conn, uid
    conn.close()


def earned(conn, uid):
    return {row['badge_code'] for row in conn.execute(
        'SELECT badge_code FROM user_badges WHERE user_id = ?', (uid,))}


def evaluate(app_module, conn, uid):
    return {entry['code'] for entry in app_module.evaluate_badges(conn, uid)}


def action(conn, uid, action_type, via=None, status='applied', times=1):
    for _ in range(times):
        conn.execute(
            'INSERT INTO ai_actions (user_id, action_type, payload, status, via) VALUES (?, ?, ?, ?, ?)',
            (uid, action_type, json.dumps({'type': action_type}), status, via))
    conn.commit()


def grant(conn, uid, app, revoked=False):
    conn.execute(
        'INSERT INTO oauth_grants (user_id, client_id, app, scope, revoked_at) VALUES (?, ?, ?, ?, ?)',
        (uid, f'client-{app}', app, 'log:read', '2026-12-01 00:00:00' if revoked else None))
    conn.commit()


# --- the catalogue -----------------------------------------------------------

def test_the_new_entries_are_in_the_catalogue_and_synced(me):
    conn, _ = me
    codes = {entry['code'] for entry in achievements.CATALOGUE}
    assert NEW_CODES <= codes
    stored = {row['code']: row['category'] for row in conn.execute('SELECT code, category FROM achievements')}
    assert {code for code in NEW_CODES if stored.get(code) in ('pulse', 'technology')} == NEW_CODES


def test_the_summary_lists_both_new_categories(client, me):
    badges = client.get('/api/gamification/summary').get_json()['badges']
    categories = {badge['category'] for badge in badges}
    assert {'pulse', 'technology'} <= categories
    tour = next(b for b in badges if b['code'] == 'tour-complete')
    assert tour['earned'] is False and tour['current'] == 0


# --- pulse -------------------------------------------------------------------

@pytest.mark.parametrize('action_type, code', [
    ('meal', 'pulse-meal'),
    ('photo_meal', 'pulse-photo-meal'),
    ('workout', 'pulse-workout'),
    ('checkin', 'pulse-checkin'),
    ('remember', 'pulse-memory'),
    ('study_plan', 'pulse-study-plan'),
])
def test_each_pulse_task_unlocks_its_badge(app_module, me, action_type, code):
    conn, uid = me
    assert code not in evaluate(app_module, conn, uid)
    action(conn, uid, action_type)
    new = evaluate(app_module, conn, uid)
    assert code in new and 'pulse-first-change' in new


def test_a_photo_meal_counts_as_a_meal_but_a_typed_meal_is_not_a_photo(app_module, me):
    conn, uid = me
    action(conn, uid, 'meal')
    new = evaluate(app_module, conn, uid)
    assert 'pulse-meal' in new and 'pulse-photo-meal' not in new


@pytest.mark.parametrize('action_type, code', [
    ('meal', 'pulse-meal'), ('workout', 'pulse-workout'), ('remember', 'pulse-memory'),
])
def test_an_undone_change_does_not_count(app_module, me, action_type, code):
    conn, uid = me
    action(conn, uid, action_type, status='undone')
    new = evaluate(app_module, conn, uid)
    assert code not in new and 'pulse-first-change' not in new


def test_a_connected_apps_change_is_not_a_pulse_change(app_module, me):
    conn, uid = me
    action(conn, uid, 'meal', via='Claude')
    new = evaluate(app_module, conn, uid)
    assert 'pulse-meal' not in new and 'pulse-first-change' not in new
    assert 'remote-first-change' in new


def test_fifty_pulse_changes(app_module, me):
    conn, uid = me
    action(conn, uid, 'lifestyle', times=49)
    action(conn, uid, 'lifestyle', status='undone', times=5)
    assert 'pulse-changes-50' not in evaluate(app_module, conn, uid)
    action(conn, uid, 'lifestyle')
    assert 'pulse-changes-50' in evaluate(app_module, conn, uid)
    assert 'pulse-changes-250' not in earned(conn, uid)


def test_pulse_badges_pay_their_xp(app_module, me):
    conn, uid = me
    action(conn, uid, 'remember')
    evaluate(app_module, conn, uid)
    paid = conn.execute(
        "SELECT xp FROM xp_transactions WHERE user_id = ? AND source_key = 'badge:pulse-memory'",
        (uid,)).fetchone()
    assert paid['xp'] == 10


# --- technology --------------------------------------------------------------

def test_the_tour_and_the_pulse_tutorial_are_separate_badges(app_module, me):
    conn, uid = me
    # The table arrives with migration 037; before it, both read as not done.
    assert {'tour-complete', 'pulse-tutorial'}.isdisjoint(evaluate(app_module, conn, uid))

    conn.execute(TUTORIALS_SCHEMA)
    conn.execute("INSERT INTO user_tutorials (user_id, version, last_step, skipped_at) "
                 "VALUES (?, 1, 'home', '2026-12-20 10:00:00')", (uid,))
    conn.commit()
    assert {'tour-complete', 'pulse-tutorial'}.isdisjoint(evaluate(app_module, conn, uid))

    conn.execute("UPDATE user_tutorials SET completed_at = '2026-12-20 10:05:00' WHERE user_id = ?", (uid,))
    conn.commit()
    new = evaluate(app_module, conn, uid)
    assert 'tour-complete' in new and 'pulse-tutorial' not in new

    conn.execute("UPDATE user_tutorials SET pulse_completed_at = '2026-12-20 10:09:00' WHERE user_id = ?", (uid,))
    conn.commit()
    assert 'pulse-tutorial' in evaluate(app_module, conn, uid)


def test_someone_elses_tour_is_not_yours(client, app_module, me):
    conn, uid = me
    conn.execute(TUTORIALS_SCHEMA)
    conn.execute("INSERT INTO user_tutorials (user_id, completed_at, pulse_completed_at) "
                 "VALUES (?, '2026-12-20', '2026-12-20')", (uid + 1000,))
    conn.commit()
    assert {'tour-complete', 'pulse-tutorial'}.isdisjoint(evaluate(app_module, conn, uid))


def test_connecting_claude_then_chatgpt(app_module, me):
    conn, uid = me
    grant(conn, uid, 'Claude')
    new = evaluate(app_module, conn, uid)
    assert 'connect-claude' in new and 'connect-chatgpt' not in new and 'connect-both' not in new

    grant(conn, uid, 'ChatGPT')
    new = evaluate(app_module, conn, uid)
    assert {'connect-chatgpt', 'connect-both'} <= new


def test_a_revoked_connection_still_counts(app_module, me):
    conn, uid = me
    grant(conn, uid, 'ChatGPT', revoked=True)
    assert 'connect-chatgpt' in evaluate(app_module, conn, uid)


def test_two_claude_connections_are_not_multi_platform(app_module, me):
    conn, uid = me
    grant(conn, uid, 'Claude')
    grant(conn, uid, 'Claude', revoked=True)
    grant(conn, uid, 'An app (on your computer)')
    new = evaluate(app_module, conn, uid)
    assert 'connect-both' not in new and 'connect-chatgpt' not in new


def test_changes_from_connected_apps(app_module, me):
    conn, uid = me
    action(conn, uid, 'lifestyle', via='ChatGPT', status='undone')
    assert 'remote-first-change' not in evaluate(app_module, conn, uid)
    action(conn, uid, 'lifestyle', via='ChatGPT', times=24)
    new = evaluate(app_module, conn, uid)
    assert 'remote-first-change' in new and 'remote-changes-25' not in new
    action(conn, uid, 'meal', via='Claude')
    assert 'remote-changes-25' in evaluate(app_module, conn, uid)


def test_turning_on_notifications(app_module, me):
    conn, uid = me
    assert 'push-enabled' not in evaluate(app_module, conn, uid)
    conn.execute("INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth) "
                 "VALUES (?, 'https://push.example/1', 'k', 'a')", (uid,))
    conn.commit()
    assert 'push-enabled' in evaluate(app_module, conn, uid)


# --- unlocking promptly ------------------------------------------------------

def test_a_pulse_meal_unlocks_in_the_same_turn(client, app_module, monkeypatch, me):
    """The applier's own recompute runs before the ai_actions row exists, so
    without the evaluation after store.apply this would wait for the next save."""
    conn, uid = me
    use_fake(monkeypatch, turn(calls=[model_call('propose_meal', {
        'date': None, 'meal': 'breakfast',
        'items': [{'food_id': food_id(conn), 'name': 'Oats', 'grams': 80}],
    })]), turn(text='Logged.'))

    events = sse(client.post('/api/assistant/chat', json={'message': 'I had oats', 'auto_apply': True}))

    assert any(e['type'] == 'applied' for e in events)
    assert {'pulse-first-change', 'pulse-meal'} <= earned(conn, uid)


def test_confirming_a_held_proposal_unlocks(client, app_module, me):
    from assistant import store
    conn, uid = me
    proposal_id = store.create_proposal(conn, uid, None, [
        {'type': 'lifestyle', 'date': date.today().isoformat(), 'water_ml': 1500, 'steps': None, 'mood': None}])

    response = client.post(f'/api/assistant/proposals/{proposal_id}/apply', json={})

    assert response.get_json()['success'] is True, response.get_json()
    assert 'pulse-first-change' in earned(conn, uid)


def test_connecting_claude_unlocks_at_once(client, app_module, me):
    conn, uid = me
    connect(client)
    assert 'connect-claude' in earned(conn, uid)
    assert 'remote-first-change' not in earned(conn, uid)


def test_connecting_both_apps_unlocks_multi_platform(client, app_module, me):
    conn, uid = me
    connect(client)
    connect(client, redirect_uri=CHATGPT_CALLBACK)
    assert {'connect-claude', 'connect-chatgpt', 'connect-both'} <= earned(conn, uid)


def test_logging_from_claude_unlocks_at_once(client, app_module, me):
    conn, uid = me
    tokens, _ = connect(client)
    result = mcp_call(client, tokens['access_token'], 'propose_lifestyle',
                      {'date': '2026-01-05', 'water_ml': 1500})
    assert result['isError'] is False, result
    assert 'remote-first-change' in earned(conn, uid)
    assert 'pulse-first-change' not in earned(conn, uid)
    assert user_id(client) == uid


def test_a_failing_evaluation_never_fails_the_save(client, app_module, monkeypatch, me):
    conn, uid = me

    def broken(*_args, **_kwargs):
        raise RuntimeError('badge store is down')

    monkeypatch.setattr(mcp_server, '_evaluate_badges', broken)
    monkeypatch.setattr(assistant_api, '_evaluate_badges', broken)
    import mcp_auth
    monkeypatch.setattr(mcp_auth, '_evaluate_badges', broken)

    tokens, _ = connect(client)  # asserts the token response is a 200
    result = mcp_call(client, tokens['access_token'], 'propose_lifestyle',
                      {'date': '2026-01-05', 'water_ml': 900})
    assert result['isError'] is False, result
    assert conn.execute('SELECT COUNT(*) FROM ai_actions WHERE user_id = ?', (uid,)).fetchone()[0] == 1


def test_evaluate_quietly_swallows_and_reports_nothing(me):
    conn, uid = me

    def broken(*_args):
        raise RuntimeError('nope')

    assert achievements.evaluate_quietly(broken, conn, uid) == []
    assert achievements.evaluate_quietly(None, conn, uid) == []
