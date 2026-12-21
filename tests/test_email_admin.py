"""The admin center's Email zone: the outbox, product news and the do-not-send list."""
import json

import pytest

import mailer
from conftest import assert_admin_only, register_quietly as register


def _conn(app_module):
    return app_module.get_db_connection()


def _execute(app_module, sql, params=()):
    conn = _conn(app_module)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _id(app_module, username):
    conn = _conn(app_module)
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _confirm(app_module, username, address=None):
    _execute(app_module, 'UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP WHERE username = ?',
             (address or f'{username}@example.com', username))


def _rows(app_module, sql, params=()):
    conn = _conn(app_module)
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


@pytest.fixture
def admin(client, app_module, admin_client):
    """The admin center as `boss` (admins.email boss@example.com), and six
    members: three of them (ann, ben, fay) can receive news."""
    for name in ('fay', 'ann', 'ben', 'cat', 'dan', 'eve'):
        register(client, username=name)
        client.post('/logout')
    for name in ('fay', 'ann', 'ben', 'cat', 'eve'):
        _confirm(app_module, name)
    # dan never confirmed; eve switched news off; cat is suspended.
    conn = _conn(app_module)
    mailer.set_preferences(conn, _id(app_module, 'eve'), product_news=False)
    conn.execute("UPDATE users SET is_active = 0 WHERE username = 'cat'")
    conn.commit()
    conn.close()
    return admin_client


DRAFT = {'subject': 'Neural Log 2.6: email arrives',
         'body': 'Hello **everyone**.\n\n- Sunday letter by email\n- [Read more](https://example.com/notes)\n\n<script>x</script>'}


def test_every_route_is_admin_center_only(client, app_module):
    register(client, username='first')
    client.post('/logout')
    register(client, username='member')
    for method, path in [('get', '/api/admin/email/outbox'), ('post', '/api/admin/email/news/preview'),
                         ('post', '/api/admin/email/news/test'), ('get', '/api/admin/email/news/recipients'),
                         ('post', '/api/admin/email/news/send'), ('get', '/api/admin/email/campaigns'),
                         ('get', '/api/admin/email/suppressions'), ('post', '/api/admin/email/suppressions'),
                         ('delete', '/api/admin/email/suppressions?address=a@b.co')]:
        assert_admin_only(client, path, method.upper())
    client.post('/logout')
    assert_admin_only(client, '/api/admin/email/outbox')


def test_preview_renders_the_real_template_safely(admin):
    response = admin.post('/api/admin/email/news/preview', json=DRAFT)
    assert response.status_code == 200
    data = response.get_json()
    assert data['subject'] == DRAFT['subject']
    assert data['from'] == 'Neural Log News <news@neurallog.adityamore.dev>'
    assert '<strong>everyone</strong>' in data['html']
    assert '<a href="https://example.com/notes"' in data['html']
    assert '<script>x</script>' not in data['html'] and '&lt;script&gt;' in data['html']
    assert 'Unsubscribe' in data['html']
    assert '**everyone**' in data['text'] and '<script>x</script>' in data['text']


@pytest.mark.parametrize('draft, message', [
    ({'subject': '', 'body': 'x'}, 'subject'),
    ({'subject': 'x' * 121, 'body': 'x'}, '120'),
    ({'subject': 'ok', 'body': '   '}, 'update'),
    ({'subject': 'ok', 'body': 'x' * 20_001}, '20,000'),
    ({'subject': 'ok'}, 'both'),
])
def test_drafts_are_checked(admin, draft, message):
    response = admin.post('/api/admin/email/news/preview', json=draft)
    assert response.status_code == 400
    assert message in response.get_json()['message']


def test_a_subject_cannot_inject_headers(admin):
    response = admin.post('/api/admin/email/news/preview',
                          json={'subject': 'Hi\r\nBcc: everyone@example.com', 'body': 'x'})
    # Whitespace, including line breaks, is folded to single spaces.
    assert response.get_json()['subject'] == 'Hi Bcc: everyone@example.com'
    response = admin.post('/api/admin/email/news/preview', json={'subject': 'Hi\x00there', 'body': 'x'})
    assert response.status_code == 400


def test_a_test_goes_only_to_the_admins_own_address(admin, app_module):
    response = admin.post('/api/admin/email/news/test', json=DRAFT)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['to'] == 'boss@example.com'
    assert _rows(app_module, "SELECT * FROM email_outbox WHERE kind = 'news'") == []
    rows = _rows(app_module, "SELECT * FROM email_outbox WHERE kind = 'news_test'")
    assert len(rows) == 1 and rows[0]['campaign_id'] is None and rows[0]['user_id'] is None
    assert rows[0]['subject'] == '[Test] ' + DRAFT['subject']
    assert _rows(app_module, 'SELECT * FROM email_campaigns') == []
    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 1
    [msg] = mailer.SENT
    assert msg['To'] == 'boss@example.com' and msg['From'].startswith('Neural Log News')
    # No account behind the address, so nothing to unsubscribe from.
    assert msg['List-Unsubscribe'] is None


def test_a_test_needs_the_admin_to_have_a_sendable_address(admin, app_module):
    _execute(app_module, "UPDATE admins SET email = NULL WHERE username = 'boss'")
    response = admin.post('/api/admin/email/news/test', json=DRAFT)
    assert response.status_code == 409 and 'no email address' in response.get_json()['message']

    _execute(app_module, "UPDATE admins SET email = 'boss@example.com' WHERE username = 'boss'")
    admin.post('/api/admin/email/suppressions', json={'address': 'boss@example.com'})
    response = admin.post('/api/admin/email/news/test', json=DRAFT)
    assert response.status_code == 409 and 'do-not-send' in response.get_json()['message']
    assert _rows(app_module, 'SELECT * FROM email_outbox') == []


def test_sending_needs_the_current_count(admin, app_module):
    # fay, ann, ben: dan unconfirmed, eve opted out, cat suspended. Admins are not recipients.
    assert admin.get('/api/admin/email/news/recipients').get_json() == {'count': 3}
    stale = admin.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': 4})
    assert stale.status_code == 409 and stale.get_json()['count'] == 3
    assert admin.post('/api/admin/email/news/send', json=DRAFT).status_code == 400
    assert admin.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': True}).status_code == 400
    assert _rows(app_module, 'SELECT * FROM email_outbox') == []

    # Someone confirms meanwhile: the admin's number is stale again.
    _confirm(app_module, 'dan')
    assert admin.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': 3}).get_json()['count'] == 4

    # A suppressed address is not counted (and would not be queued).
    admin.post('/api/admin/email/suppressions', json={'address': 'DAN@example.com'})
    assert admin.get('/api/admin/email/news/recipients').get_json() == {'count': 3}

    response = admin.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': 3})
    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body['queued'] == 3
    rows = _rows(app_module, "SELECT to_address, campaign_id, headers_json FROM email_outbox WHERE kind = 'news' "
                             'ORDER BY to_address')
    assert [row['to_address'] for row in rows] == ['ann@example.com', 'ben@example.com', 'fay@example.com']
    assert {row['campaign_id'] for row in rows} == {body['campaign_id']}
    for row in rows:
        headers = json.loads(row['headers_json'])
        assert headers['List-Unsubscribe'].startswith('<http') and '/email/unsubscribe?t=' in headers['List-Unsubscribe']
        assert headers['List-Unsubscribe-Post'] == 'List-Unsubscribe=One-Click'

    # A double click is refused.
    again = admin.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': 3})
    assert again.status_code == 409 and again.get_json()['campaign_id'] == body['campaign_id']

    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 3
    [campaign] = admin.get('/api/admin/email/campaigns').get_json()['campaigns']
    assert campaign['subject'] == DRAFT['subject'] and campaign['recipients'] == 3
    assert campaign['created_by'] == 'boss' and campaign['sent_at']
    assert campaign['counts'] == {'queued': 0, 'sent': 3, 'failed': 0, 'suppressed': 0}


def test_synthetic_accounts_never_get_news(admin, app_module):
    _execute(app_module, "UPDATE users SET is_synthetic = 1 WHERE username = 'ann'")
    assert admin.get('/api/admin/email/news/recipients').get_json() == {'count': 2}


def test_nobody_to_send_to(client, app_module, admin_client):
    register(client, username='solo')  # never confirmed an address
    response = admin_client.post('/api/admin/email/news/send', json={**DRAFT, 'confirm_count': 0})
    assert response.status_code == 409 and response.get_json()['count'] == 0


def test_the_outbox_summary(admin, app_module):
    admin.post('/api/admin/email/news/test', json=DRAFT)
    data = admin.get('/api/admin/email/outbox').get_json()
    assert data['backend'] == 'memory'
    assert data['counts'] == {'queued': 1}
    assert data['domain'] == 'neurallog.adityamore.dev'
    assert data['senders']['letter'] == 'Neural Log Letter <letter@neurallog.adityamore.dev>'
    [recent] = data['recent']
    assert recent['kind'] == 'news_test' and 'html_body' not in recent and 'text_body' not in recent


def test_the_suppression_list(admin, app_module):
    assert admin.get('/api/admin/email/suppressions').get_json() == {'suppressions': []}
    assert admin.post('/api/admin/email/suppressions', json={'address': 'not an address'}).status_code == 400
    added = admin.post('/api/admin/email/suppressions', json={'address': ' Ann@Example.com '})
    assert added.get_json() == {'success': True, 'address': 'ann@example.com'}
    [row] = admin.get('/api/admin/email/suppressions').get_json()['suppressions']
    assert row['address'] == 'ann@example.com' and row['reason'] == 'admin'

    conn = _conn(app_module)
    assert mailer.is_suppressed(conn, 'ann@example.com')
    conn.close()

    assert admin.delete('/api/admin/email/suppressions?address=ANN@example.com').status_code == 200
    assert admin.get('/api/admin/email/suppressions').get_json() == {'suppressions': []}
    assert admin.delete('/api/admin/email/suppressions?address=ann@example.com').status_code == 404
    assert admin.delete('/api/admin/email/suppressions').status_code == 400
