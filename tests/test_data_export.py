""""Download my data": the ZIP, what is in it, and what must never be."""
import io
import json
import zipfile

from conftest import login, register

NON_LATIN = 'Ğünaydın — 今日はいい日 🏋️ Привет'


def _uid(app_module, username):
    conn = app_module.get_db_connection()
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _seed(app_module, user_id, marker):
    """Rows in many of the person's tables, each carrying `marker` where text fits."""
    conn = app_module.get_db_connection()
    q = conn.execute
    q("INSERT INTO activities (user_id, date, activity_name, notes) VALUES (?, '2026-12-01', 'Daily Checklist', ?)", (user_id, marker))
    q("INSERT INTO daily_log (user_id, date, completion_pct, notes) VALUES (?, '2026-12-01', 80, ?)", (user_id, marker))
    q("INSERT INTO daily_log (user_id, date, completion_pct) VALUES (?, '2026-12-02', 90)", (user_id,))
    q("INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) VALUES (?, '2026-12-01', 10, 0, 10)", (user_id,))
    q("INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) VALUES (?, '2026-12-02', 20, 0, 20)", (user_id,))
    sid = q("INSERT INTO workout_sessions (user_id, date, name, notes) VALUES (?, '2026-12-01', 'Push', ?)", (user_id, marker)).lastrowid
    ex = q('SELECT id FROM exercises WHERE user_id IS NULL LIMIT 1').fetchone()[0]
    q('INSERT INTO exercise_sets (session_id, exercise_id, position, weight, reps) VALUES (?, ?, 1, 60, 5)', (sid, ex))
    food = q('SELECT id FROM foods WHERE user_id IS NULL LIMIT 1').fetchone()[0]
    q("INSERT INTO food_entries (user_id, date, meal, food_id, grams) VALUES (?, '2026-12-01', 'lunch', ?, 150)", (user_id, food))
    q("INSERT INTO foods (user_id, slug, name, category, source, kcal_per_100g) VALUES (?, ?, ?, 'other', 'custom', 100)", (user_id, f'own-{user_id}', marker))
    q("INSERT INTO sleep_entries (user_id, date, duration_minutes, notes) VALUES (?, '2026-12-01', 420, ?)", (user_id, marker))
    q("INSERT INTO lifestyle_days (user_id, date, steps, journal) VALUES (?, '2026-12-01', 8000, ?)", (user_id, marker))
    q("INSERT INTO goals (user_id, title) VALUES (?, ?)", (user_id, marker))
    q("INSERT INTO tasks (user_id, title) VALUES (?, ?)", (user_id, marker))
    cid = q("INSERT INTO ai_conversations (user_id, kind) VALUES (?, 'chat')", (user_id,)).lastrowid
    q("INSERT INTO ai_messages (conversation_id, role, content) VALUES (?, 'user', ?)", (cid, marker + ' </script><b>x</b>'))
    q("INSERT INTO ai_memories (user_id, kind, text, fingerprint) VALUES (?, 'fact', ?, ?)", (user_id, marker, f'fp-{user_id}'))
    q("INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, user_agent) VALUES (?, ?, 'P256SECRET', 'AUTHSECRET', 'phone')", (user_id, f'https://push.example.invalid/ENDPOINT{user_id}'))
    q("INSERT INTO oauth_clients (client_id, name, redirect_uris) VALUES (?, 'Claude', '[]')", (f'client-{user_id}',))
    grant = q("INSERT INTO oauth_grants (user_id, client_id, app, scope, session_version) VALUES (?, ?, 'claude', 'read', 0)", (user_id, f'client-{user_id}')).lastrowid
    q("INSERT INTO oauth_tokens (token_hash, grant_id, user_id, kind, expires_at) VALUES ('TOKENHASH' || ?, ?, ?, 'access', datetime('now', '+1 hour'))", (user_id, grant, user_id))
    conn.commit()
    conn.close()


def _setup(client, app_module):
    register(client, username='alice')
    client.post('/logout')
    register(client, username='bob')
    _seed(app_module, _uid(app_module, 'alice'), 'ALICE-PRIVATE')
    _seed(app_module, _uid(app_module, 'bob'), 'Bob ' + NON_LATIN)


def _export(client):
    response = client.get('/api/account/export')
    assert response.status_code == 200, response.get_data(as_text=True)[:300]
    assert response.mimetype == 'application/zip'
    return response, zipfile.ZipFile(io.BytesIO(response.data))


def test_export_needs_a_signed_in_account(client):
    assert client.get('/api/account/export').status_code == 401


def test_the_archive_has_every_file(client, app_module):
    _setup(client, app_module)

    response, zf = _export(client)

    names = set(zf.namelist())
    assert {'README.txt', 'report.html', 'report.pdf', 'data.json'} <= names
    assert 'csv/workout_sessions.csv' in names and 'csv/ai_messages.csv' in names
    assert 'attachment' in response.headers['Content-Disposition']
    assert 'neural-log-bob-' in response.headers['Content-Disposition']
    assert zf.read('report.pdf').startswith(b'%PDF')


def test_every_user_table_with_rows_is_in_the_export(client, app_module):
    import account_data
    _setup(client, app_module)
    bob = _uid(app_module, 'bob')

    _, zf = _export(client)
    data = json.loads(zf.read('data.json'))

    conn = app_module.get_db_connection()
    expected = set()
    for table in account_data.user_tables(conn):
        if table in account_data.EXPORT_SKIPS:
            continue
        if conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id = ?', (bob,)).fetchone()[0]:
            expected.add(table)
    conn.close()
    expected |= {'users', 'exercise_sets', 'ai_messages'}
    assert expected <= set(data['tables']), expected - set(data['tables'])
    for table in expected:
        assert f'csv/{table}.csv' in zf.namelist()


def test_no_secrets_in_any_file(client, app_module):
    _setup(client, app_module)

    _, zf = _export(client)

    for name in zf.namelist():
        blob = zf.read(name)
        for secret in (b'pbkdf2', b'scrypt', b'TOKENHASH', b'P256SECRET', b'AUTHSECRET', b'ENDPOINT'):
            assert secret not in blob, f'{secret!r} leaked into {name}'
    data = json.loads(zf.read('data.json'))
    assert 'password_hash' not in data['tables']['users'][0]
    assert 'session_version' not in data['tables']['users'][0]
    assert 'oauth_tokens' not in data['tables'] and 'oauth_codes' not in data['tables']
    assert set(data['tables']['push_subscriptions'][0]) >= {'user_agent'}
    assert 'endpoint' not in data['tables']['push_subscriptions'][0]


def test_no_other_users_rows_and_no_shared_catalogue(client, app_module):
    _setup(client, app_module)
    alice = _uid(app_module, 'alice')

    _, zf = _export(client)

    for name in zf.namelist():
        assert b'ALICE-PRIVATE' not in zf.read(name), f'another account leaked into {name}'
    data = json.loads(zf.read('data.json'))
    assert [u['username'] for u in data['tables']['users']] == ['bob']
    for table, rows in data['tables'].items():
        for row in rows:
            assert row.get('user_id') in (None, _uid(app_module, 'bob')), table
            assert row.get('user_id') != alice
    # Only bob's own custom food, not the shared library.
    assert len(data['tables']['foods']) == 1
    assert 'exercises' not in data['tables']


def test_the_html_report_is_self_contained_and_handles_any_text(client, app_module):
    _setup(client, app_module)

    _, zf = _export(client)
    html = zf.read('report.html').decode('utf-8')

    assert 'Neural Log' in html and 'data:image/png;base64,' in html
    assert '#e5484d' in html and '@media print' in html
    for outside in ('http://', 'https://', '//cdn', 'src="http'):
        # The only URL allowed is the SVG namespace string the chart code uses.
        assert html.replace('http://www.w3.org/2000/svg', '').count(outside) == 0, outside
    # User text cannot close the data element.
    assert html.count('</script>') == 2
    assert '\\u003c/script\\u003e' in html
    assert '今日はいい日' in html


def test_the_pdf_survives_non_latin_text(app_module):
    import data_export
    tables = {'users': {'columns': ['id', 'username', 'created_at'], 'rows': [(1, NON_LATIN, '2026-01-01')]},
              'goals': {'columns': ['id', 'title', 'created_at'], 'rows': [(1, NON_LATIN, '2026-02-01')]}}
    summary = {'username': NON_LATIN, 'member_since': '2026-01-01', 'level': 3, 'total_xp': 1234,
               'current_streak': 2, 'longest_streak': 9, 'logged_days': 40, 'achievements': 5,
               'rows': 2, 'tables': 2, 'purge_after': '2027-01-19 10:00:00'}

    pdf = data_export.render_pdf(summary, tables, data_export._sections(tables), '2026-12-20 10:00 UTC')

    assert pdf.startswith(b'%PDF') and len(pdf) > 2000
    assert data_export.pdf_text('Ğü — 今') == 'Gü - ?'
    assert data_export.pdf_text(None) == ''


def test_export_is_rate_limited(client, app_module):
    _setup(client, app_module)

    _export(client)
    again = client.get('/api/account/export')

    assert again.status_code == 429
    assert int(again.headers['Retry-After']) > 0
    assert again.get_json()['error'] == 'rate_limited'


def test_export_works_from_the_recovery_page(client, app_module):
    _setup(client, app_module)
    client.post('/api/account/delete', json={'password': 'password123', 'confirm': 'bob'})
    assert client.get('/api/account/export').status_code == 401  # signed out
    login(client, username='bob')  # lands on recovery

    _, zf = _export(client)
    data = json.loads(zf.read('data.json'))

    assert data['summary']['purge_after']
    assert data['tables']['users'][0]['deletion_requested_at']


def test_the_export_writes_nothing_under_the_app_directory(client, app_module, tmp_path):
    import os
    _setup(client, app_module)
    before = set(os.listdir(tmp_path))

    _export(client)

    assert set(os.listdir(tmp_path)) == before
