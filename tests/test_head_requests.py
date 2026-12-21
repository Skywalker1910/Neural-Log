"""HEAD is a GET without the body, so it must never change anything.

Flask answers HEAD on every route that accepts GET by calling the same view
with request.method == 'HEAD'. A view that asks `request.method == 'GET'` and
treats everything else as a write therefore runs its write for HEAD - and HEAD
skips the CSRF check, like GET. Mail scanners and link checkers send HEAD to
every link, which is how a confirmation link got spent before its owner
clicked it (v2.6.0). These tests pin the fix on each view that branches that
way, and the last one keeps the pattern from coming back.
"""
import re
from pathlib import Path

import mailer
from conftest import register

ROOT = Path(__file__).resolve().parent.parent


def test_head_on_unsubscribe_changes_nothing(app_module, raw_client, client):
    register(client)
    conn = app_module.get_db_connection()
    uid = conn.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()['id']
    conn.close()
    token = mailer.unsubscribe_token(uid, mailer.NEWS)
    assert raw_client.head(f'/email/unsubscribe?t={token}').status_code == 200
    conn = app_module.get_db_connection()
    assert mailer.preferences(conn, uid)['product_news'] is True
    conn.close()


def test_head_on_logout_does_not_sign_out(client):
    register(client)
    assert client.head('/logout').status_code == 200
    assert client.get('/api/email/preferences').status_code == 200


def test_head_on_a_workout_leaves_it_alone(app_module, client):
    register(client)
    created = client.post('/api/workouts', json={'date': '2026-12-01', 'name': 'Legs', 'exercises': []})
    assert created.status_code in (200, 201), created.get_json()
    workout_id = created.get_json().get('id') or created.get_json().get('session', {}).get('id')
    conn = app_module.get_db_connection()
    before = dict(conn.execute('SELECT * FROM workout_sessions WHERE id = ?', (workout_id,)).fetchone())
    conn.close()
    assert client.head(f'/api/workouts/{workout_id}').status_code == 200
    conn = app_module.get_db_connection()
    after = dict(conn.execute('SELECT * FROM workout_sessions WHERE id = ?', (workout_id,)).fetchone())
    conn.close()
    assert after == before


def test_no_view_treats_everything_but_get_as_a_write():
    pattern = re.compile(r"request\.method\s*(==|!=)\s*['\"]GET['\"]")
    offenders = []
    for path in ROOT.glob('*.py'):
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if pattern.search(line):
                offenders.append(f'{path.name}:{number}: {line.strip()}')
    for path in (ROOT / 'assistant').glob('*.py'):
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if pattern.search(line):
                offenders.append(f'assistant/{path.name}:{number}: {line.strip()}')
    assert not offenders, (
        "Compare with request.method in ('GET', 'HEAD'): HEAD runs the same view "
        'and would take the write branch.\n' + '\n'.join(offenders))
