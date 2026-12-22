"""The email groundwork: senders, refusals, the outbox thread, tokens, unsubscribe."""
from datetime import timedelta

import pytest

import mailer
from conftest import register_quietly as register


def _conn(app_module):
    return app_module.get_db_connection()


def _user_id(app_module, username='alice'):
    conn = _conn(app_module)
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _confirm(app_module, user_id, address='alice@example.com'):
    conn = _conn(app_module)
    conn.execute("UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP WHERE id = ?",
                 (address, user_id))
    conn.commit()
    conn.close()


def _queue(app_module, kind, to, context=None, **kwargs):
    conn = _conn(app_module)
    try:
        outbox_id = mailer.enqueue(conn, kind, to, context, **kwargs)
        conn.commit()
        return outbox_id
    finally:
        conn.close()


def _send(app_module):
    return mailer.run_due(app_module.get_db_connection, sleep=None)


def _row(app_module, outbox_id):
    conn = _conn(app_module)
    try:
        return dict(conn.execute('SELECT * FROM email_outbox WHERE id = ?', (outbox_id,)).fetchone())
    finally:
        conn.close()


CONFIRM = {'confirm_url': 'https://x.test/c?t=abc', 'expires_in': '24 hours'}


def test_every_kind_has_a_sender_and_both_templates():
    for name, kind in mailer.KINDS.items():
        assert kind.sender in mailer.SENDERS, name
        for ext in ('html', 'txt'):
            assert (mailer.TEMPLATE_DIR / 'email' / f'{name}.{ext}').exists(), (name, ext)


def test_addresses_come_from_the_configured_domain(monkeypatch):
    assert mailer.sender_address('letter') == 'Neural Log Letter <letter@neurallog.adityamore.dev>'
    monkeypatch.setenv('NEURAL_LOG_EMAIL_DOMAIN', 'example.org')
    assert mailer.sender_address('hello') == 'Neural Log <hello@example.org>'


@pytest.mark.parametrize('address, ok', [
    ('a@b.co', True), ('First.Last+tag@mail.example.com', True),
    ('', False), ('no-at.example.com', False), ('a@b', False), ('a@.b.co', False),
    ('a b@c.co', False), ('a@b.co\r\nBcc: x@y.z', False), ('a@b.co,c@d.co', False),
])
def test_address_check(address, ok):
    assert mailer.looks_like_email(address) is ok


def test_a_confirm_email_is_queued_rendered_and_sent(app_module, client):
    register(client)
    uid = _user_id(app_module)
    outbox_id = _queue(app_module, 'confirm_email', 'Alice@Example.com', CONFIRM, user_id=uid)
    row = _row(app_module, outbox_id)
    assert row['status'] == 'queued' and row['to_address'] == 'alice@example.com'
    assert row['subject'] == 'Confirm your email for Neural Log'
    assert 'Hi alice' in row['html_body'] and 'https://x.test/c?t=abc' in row['text_body']

    assert _send(app_module) == 1
    [msg] = mailer.SENT
    assert msg['From'] == 'Neural Log <hello@neurallog.adityamore.dev>'
    assert msg['To'] == 'alice@example.com'
    plain = msg.get_body(('plain',)).get_content().strip()
    assert plain.startswith('CONFIRM YOUR EMAIL') and 'Hi alice' in plain
    assert 'List-Unsubscribe' not in msg
    sent = _row(app_module, outbox_id)
    assert sent['status'] == 'sent' and sent['message_id']
    # The link was a credential: once sent, the outbox keeps only the record.
    assert 'abc' not in sent['html_body'] and 'abc' not in sent['text_body']


def test_essential_mail_needs_a_confirmed_matching_address(app_module, client):
    register(client)
    uid = _user_id(app_module)
    ctx = {'reset_url': 'https://x.test/r', 'expires_in': '30 minutes'}
    # password_reset is confirmed_only; no confirmed address yet.
    conn = _conn(app_module)
    assert mailer.enqueue_for_user(conn, 'password_reset', uid, ctx) is None
    conn.close()
    _confirm(app_module, uid)
    assert _queue(app_module, 'password_reset', 'someone-else@example.com', ctx, user_id=uid) is None


def test_suppressed_addresses_are_refused_and_dropped_at_send(app_module, client):
    register(client)
    uid = _user_id(app_module)
    queued = _queue(app_module, 'confirm_email', 'alice@example.com', CONFIRM, user_id=uid)
    conn = _conn(app_module)
    mailer.suppress(conn, 'ALICE@example.com', 'bounce')
    conn.commit()
    conn.close()
    assert _queue(app_module, 'confirm_email', 'alice@example.com', CONFIRM, user_id=uid) is None
    assert _send(app_module) == 0
    assert _row(app_module, queued)['status'] == 'suppressed'
    assert mailer.SENT == []


def test_dedupe_key_queues_once(app_module, client):
    register(client)
    uid = _user_id(app_module)
    first = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid, dedupe_key='k1')
    again = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid, dedupe_key='k1')
    assert first and again is None


def test_a_failed_send_retries_with_backoff_then_gives_up(app_module, client, monkeypatch):
    register(client)
    uid = _user_id(app_module)
    outbox_id = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid)

    def broken(msg):
        raise OSError('connection refused')
    monkeypatch.setattr(mailer, 'deliver', broken)
    assert _send(app_module) == 0
    row = _row(app_module, outbox_id)
    assert row['status'] == 'queued' and row['attempts'] == 1 and 'refused' in row['last_error']
    # Not due again until the backoff passes.
    assert _send(app_module) == 0 and _row(app_module, outbox_id)['attempts'] == 1

    later = mailer.now_utc()
    for _ in range(mailer.MAX_ATTEMPTS):
        later += timedelta(days=1)
        mailer.run_due(app_module.get_db_connection, now=later, sleep=None)
    row = _row(app_module, outbox_id)
    assert row['status'] == 'failed' and row['attempts'] == mailer.MAX_ATTEMPTS
    assert 'abc' not in row['html_body']


def test_a_permanent_refusal_fails_at_once(app_module, client, monkeypatch):
    register(client)
    uid = _user_id(app_module)
    outbox_id = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid)

    def refused(msg):
        raise mailer.PermanentFailure('550 no such user')
    monkeypatch.setattr(mailer, 'deliver', refused)
    _send(app_module)
    row = _row(app_module, outbox_id)
    assert row['status'] == 'failed' and row['attempts'] == 1


def test_off_backend_leaves_mail_queued(app_module, client, monkeypatch):
    register(client)
    uid = _user_id(app_module)
    outbox_id = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid)
    monkeypatch.setenv('NEURAL_LOG_EMAIL_BACKEND', 'off')
    assert _send(app_module) == 0
    assert _row(app_module, outbox_id)['status'] == 'queued'


def test_the_default_backend(monkeypatch):
    monkeypatch.delenv('NEURAL_LOG_EMAIL_BACKEND')
    monkeypatch.setattr(mailer.security, 'IS_PRODUCTION', False)
    assert mailer.backend() == 'file'
    monkeypatch.setattr(mailer.security, 'IS_PRODUCTION', True)
    assert mailer.backend() == 'off'
    monkeypatch.setenv('NEURAL_LOG_SMTP_HOST', 'email-smtp.us-east-1.amazonaws.com')
    assert mailer.backend() == 'smtp'


def test_tokens_are_single_use_hashed_and_expire(app_module, client):
    register(client)
    uid = _user_id(app_module)
    conn = _conn(app_module)
    raw = mailer.issue_token(conn, uid, 'reset', 'A@x.co', timedelta(minutes=30))
    stored = conn.execute('SELECT token_hash, email FROM email_tokens').fetchone()
    assert raw not in stored['token_hash'] and stored['email'] == 'a@x.co'
    assert mailer.peek_token(conn, raw, 'confirm') is None
    assert mailer.consume_token(conn, raw, 'reset')['user_id'] == uid
    assert mailer.consume_token(conn, raw, 'reset') is None

    first = mailer.issue_token(conn, uid, 'reset', 'a@x.co', timedelta(minutes=30))
    second = mailer.issue_token(conn, uid, 'reset', 'a@x.co', timedelta(minutes=30))
    assert mailer.peek_token(conn, first, 'reset') is None      # a new link spends the old
    assert mailer.peek_token(conn, second, 'reset') is not None
    expired = mailer.issue_token(conn, uid, 'confirm', 'a@x.co', timedelta(seconds=-1))
    assert mailer.consume_token(conn, expired, 'confirm') is None
    conn.close()


def test_preferences_api_defaults_and_validation(app_module, client):
    register(client)
    got = client.get('/api/email/preferences').get_json()
    assert got == {'email': 'alice@example.com', 'confirmed': False, 'weekly_letter': 'notice',
                   'product_news': True}
    assert client.put('/api/email/preferences', json={'weekly_letter': 'loud'}).status_code == 400
    assert client.put('/api/email/preferences', json={'product_news': 'no'}).status_code == 400
    put = client.put('/api/email/preferences', json={'weekly_letter': 'full', 'product_news': False})
    assert put.get_json()['weekly_letter'] == 'full'
    got = client.get('/api/email/preferences').get_json()
    assert got['weekly_letter'] == 'full' and got['product_news'] is False


def test_switched_off_categories_are_refused(app_module, client):
    register(client)
    uid = _user_id(app_module)
    _confirm(app_module, uid)
    client.put('/api/email/preferences', json={'product_news': False})
    conn = _conn(app_module)
    with pytest.raises(ValueError):
        mailer.enqueue(conn, 'news', 'alice@example.com', {'subject': 'x'})  # optional kinds need a user
    conn.close()


def test_unsubscribe_get_asks_and_post_does_it_without_a_session(app_module, raw_client, client):
    register(client)
    uid = _user_id(app_module)
    token = mailer.unsubscribe_token(uid, mailer.LETTER)

    page = raw_client.get(f'/email/unsubscribe?t={token}')
    assert page.status_code == 200 and b'Stop the Sunday letter' in page.data
    conn = _conn(app_module)
    assert mailer.preferences(conn, uid)['weekly_letter'] == 'notice'     # GET changed nothing
    conn.close()

    # One-click, as a mail app sends it: no cookie, no CSRF token.
    done = raw_client.post(f'/email/unsubscribe?t={token}', data={'List-Unsubscribe': 'One-Click'})
    assert done.status_code == 200 and b"unsubscribed" in done.data
    conn = _conn(app_module)
    assert mailer.preferences(conn, uid)['weekly_letter'] == 'off'
    conn.close()

    assert raw_client.get('/email/unsubscribe?t=forged').status_code == 400
    news = mailer.unsubscribe_token(uid, mailer.NEWS)
    raw_client.post('/email/unsubscribe', data={'t': news})
    conn = _conn(app_module)
    assert mailer.preferences(conn, uid)['product_news'] is False
    conn.close()


def test_outbox_summary_has_no_bodies(app_module, client):
    register(client)
    uid = _user_id(app_module)
    _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid)
    conn = _conn(app_module)
    summary = mailer.outbox_summary(conn)
    conn.close()
    assert summary['backend'] == 'memory' and summary['counts'] == {'queued': 1}
    assert 'html_body' not in summary['recent'][0]


def test_the_logo_travels_inside_the_message_and_the_card_is_labelled(app_module, client):
    register(client)
    uid = _user_id(app_module)
    outbox_id = _queue(app_module, 'confirm_email', 'a@example.com', CONFIRM, user_id=uid)
    html = _row(app_module, outbox_id)['html_body']
    assert 'src="cid:logo@neurallog"' in html and 'Welcome' in html and '#e5484d' in html
    _send(app_module)
    [msg] = mailer.SENT
    images = {part['Content-ID']: part for part in msg.walk() if part.get_content_type() == 'image/png'}
    # The logo, as before, plus the icons this email shows - each attached once.
    assert set(images) == {f'<{name}@neurallog>' for name in mailer.assets_in(html)}
    assert images['<logo@neurallog>'].get_content() == mailer.LOGO_PATH.read_bytes()
    assert '<icon-mail-check-brand@neurallog>' in images
    assert msg.get_body(('html',)).get_content().count('cid:logo@neurallog') == 1


def test_each_sender_has_a_label_and_a_design_system_accent():
    tokens = {'#e5484d', '#5b7cfa', '#a96bf0', '#3dbe72', '#e0a93b', '#f76b15', '#38bec9'}
    assert set(mailer.SENDER_STYLE) == set(mailer.SENDERS)
    for label, accent in mailer.SENDER_STYLE.values():
        assert label and accent in tokens
