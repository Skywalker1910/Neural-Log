"""security@ tells the account's address when Claude or ChatGPT is connected - once per connection."""
import mailer
from conftest import register_quietly as register
from test_mcp import connect


def _rows(app_module):
    conn = app_module.get_db_connection()
    try:
        return [dict(row) for row in conn.execute(
            "SELECT * FROM email_outbox WHERE kind = 'app_connected' ORDER BY id")]
    finally:
        conn.close()


def _confirm(app_module, username='alice'):
    conn = app_module.get_db_connection()
    conn.execute("UPDATE users SET email = 'alice@example.com', email_verified_at = CURRENT_TIMESTAMP, "
                 "time_zone = 'Europe/London' WHERE username = ?", (username,))
    conn.commit()
    conn.close()


def test_a_new_connection_is_emailed_once(client, app_module):
    register(client)
    _confirm(app_module)
    tokens, client_id = connect(client)
    [row] = _rows(app_module)
    assert row['sender'] == 'security' and row['to_address'] == 'alice@example.com'
    assert row['subject'] == 'Claude can now use your Neural Log'
    assert row['dedupe_key'].startswith('app-connected:')
    assert 'Log and edit for you' in row['text_body'] and 'Read and write' in row['text_body']
    assert 'http://localhost:5000/settings?zone=apps' in row['html_body']
    assert "Didn't connect it?" in row['text_body'] and 'change your password' in row['text_body']
    assert '(GMT)' in row['text_body'] or '(BST)' in row['text_body']
    assert row['headers_json'] == '{}'          # essential: no unsubscribe

    # Refreshing the tokens is not a new connection.
    refreshed = client.post('/oauth/token', data={'grant_type': 'refresh_token', 'client_id': client_id,
                                                  'refresh_token': tokens['refresh_token']})
    assert refreshed.status_code == 200
    assert len(_rows(app_module)) == 1

    # Connecting again is a new connection, and says so.
    connect(client, allow_write=False)
    rows = _rows(app_module)
    assert len(rows) == 2 and 'Read only' in rows[1]['text_body'] and 'It can read, but not write' in rows[1]['text_body']

    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 2
    assert all(msg['From'] == 'Neural Log Security <security@neurallog.adityamore.dev>' for msg in mailer.SENT)


def test_no_confirmed_address_no_email_and_still_connected(client, app_module):
    register(client)
    tokens, _ = connect(client)
    assert tokens['access_token']
    assert _rows(app_module) == []


def test_an_email_failure_never_costs_the_connection(client, app_module, monkeypatch):
    register(client)
    _confirm(app_module)

    def broken(*args, **kwargs):
        raise RuntimeError('no')

    monkeypatch.setattr(mailer, 'enqueue_for_user', broken)
    tokens, _ = connect(client)
    assert tokens['access_token']
    assert _rows(app_module) == []
