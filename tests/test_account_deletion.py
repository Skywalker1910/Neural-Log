"""Self-service account deletion: the request, the 30 days, the recovery, the purge."""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import assert_admin_only, login, register


def _uid(app_module, username):
    conn = app_module.get_db_connection()
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _user(app_module, user_id):
    conn = app_module.get_db_connection()
    try:
        return dict(conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone())
    finally:
        conn.close()


def _two_accounts(client):
    """alice and bob, signed in as bob."""
    register(client, username='alice')
    client.post('/logout')
    register(client, username='bob')


def _delete(client, password='password123', confirm='bob'):
    return client.post('/api/account/delete', json={'password': password, 'confirm': confirm})


def _connect_app(app_module, user_id):
    conn = app_module.get_db_connection()
    conn.execute("INSERT INTO oauth_clients (client_id, name, redirect_uris) VALUES ('c1', 'Claude', '[]')")
    grant = conn.execute(
        "INSERT INTO oauth_grants (user_id, client_id, app, scope, session_version) "
        "VALUES (?, 'c1', 'claude', 'read write', 0)", (user_id,)).lastrowid
    conn.execute(
        "INSERT INTO oauth_tokens (token_hash, grant_id, user_id, kind, expires_at) "
        "VALUES ('h', ?, ?, 'access', datetime('now', '+1 hour'))", (grant, user_id))
    conn.commit()
    conn.close()


def test_wrong_password_is_refused_and_nothing_changes(client, app_module):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')

    response = _delete(client, password='not-my-password')

    # 400, not 401/403: the SPA treats those as "signed out" and leaves the page.
    assert response.status_code == 400
    assert response.get_json()['error'] == 'wrong_password'
    assert _user(app_module, bob)['is_active'] == 1
    assert _user(app_module, bob)['deletion_requested_at'] is None
    assert client.get('/api/current-user').status_code == 200  # still signed in


def test_the_username_must_be_typed_to_confirm(client, app_module):
    _two_accounts(client)

    response = _delete(client, confirm='yes')

    assert response.status_code == 400
    assert response.get_json()['error'] == 'confirm_mismatch'
    assert _user(app_module, _uid(app_module, 'bob'))['is_active'] == 1


def test_the_first_and_only_account_can_delete_itself(client, app_module):
    """Admins are not users, so no account is ever 'the last admin'."""
    register(client, username='alice')

    response = client.post('/api/account/delete', json={'password': 'password123', 'confirm': 'alice'})

    assert response.status_code == 200
    assert _user(app_module, _uid(app_module, 'alice'))['deletion_requested_at']


def test_deletion_marks_the_account_signs_out_and_disconnects_apps(client, app_module):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _connect_app(app_module, bob)

    response = _delete(client)

    assert response.status_code == 200
    body = response.get_json()
    assert body['success'] is True and body['recovery_days'] == 30
    user = _user(app_module, bob)
    assert user['is_active'] == 0
    assert user['deletion_requested_at'] and user['purge_after']
    requested = datetime.fromisoformat(user['deletion_requested_at'])
    assert datetime.fromisoformat(user['purge_after']) - requested == timedelta(days=30)
    assert user['session_version'] == 1

    # Signed out: this cookie no longer reaches the app.
    assert client.get('/api/current-user').status_code in (302, 401)

    conn = app_module.get_db_connection()
    assert conn.execute('SELECT COUNT(*) FROM oauth_tokens WHERE user_id = ?', (bob,)).fetchone()[0] == 0
    assert conn.execute('SELECT revoked_at FROM oauth_grants WHERE user_id = ?', (bob,)).fetchone()[0]
    # The rows themselves stay: that is the recovery snapshot.
    assert conn.execute('SELECT COUNT(*) FROM users WHERE id = ?', (bob,)).fetchone()[0] == 1
    conn.close()


def test_the_username_stays_reserved_while_pending(client, app_module):
    _two_accounts(client)
    _delete(client)

    again = register(client, username='bob')

    assert again.status_code == 400


def test_a_pending_account_drops_off_the_leaderboard(client, app_module):
    _two_accounts(client)
    _delete(client)
    login(client, username='alice')

    names = [e['username'] for e in client.get('/api/leaderboard/overall').get_json()['entries']]

    assert 'bob' not in names and 'alice' in names


def test_signing_in_lands_on_recovery_and_restore_works(client, app_module):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _delete(client)

    response = login(client, username='bob')

    assert response.status_code == 200
    body = response.get_json()
    assert body['recovery'] is True and body['redirect'] == '/account/recovery'
    # The recovery cookie is not a session: the app itself is still closed.
    assert client.get('/api/current-user').status_code in (302, 401)

    page = client.get('/account/recovery')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Restore my account' in html and 'Download my data' in html and 'Sign out' in html
    assert '<strong>30</strong>' in html

    restored = client.post('/account/recovery/restore')
    assert restored.status_code == 302 and restored.headers['Location'].endswith('/')
    user = _user(app_module, bob)
    assert user['is_active'] == 1 and user['deletion_requested_at'] is None and user['purge_after'] is None
    assert client.get('/api/current-user').status_code == 200

    client.post('/logout')
    assert login(client, username='bob').get_json().get('recovery') is None


def test_recovery_needs_the_right_password(client, app_module):
    _two_accounts(client)
    _delete(client)

    assert login(client, username='bob', password='wrong-password').status_code == 401
    assert client.get('/account/recovery').status_code == 302


def test_recovery_page_without_a_recovery_cookie_goes_to_login(client):
    response = client.get('/account/recovery')

    assert response.status_code == 302 and '/login' in response.headers['Location']
    assert client.post('/account/recovery/restore').status_code == 302


def test_an_admin_suspended_account_is_still_refused(client, app_module, admin_client):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    client.post('/logout')
    assert admin_client.post(f'/api/admin/users/{bob}/toggle-active').get_json()['is_active'] is False

    response = login(client, username='bob')

    assert response.status_code == 401
    assert client.get('/account/recovery').status_code == 302
    assert client.get('/api/account/export').status_code == 401
    # Nor can an admin's "restore" turn a suspension into an active account.
    assert admin_client.post(f'/api/admin/users/{bob}/restore').status_code == 404
    assert _user(app_module, bob)['is_active'] == 0


def test_after_the_window_the_password_no_longer_opens_recovery(client, app_module, monkeypatch):
    import account_api
    _two_accounts(client)
    _delete(client)
    later = datetime.now(timezone.utc) + timedelta(days=31)
    monkeypatch.setattr(account_api, 'now_utc', lambda: later)

    assert login(client, username='bob').status_code == 401


def test_admin_sees_pending_deletions_and_can_restore(client, app_module, admin_client):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _delete(client)

    pending = admin_client.get('/api/admin/account-deletions').get_json()

    assert [p['username'] for p in pending] == ['bob']
    assert pending[0]['purge_after']
    assert admin_client.post(f'/api/admin/users/{bob}/restore').get_json()['success'] is True
    assert admin_client.get('/api/admin/account-deletions').get_json() == []
    assert _user(app_module, bob)['is_active'] == 1


def test_pending_deletions_are_admin_center_only(client, app_module):
    _two_accounts(client)

    assert_admin_only(client, '/api/admin/account-deletions')
    assert_admin_only(client, f"/api/admin/users/{_uid(app_module, 'alice')}/restore", 'POST')


def _fill(app_module, user_id):
    """A row in a broad spread of the person's tables, children included."""
    conn = app_module.get_db_connection()
    q = conn.execute
    q("INSERT INTO activities (user_id, date, activity_name) VALUES (?, '2026-12-01', 'Daily Checklist')", (user_id,))
    q("INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) VALUES (?, '2026-12-01', 10, 0, 10)", (user_id,))
    sid = q("INSERT INTO workout_sessions (user_id, date, name) VALUES (?, '2026-12-01', 'Push')", (user_id,)).lastrowid
    ex = q('SELECT id FROM exercises LIMIT 1').fetchone()[0]
    q('INSERT INTO exercise_sets (session_id, exercise_id, position, weight, reps) VALUES (?, ?, 1, 60, 5)', (sid, ex))
    cid = q("INSERT INTO ai_conversations (user_id, kind) VALUES (?, 'chat')", (user_id,)).lastrowid
    q("INSERT INTO ai_messages (conversation_id, role, content) VALUES (?, 'user', 'hello')", (cid,))
    q("INSERT INTO lifestyle_days (user_id, date, journal) VALUES (?, '2026-12-01', 'a quiet day')", (user_id,))
    q("INSERT INTO pulse_notes (user_id, kind, local_date, title, body) VALUES (?, 'brief', '2026-12-01', 't', 'b')", (user_id,))
    q("INSERT INTO ai_usage (user_id, feature, model) VALUES (?, 'chat', 'm')", (user_id,))
    q("INSERT INTO ai_traces (user_id, feature, outcome) VALUES (?, 'chat', 'ok')", (user_id,))
    conn.commit()
    conn.close()


def _rows_left(app_module, user_id):
    import account_data
    conn = app_module.get_db_connection()
    try:
        left = {}
        for table in account_data.user_tables(conn):
            if table in account_data.PURGE_KEEPS:
                continue
            n = conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id = ?', (user_id,)).fetchone()[0]
            if n:
                left[table] = n
        for table, links in account_data.CHILD_TABLES:
            for column, parent in links:
                n = conn.execute(f'SELECT COUNT(*) FROM {table} WHERE {column} NOT IN (SELECT id FROM {parent})').fetchone()[0]
                if n:
                    left[f'{table} (orphaned)'] = n
        if conn.execute('SELECT COUNT(*) FROM users WHERE id = ?', (user_id,)).fetchone()[0]:
            left['users'] = 1
        return left
    finally:
        conn.close()


def test_the_purge_waits_thirty_days_then_removes_everything(client, app_module):
    import account_api
    _two_accounts(client)
    bob, alice = _uid(app_module, 'bob'), _uid(app_module, 'alice')
    _fill(app_module, bob)
    _fill(app_module, alice)
    _delete(client)
    now = datetime.now(timezone.utc)

    # Day 29: nothing happens.
    assert account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                               now=now + timedelta(days=29)) == []
    assert _user(app_module, bob)['username'] == 'bob'

    # Day 30 and a bit: gone, every table.
    purged = account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                                 now=now + timedelta(days=30, minutes=1))
    assert purged == [bob]
    assert _rows_left(app_module, bob) == {}

    conn = app_module.get_db_connection()
    # The ledgers stay, without the person in them.
    assert conn.execute('SELECT COUNT(*) FROM ai_traces WHERE user_id IS NULL').fetchone()[0] == 1
    # Somebody else's data is untouched.
    assert conn.execute('SELECT COUNT(*) FROM workout_sessions WHERE user_id = ?', (alice,)).fetchone()[0] == 1
    assert conn.execute('SELECT COUNT(*) FROM exercise_sets').fetchone()[0] == 1
    assert conn.execute('SELECT COUNT(*) FROM ai_messages').fetchone()[0] == 1
    # The lease was released and a second run is a no-op.
    assert conn.execute("SELECT COUNT(*) FROM job_leases WHERE name = 'account_purge'").fetchone()[0] == 0
    conn.close()
    assert account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                               now=now + timedelta(days=31)) == []


def test_the_purge_never_touches_a_restored_or_suspended_account(client, app_module, admin_client):
    import account_api
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _delete(client)
    assert admin_client.post(f'/api/admin/users/{bob}/restore').get_json()['success'] is True
    # now suspended instead
    assert admin_client.post(f'/api/admin/users/{bob}/toggle-active').get_json()['is_active'] is False

    purged = account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                                 now=datetime.now(timezone.utc) + timedelta(days=60))

    assert purged == []
    assert _user(app_module, bob)['username'] == 'bob'


def test_the_purge_waits_for_another_workers_lease(client, app_module):
    import account_api
    _two_accounts(client)
    _delete(client)
    conn = app_module.get_db_connection()
    conn.execute("INSERT INTO job_leases (name, holder, expires_at) "
                 "VALUES ('account_purge', 'someone-else', datetime('now', '+5 minutes'))")
    conn.commit()
    conn.close()

    result = account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                                 now=datetime.now(timezone.utc) + timedelta(days=31))

    assert result is None
    assert _user(app_module, _uid(app_module, 'bob'))['username'] == 'bob'


def test_admin_delete_still_removes_everything_through_the_shared_path(client, app_module, admin_client):
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _fill(app_module, bob)

    assert admin_client.delete(f'/api/admin/users/{bob}').status_code == 200
    assert _rows_left(app_module, bob) == {}


def test_every_table_is_classified(app_module):
    """A new table must be the person's (user_id or a listed child) or listed as shared.

    Otherwise deletion would leave it behind and the export would leave it out,
    silently. If this fails, add the table to account_data.CHILD_TABLES or
    SHARED_TABLES.
    """
    import account_data
    conn = app_module.get_db_connection()
    try:
        assert account_data.unclassified_tables(conn) == []
    finally:
        conn.close()


@pytest.mark.parametrize('table', ['exercise_sets', 'ai_messages', 'goal_habits'])
def test_child_tables_are_known(app_module, table):
    import account_data
    assert table in {name for name, _ in account_data.CHILD_TABLES}


def test_reactivating_with_the_admin_toggle_cancels_the_deletion(client, app_module, admin_client):
    """The plain on/off switch is a restore too, so a later suspension can't be purged."""
    import account_api
    _two_accounts(client)
    bob = _uid(app_module, 'bob')
    _delete(client)
    admin_client.post(f'/api/admin/users/{bob}/toggle-active')   # on: cancels the deletion
    assert _user(app_module, bob)['deletion_requested_at'] is None
    assert _user(app_module, bob)['purge_after'] is None
    admin_client.post(f'/api/admin/users/{bob}/toggle-active')   # off: an ordinary suspension

    purged = account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                                 now=datetime.now(timezone.utc) + timedelta(days=60))

    assert purged == []
    assert _user(app_module, bob)['username'] == 'bob'


def test_sign_up_takes_the_device_time_zone(client, app_module):
    response = client.post('/register', json={'username': 'carol', 'password': 'password123',
                                              'email': 'carol@example.com',
                                              'time_zone': 'Asia/Kolkata'})
    assert response.status_code in (200, 201)
    assert _user(app_module, _uid(app_module, 'carol'))['time_zone'] == 'Asia/Kolkata'
