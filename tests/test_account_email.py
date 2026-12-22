"""The account's email: sign-up, confirming, changing it, and resetting a password (account_email.py)."""
import re
from datetime import timedelta

import pytest

import account_email
import mailer
from conftest import login, register
from test_mcp import connect, rpc


# --- helpers --------------------------------------------------------------------------

def _db(app_module):
    return app_module.get_db_connection()


def _user(app_module, username='alice'):
    conn = _db(app_module)
    try:
        return dict(conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone())
    finally:
        conn.close()


def _outbox(app_module, kind=None):
    conn = _db(app_module)
    try:
        sql = 'SELECT * FROM email_outbox' + (' WHERE kind = ?' if kind else '') + ' ORDER BY id'
        return [dict(row) for row in conn.execute(sql, (kind,) if kind else ())]
    finally:
        conn.close()


def _link(app_module, kind, path):
    """The raw token from the newest `kind` email's link to `path`."""
    body = _outbox(app_module, kind)[-1]['text_body']
    match = re.search(re.escape(path) + r'\?t=([A-Za-z0-9_\-]+)', body)
    assert match, body
    return match.group(1)


def _sql(app_module, sql, params=()):
    conn = _db(app_module)
    conn.execute(sql, params)
    conn.commit()
    conn.close()


def _age_requests(app_module, seconds):
    """Pretend the throttle's rows were written `seconds` ago."""
    _sql(app_module, "UPDATE email_requests SET created_at = datetime(created_at, ?)", (f'-{seconds} seconds',))


def _confirm(client, app_module):
    token = _link(app_module, 'confirm_email', '/email/confirm')
    return client.post('/email/confirm', data={'t': token})


def _signed_up_and_confirmed(client, app_module, username='alice'):
    register(client, username)
    assert _confirm(client, app_module).status_code == 200
    return _user(app_module, username)


def _forgot(client, identifier):
    return client.post('/api/password/forgot', json={'identifier': identifier})


# --- sign-up --------------------------------------------------------------------------

def test_sign_up_needs_an_email(client):
    for email in (None, '', 'not-an-address', 'a@b'):
        body = {'username': 'alice', 'password': 'password123'}
        if email is not None:
            body['email'] = email
        response = client.post('/register', json=body)
        assert response.status_code == 400, email
        assert 'email' in response.get_json()['message']


def test_sign_up_stores_the_address_unconfirmed_and_queues_a_link(client, app_module):
    assert register(client, email='  Alice@Example.COM ').status_code == 201
    user = _user(app_module)
    assert user['email'] == 'alice@example.com'
    assert user['email_verified_at'] is None

    [queued] = _outbox(app_module)
    assert queued['kind'] == 'confirm_email' and queued['to_address'] == 'alice@example.com'
    assert '/email/confirm?t=' in queued['text_body']
    conn = _db(app_module)
    token = conn.execute("SELECT * FROM email_tokens WHERE purpose = 'confirm'").fetchone()
    conn.close()
    assert token['email'] == 'alice@example.com'
    # The link lasts a day.
    assert token['expires_at'] > (mailer.now_utc() + timedelta(hours=23)).strftime('%Y-%m-%d %H:%M:%S')


def test_a_refused_sign_up_queues_nothing(client, app_module):
    register(client)
    assert register(client, email='other@example.com').status_code == 400  # username taken
    assert len(_outbox(app_module)) == 1


def test_an_account_from_before_email_still_signs_in(client, app_module):
    register(client)
    _sql(app_module, "UPDATE users SET email = '' WHERE username = 'alice'")
    client.post('/logout')
    assert login(client).get_json()['success']
    assert client.get('/api/email/preferences').get_json()['email'] == ''


def test_the_sign_up_form_asks_for_the_email(client):
    html = client.get('/login').get_data(as_text=True)
    assert '(optional)' not in html
    assert re.search(r'id="register-email"[^>]*required', html)
    assert 'link to confirm it' in html
    assert 'Forgot password?' in html


# --- confirming -----------------------------------------------------------------------

def test_opening_the_link_does_not_spend_it(client, app_module):
    register(client)
    token = _link(app_module, 'confirm_email', '/email/confirm')
    for _ in range(3):  # a scanner, a preview, the person
        page = client.get(f'/email/confirm?t={token}')
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert 'Confirm my email' in html and 'name="csrf_token"' in html
    assert _user(app_module)['email_verified_at'] is None

    done = client.post('/email/confirm', data={'t': token})
    assert done.status_code == 200
    assert 'Your email is confirmed' in done.get_data(as_text=True)
    assert _user(app_module)['email_verified_at'] is not None


def test_confirming_needs_no_session(client, app_module):
    register(client)
    client.post('/logout')
    assert _confirm(client, app_module).status_code == 200
    assert _user(app_module)['email_verified_at']


def test_the_confirm_button_needs_the_csrf_token(raw_client, app_module):
    raw_client.get('/login')
    raw_client.post('/register', json={'username': 'alice', 'password': 'password123',
                                       'email': 'alice@example.com'},
                    headers={'X-CSRF-Token': raw_client.get_cookie('csrf_token').value})
    token = _link(app_module, 'confirm_email', '/email/confirm')
    assert raw_client.post('/email/confirm', data={'t': token}).status_code == 403
    page = raw_client.get(f'/email/confirm?t={token}').get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    assert raw_client.post('/email/confirm', data={'t': token, 'csrf_token': csrf}).status_code == 200


def test_a_used_link_says_already_confirmed_and_an_unknown_one_is_refused(client, app_module):
    register(client)
    token = _link(app_module, 'confirm_email', '/email/confirm')
    assert client.post('/email/confirm', data={'t': token}).status_code == 200
    # Opened again after it did its job (a second click, another device): that
    # is good news, not an error.
    for again in (client.get(f'/email/confirm?t={token}'), client.post('/email/confirm', data={'t': token})):
        assert again.status_code == 200 and 'Already confirmed' in again.get_data(as_text=True)
    assert client.get('/email/confirm?t=nonsense').status_code == 400
    assert client.get('/email/confirm').status_code == 400


def test_a_used_link_for_an_address_since_replaced_is_refused(client, app_module):
    register(client)
    token = _link(app_module, 'confirm_email', '/email/confirm')
    client.post('/email/confirm', data={'t': token})
    _sql(app_module, "UPDATE users SET email = 'new@example.com', email_verified_at = NULL")
    again = client.get(f'/email/confirm?t={token}')
    assert again.status_code == 400 and "doesn't work" in again.get_data(as_text=True)


def test_a_head_request_never_spends_the_link(client, app_module):
    # Mail scanners and link checkers send HEAD to every link in an email. In
    # v2.6.0 HEAD fell through to the confirm step and spent the link, so the
    # person's own click then said it did not work.
    register(client)
    token = _link(app_module, 'confirm_email', '/email/confirm')
    assert client.head(f'/email/confirm?t={token}').status_code == 200
    assert _user(app_module)['email_verified_at'] is None
    assert _outbox(app_module, 'welcome') == []
    page = client.get(f'/email/confirm?t={token}')
    assert page.status_code == 200 and 'Confirm my email' in page.get_data(as_text=True)
    assert client.post('/email/confirm', data={'t': token}).status_code == 200
    assert _user(app_module)['email_verified_at']


def test_an_expired_link_is_refused(client, app_module):
    register(client)
    token = _link(app_module, 'confirm_email', '/email/confirm')
    _sql(app_module, "UPDATE email_tokens SET expires_at = '2000-01-01 00:00:00'")
    assert client.get(f'/email/confirm?t={token}').status_code == 400
    assert client.post('/email/confirm', data={'t': token}).status_code == 400
    assert _user(app_module)['email_verified_at'] is None


def test_welcome_is_queued_once_on_the_first_confirmation(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    [welcome] = _outbox(app_module, 'welcome')
    assert welcome['to_address'] == 'alice@example.com'
    assert welcome['sender'] == 'hello'
    assert 'Welcome to Neural Log, alice' == welcome['subject']

    # A new address, confirmed later, does not welcome anybody twice.
    client.post('/api/account/email', json={'email': 'new@example.com', 'password': 'password123'})
    assert _confirm(client, app_module).status_code == 200
    assert _user(app_module)['email'] == 'new@example.com'
    assert len(_outbox(app_module, 'welcome')) == 1


def test_the_welcome_and_confirm_emails_send(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 2
    subjects = [msg['Subject'] for msg in mailer.SENT]
    assert subjects == ['Confirm your email for Neural Log', 'Welcome to Neural Log, alice']
    assert all('hello@' in msg['From'] for msg in mailer.SENT)


def test_a_confirmed_address_belongs_to_one_account(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    client.post('/logout')
    register(client, 'bob', email='ALICE@example.com')  # allowed: unconfirmed proves nothing
    token = _link(app_module, 'confirm_email', '/email/confirm')
    page = client.get(f'/email/confirm?t={token}')
    assert page.status_code == 409
    assert 'another account' in page.get_data(as_text=True)
    assert client.post('/email/confirm', data={'t': token}).status_code == 409
    assert _user(app_module, 'bob')['email_verified_at'] is None


def test_the_database_refuses_a_second_confirmed_owner(app_module, client):
    import sqlite3
    _signed_up_and_confirmed(client, app_module)
    register(client, 'bob')
    with pytest.raises(sqlite3.IntegrityError):
        _sql(app_module, "UPDATE users SET email = 'Alice@Example.com', email_verified_at = CURRENT_TIMESTAMP "
                         "WHERE username = 'bob'")


def test_a_link_for_an_address_since_changed_is_stale(client, app_module):
    register(client)
    old = _link(app_module, 'confirm_email', '/email/confirm')
    _sql(app_module, "UPDATE users SET email = 'other@example.com'")
    page = client.get(f'/email/confirm?t={old}')
    assert page.status_code == 400 and 'old address' in page.get_data(as_text=True)


# --- changing the address and resending -----------------------------------------------

def test_changing_the_address_needs_the_password(client, app_module):
    register(client)
    wrong = client.post('/api/account/email', json={'email': 'new@example.com', 'password': 'nope'})
    assert wrong.status_code == 400 and 'password' in wrong.get_json()['message']
    missing = client.post('/api/account/email', json={'email': 'new@example.com'})
    assert missing.status_code == 400
    bad = client.post('/api/account/email', json={'email': 'nope', 'password': 'password123'})
    assert bad.status_code == 400
    assert _user(app_module)['email'] == 'alice@example.com'


def test_a_wrong_password_counts_toward_the_sign_in_lockout(client, app_module):
    register(client)
    conn = _db(app_module)
    count = lambda: conn.execute("SELECT COUNT(*) FROM login_attempts WHERE username = 'alice'").fetchone()[0]
    before = count()
    client.post('/api/account/email', json={'email': 'new@example.com', 'password': 'nope'})
    assert count() == before + 1
    conn.close()


def test_changing_a_confirmed_address(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    response = client.post('/api/account/email', json={'email': 'New@Example.com', 'password': 'password123'})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['confirmed'] is False

    user = _user(app_module)
    assert user['email'] == 'new@example.com' and user['email_verified_at'] is None
    confirm = _outbox(app_module, 'confirm_email')[-1]
    assert confirm['to_address'] == 'new@example.com'
    [notice] = _outbox(app_module, 'email_changed')
    assert notice['to_address'] == 'alice@example.com'
    assert 'n•••@example.com' in notice['text_body']
    assert 'new@example.com' not in notice['text_body']

    prefs = client.get('/api/email/preferences').get_json()
    assert prefs['email'] == 'new@example.com' and prefs['confirmed'] is False


def test_changing_an_unconfirmed_address_tells_nobody_else(client, app_module):
    register(client)
    assert client.post('/api/account/email',
                       json={'email': 'new@example.com', 'password': 'password123'}).status_code == 200
    assert _outbox(app_module, 'email_changed') == []
    # The first link is dead now.
    first = re.search(r't=([\w\-]+)', _outbox(app_module, 'confirm_email')[0]['text_body']).group(1)
    assert client.get(f'/email/confirm?t={first}').status_code == 400


def test_changing_to_the_same_or_a_taken_address_is_refused(client, app_module):
    _signed_up_and_confirmed(client, app_module, 'bob')
    client.post('/logout')
    _signed_up_and_confirmed(client, app_module)
    same = client.post('/api/account/email', json={'email': 'ALICE@example.com', 'password': 'password123'})
    assert same.status_code == 400 and 'already' in same.get_json()['message']
    taken = client.post('/api/account/email', json={'email': 'bob@example.com', 'password': 'password123'})
    assert taken.status_code == 409


def test_resend_is_rate_limited(client, app_module):
    register(client)
    # Sign-up just sent one.
    first = client.post('/api/account/email/resend')
    assert first.status_code == 429 and first.headers['Retry-After']
    _age_requests(app_module, 61)
    assert client.post('/api/account/email/resend').status_code == 200
    assert len(_outbox(app_module, 'confirm_email')) == 2

    for _ in range(account_email.CONFIRM_PER_DAY - 2):
        _age_requests(app_module, 61)
        assert client.post('/api/account/email/resend').status_code == 200
    _age_requests(app_module, 61)
    capped = client.post('/api/account/email/resend')
    assert capped.status_code == 429 and 'tomorrow' in capped.get_json()['message']


def test_resend_when_confirmed_or_without_an_address(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    assert client.post('/api/account/email/resend').status_code == 400
    _sql(app_module, "UPDATE users SET email = '', email_verified_at = NULL")
    assert client.post('/api/account/email/resend').status_code == 400


def test_resend_to_a_suppressed_address_says_so(client, app_module):
    register(client)
    conn = _db(app_module)
    mailer.suppress(conn, 'alice@example.com', 'bounce')
    conn.commit()
    conn.close()
    _age_requests(app_module, 61)
    response = client.post('/api/account/email/resend')
    assert response.status_code == 400 and 'bounced' in response.get_json()['message']


def test_email_endpoints_need_a_session(client):
    assert client.post('/api/account/email', json={}).status_code == 302
    assert client.post('/api/account/email/resend').status_code == 302


# --- forgot password ------------------------------------------------------------------

def test_forgot_answers_the_same_whatever_matched(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    register(client, 'unconfirmed')
    answers = {identifier: _forgot(client, identifier) for identifier in
               ('alice', 'ALICE@example.com', 'nobody', 'nobody@example.com', 'unconfirmed')}
    assert {r.status_code for r in answers.values()} == {200}
    assert len({r.get_data() for r in answers.values()}) == 1

    resets = _outbox(app_module, 'password_reset')
    assert [r['to_address'] for r in resets] == ['alice@example.com', 'alice@example.com']
    assert resets[0]['sender'] == 'security'


def test_forgot_by_unconfirmed_email_sends_nothing(client, app_module):
    register(client)
    _forgot(client, 'alice@example.com')
    _forgot(client, 'alice')
    assert _outbox(app_module, 'password_reset') == []


def test_forgot_needs_an_identifier(client):
    assert client.post('/api/password/forgot', json={}).status_code == 400


def test_forgot_is_rate_limited_per_address(client, app_module):
    for n in range(account_email.FORGOT_PER_IP):
        assert _forgot(client, f'nobody{n}').status_code == 200
    blocked = _forgot(client, 'nobody')
    assert blocked.status_code == 429 and blocked.headers['Retry-After']
    # Someone else, elsewhere, is not affected.
    other = client.post('/api/password/forgot', json={'identifier': 'x'},
                        environ_base={'REMOTE_ADDR': '10.9.9.9'})
    assert other.status_code == 200


def test_forgot_is_rate_limited_per_account_silently(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    for n in range(account_email.FORGOT_PER_ACCOUNT + 2):
        response = client.post('/api/password/forgot', json={'identifier': 'alice'},
                               environ_base={'REMOTE_ADDR': f'10.0.0.{n}'})
        assert response.status_code == 200
    assert len(_outbox(app_module, 'password_reset')) == account_email.FORGOT_PER_ACCOUNT


def test_no_caller_address_is_stored(client, app_module):
    _forgot(client, 'nobody')
    conn = _db(app_module)
    rows = [dict(r) for r in conn.execute('SELECT * FROM email_requests')]
    conn.close()
    assert rows and all('127.0.0.1' not in str(row.values()) for row in rows)
    assert len(rows[0]['ip_hash']) == 64


def test_a_suspended_account_gets_no_reset(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    _sql(app_module, "UPDATE users SET is_active = 0")
    _forgot(client, 'alice')
    assert _outbox(app_module, 'password_reset') == []


# --- reset ----------------------------------------------------------------------------

def _reset_token(client, app_module):
    _forgot(client, 'alice')
    return _link(app_module, 'password_reset', '/reset-password')


def test_the_reset_page_shows_a_form_for_a_live_link(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    for _ in range(2):  # looking does not spend it
        page = client.get(f'/reset-password?t={token}')
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert 'id="new-password"' in html and 'id="confirm-password"' in html
    assert client.get('/reset-password?t=wrong').status_code == 400
    assert 'has expired' in client.get('/reset-password?t=wrong').get_data(as_text=True)


def test_resetting_the_password(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    version = _user(app_module)['session_version']
    response = client.post('/api/password/reset', json={'token': token, 'password': 'brand-new-pw'})
    assert response.status_code == 200 and response.get_json()['success']

    assert _user(app_module)['session_version'] == version + 1
    # Not signed in by it; this browser's old session is over too.
    assert client.get('/api/current-user').status_code == 302
    assert not login(client).get_json()['success']
    assert login(client, password='brand-new-pw').get_json()['success']

    [changed] = _outbox(app_module, 'password_changed')
    assert changed['to_address'] == 'alice@example.com' and 'Password reset link' in changed['text_body']
    # Spent.
    again = client.post('/api/password/reset', json={'token': token, 'password': 'another-pw'})
    assert again.status_code == 400 and again.get_json()['error'] == 'expired'
    assert client.get(f'/reset-password?t={token}').status_code == 400


def test_reset_signs_out_other_sessions_and_disconnects_apps(app_module, client):
    _signed_up_and_confirmed(client, app_module)
    tokens, _ = connect(client)
    assert rpc(client, tokens['access_token'], 'ping').status_code == 200
    other = app_module.app.test_client()
    login(other)
    assert other.get('/api/current-user').status_code == 200

    token = _reset_token(app_module.app.test_client(), app_module)
    app_module.app.test_client().post('/api/password/reset', json={'token': token, 'password': 'brand-new-pw'})
    assert other.get('/api/current-user').status_code == 302
    assert rpc(client, tokens['access_token'], 'ping').status_code == 401


def test_reset_validates_the_password_and_keeps_the_link(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    short = client.post('/api/password/reset', json={'token': token, 'password': 'abc'})
    assert short.status_code == 400 and 'at least' in short.get_json()['message']
    assert client.post('/api/password/reset', json={'token': token, 'password': 'long-enough'}).status_code == 200


def test_an_expired_reset_link_is_refused(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    _sql(app_module, "UPDATE email_tokens SET expires_at = '2000-01-01 00:00:00' WHERE purpose = 'reset'")
    assert client.get(f'/reset-password?t={token}').status_code == 400
    response = client.post('/api/password/reset', json={'token': token, 'password': 'brand-new-pw'})
    assert response.status_code == 400
    assert login(client).get_json()['success']


def test_reset_links_last_thirty_minutes(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    _reset_token(client, app_module)
    conn = _db(app_module)
    row = conn.execute("SELECT expires_at FROM email_tokens WHERE purpose = 'reset'").fetchone()
    conn.close()
    assert row['expires_at'] <= (mailer.now_utc() + timedelta(minutes=31)).strftime('%Y-%m-%d %H:%M:%S')


def test_a_new_reset_link_kills_the_old_one(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    first = _reset_token(client, app_module)
    _age_requests(app_module, 61)
    second = _reset_token(client, app_module)
    assert first != second
    assert client.post('/api/password/reset', json={'token': first, 'password': 'brand-new-pw'}).status_code == 400
    assert client.post('/api/password/reset', json={'token': second, 'password': 'brand-new-pw'}).status_code == 200


def test_a_reset_link_dies_when_the_address_changes(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    client.post('/api/account/email', json={'email': 'new@example.com', 'password': 'password123'})
    assert client.post('/api/password/reset', json={'token': token, 'password': 'brand-new-pw'}).status_code == 400


def test_a_confirm_token_cannot_reset_a_password(client, app_module):
    register(client)
    confirm = _link(app_module, 'confirm_email', '/email/confirm')
    assert client.post('/api/password/reset', json={'token': confirm, 'password': 'brand-new-pw'}).status_code == 400


def test_reset_clears_the_sign_in_lockout(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    client.post('/logout')
    for _ in range(12):
        login(client, password='wrong')
    assert login(client).status_code == 429
    token = _reset_token(client, app_module)
    client.post('/api/password/reset', json={'token': token, 'password': 'brand-new-pw'})
    assert login(client, password='brand-new-pw').get_json()['success']


def test_changing_the_password_in_settings_emails_too(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    client.post('/api/user/reset-password', json={'current_password': 'password123', 'new_password': 'brand-new-pw'})
    [changed] = _outbox(app_module, 'password_changed')
    assert 'from Settings' in changed['text_body']
    assert changed['sender'] == 'security'


def test_a_password_change_without_a_confirmed_address_sends_nothing(client, app_module):
    register(client)
    client.post('/api/user/reset-password', json={'current_password': 'password123', 'new_password': 'brand-new-pw'})
    assert _outbox(app_module, 'password_changed') == []


def test_reset_links_are_blanked_once_sent(client, app_module):
    _signed_up_and_confirmed(client, app_module)
    token = _reset_token(client, app_module)
    mailer.run_due(app_module.get_db_connection, sleep=None)
    assert token not in _outbox(app_module, 'password_reset')[-1]['text_body']
    assert any(token in msg.get_body(('plain',)).get_content() for msg in mailer.SENT)


def test_every_template_renders_in_both_forms():
    context = {'username': 'alice', 'app_url': 'https://x.test', 'settings_url': 'https://x.test/s',
               'privacy_url': 'https://x.test/p', 'unsubscribe_url': None, 'help_url': 'https://x.test/h',
               'reset_url': 'https://x.test/r', 'expires_in': '30 minutes', 'requested_at': 'now',
               'changed_at': 'now', 'how': 'from Settings', 'forgot_url': 'https://x.test/f',
               'new_address': 'n•••@x.test', 'confirm_url': 'https://x.test/c'}
    for kind in ('confirm_email', 'welcome', 'password_reset', 'password_changed', 'email_changed'):
        subject, html, text = mailer.render(kind, context)
        assert subject and '<html' in html and 'alice' in text, kind
        assert 'whatever your email settings say' in text, kind
