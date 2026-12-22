"""The admin center (admin/): its own app, its own accounts, three locks.

docs/admin/ADMIN-CENTER.md is the design. These tests hold its promises:
TOTP as RFC 6238 says, sign-in that gives nothing away, sessions that end,
step-up for dangerous actions, the device and host checks, the audit log,
CSRF, the CLI that is the only way to make an admin, and the separation from
the main app (which serves no admin route at all).
"""
import re
from datetime import timedelta

import pytest
from flask.testing import FlaskClient

from admin import auth
from conftest import (ADMIN_DEVICE, ADMIN_PASSWORD, admin_code, assert_admin_only, fresh_admin_client, make_admin, register,
                      register_quietly)

OTHER_DEVICE = 'cd' * 32
OPEN_ENDPOINTS = {'/api/admin/auth/session', '/api/admin/auth/login', '/api/admin/auth/logout'}


# --- helpers ----------------------------------------------------------------------

def _db(app_module):
    return app_module.get_db_connection()


def _sql(app_module, sql, params=()):
    conn = _db(app_module)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _one(app_module, sql, params=()):
    conn = _db(app_module)
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _forget_codes(app_module, username='boss'):
    """Let the next sign-in use the current step again (each step is single-use)."""
    _sql(app_module, 'UPDATE admins SET totp_last_counter = 0 WHERE username = ?', (username,))


def _login(client, secret, username='boss', password=ADMIN_PASSWORD, offset=0):
    return client.post('/api/admin/auth/login', json={
        'username': username, 'password': password, 'code': admin_code(secret, offset)})


def _ago(minutes):
    return auth.stamp(auth.now() - timedelta(minutes=minutes))


def _signed_out(response):
    return response.status_code == 401 and response.get_json()['error'] == 'signed_out'


def _uid(app_module, username):
    return _one(app_module, 'SELECT id FROM users WHERE username = ?', (username,))['id']


def _wrong_code(secret):
    """A six-digit code that no step within the drift window accepts."""
    live = {admin_code(secret, offset) for offset in (-1, 0, 1)}
    return next(code for code in ('000000', '111111', '222222', '333333') if code not in live)


@pytest.fixture()
def device_check(monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_DEVICE_CHECK', '1')


def _on_device(client, fingerprint):
    client.environ_base['HTTP_X_CLIENT_CERT_FINGERPRINT'] = fingerprint
    return client


# --- TOTP ---------------------------------------------------------------------------

def test_totp_matches_the_rfc_6238_test_vector():
    # RFC 6238 appendix B, SHA1, T=59s: 94287082 at 8 digits, so 287082 at 6.
    assert auth.totp_code('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ', 59 // auth.TOTP_STEP) == '287082'


def _admin_row(app_module, username='boss'):
    return _one(app_module, 'SELECT * FROM admins WHERE username = ?', (username,))


@pytest.mark.parametrize('drift, accepted', [(-2, False), (-1, True), (0, True), (1, True), (2, False)])
def test_one_step_of_drift_either_way_and_no_more(app_module, drift, accepted):
    _, secret = make_admin(app_module)
    now = 1_800_000_000
    step = now // auth.TOTP_STEP
    conn = _db(app_module)
    try:
        ok = auth.verify_totp(conn, _admin_row(app_module), auth.totp_code(secret, step + drift), at=now)
    finally:
        conn.close()
    assert ok is accepted


def test_a_code_cannot_be_used_twice_nor_an_older_one_after_it(app_module):
    _, secret = make_admin(app_module)
    now = 1_800_000_000
    step = now // auth.TOTP_STEP
    conn = _db(app_module)
    try:
        assert auth.verify_totp(conn, _admin_row(app_module), auth.totp_code(secret, step), at=now)
        conn.commit()
        assert not auth.verify_totp(conn, _admin_row(app_module), auth.totp_code(secret, step), at=now)
        assert not auth.verify_totp(conn, _admin_row(app_module), auth.totp_code(secret, step - 1), at=now)
        assert auth.verify_totp(conn, _admin_row(app_module), auth.totp_code(secret, step + 1), at=now)
    finally:
        conn.close()


def test_replaying_the_sign_in_code_is_refused(app_module):
    _, secret = make_admin(app_module)
    assert _login(fresh_admin_client(), secret).status_code == 200
    assert _login(fresh_admin_client(), secret).status_code == 401


def test_the_totp_secret_is_stored_encrypted(app_module):
    _, secret = make_admin(app_module)
    stored = _admin_row(app_module)['totp_secret']
    assert stored != secret and secret not in stored
    assert auth.unseal(stored) == secret


# --- signing in ---------------------------------------------------------------------

def test_signing_in_returns_the_session_and_sets_an_httponly_strict_cookie(app_module):
    _, secret = make_admin(app_module)
    client = fresh_admin_client()

    response = _login(client, secret)

    assert response.status_code == 200
    body = response.get_json()
    assert body['signed_in'] is True and body['admin']['username'] == 'boss'
    assert body['device']['fingerprint_tail'] == ADMIN_DEVICE[-8:]
    cookie = next(h for h in response.headers.getlist('Set-Cookie') if h.startswith('nl_admin='))
    assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie
    assert client.get('/api/admin/auth/session').get_json()['signed_in'] is True
    # Only a hash of the token is kept.
    token = client.get_cookie('nl_admin').value
    assert _one(app_module, 'SELECT COUNT(*) FROM admin_sessions WHERE token_hash = ?', (token,))[0] == 0


def test_a_wrong_password_and_a_wrong_code_read_the_same(app_module):
    _, secret = make_admin(app_module)

    bad_password = _login(fresh_admin_client(), secret, password='not the password at all')
    bad_code = fresh_admin_client().post('/api/admin/auth/login', json={
        'username': 'boss', 'password': ADMIN_PASSWORD, 'code': _wrong_code(secret)})

    assert bad_password.status_code == bad_code.status_code == 401
    assert bad_password.get_json() == bad_code.get_json()


def test_an_unknown_username_burns_a_hash_and_reads_the_same(app_module, monkeypatch):
    import security
    _, secret = make_admin(app_module)
    burned = []
    real = security.burn_password_check
    monkeypatch.setattr(security, 'burn_password_check', lambda password: burned.append(password) or real(password))

    unknown = _login(fresh_admin_client(), secret, username='nobody')
    wrong = _login(fresh_admin_client(), secret, password='not the password at all')

    assert burned == [ADMIN_PASSWORD]
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.get_json() == wrong.get_json()


def test_five_failures_shut_the_door_on_that_username(app_module):
    _, secret = make_admin(app_module)
    for _ in range(auth.MAX_FAILURES_PER_USERNAME):
        assert _login(fresh_admin_client(), secret, password='guess guess guess').status_code == 401

    # Even the right password and code are refused for the rest of the window.
    response = _login(fresh_admin_client(), secret)

    assert response.status_code == 429
    body = response.get_json()
    assert body['error'] == 'rate_limited'
    assert 0 < body['retry_after'] <= auth.LOCKOUT_WINDOW_MINUTES * 60


def test_a_disabled_admin_cannot_sign_in(app_module):
    _, secret = make_admin(app_module)
    _sql(app_module, "UPDATE admins SET disabled_at = CURRENT_TIMESTAMP")
    assert _login(fresh_admin_client(), secret).status_code == 401


# --- sessions -------------------------------------------------------------------------

def test_an_idle_session_ends_after_fifteen_minutes(app_module, admin_client):
    assert admin_client.get('/api/admin/users').status_code == 200
    _sql(app_module, 'UPDATE admin_sessions SET last_seen_at = ?', (_ago(auth.IDLE_MINUTES + 1),))

    assert _signed_out(admin_client.get('/api/admin/users'))
    assert admin_client.get('/api/admin/auth/session').get_json() == {'signed_in': False}


def test_a_session_ends_at_its_absolute_limit_however_busy(app_module, admin_client):
    _sql(app_module, 'UPDATE admin_sessions SET expires_at = ?', (_ago(1),))
    assert _signed_out(admin_client.get('/api/admin/users'))


def test_signing_out_revokes_the_session_on_the_server(app_module, admin_client):
    token = admin_client.get_cookie('nl_admin').value

    assert admin_client.post('/api/admin/auth/logout').status_code == 200

    assert _one(app_module, 'SELECT revoked_at FROM admin_sessions')['revoked_at']
    # Replaying the old cookie gets nowhere.
    admin_client.set_cookie('nl_admin', token)
    assert _signed_out(admin_client.get('/api/admin/users'))


def test_a_session_can_be_revoked_from_the_security_zone(app_module, admin_client):
    other = fresh_admin_client()
    assert _login(other, admin_client.secret, offset=1).status_code == 200

    sessions = admin_client.get('/api/admin/security/sessions').get_json()['sessions']
    assert len(sessions) == 2 and sum(s['current'] for s in sessions) == 1
    target = next(s for s in sessions if not s['current'])

    assert admin_client.post(f"/api/admin/security/sessions/{target['id']}/revoke").status_code == 200
    assert _signed_out(other.get('/api/admin/users'))
    assert admin_client.get('/api/admin/users').status_code == 200
    assert admin_client.post(f"/api/admin/security/sessions/{target['id']}/revoke").status_code == 404


# --- step-up --------------------------------------------------------------------------

def test_dangerous_actions_need_a_fresh_code(client, app_module, admin_client):
    register(client, username='victim')
    victim = _uid(app_module, 'victim')
    _sql(app_module, 'UPDATE admin_sessions SET stepped_up_until = ?', (_ago(1),))

    refused = admin_client.delete(f'/api/admin/users/{victim}')
    assert refused.status_code == 428 and refused.get_json()['error'] == 'confirm_required'
    assert _one(app_module, 'SELECT COUNT(*) FROM users WHERE id = ?', (victim,))[0] == 1

    wrong = admin_client.post('/api/admin/auth/confirm', json={'code': _wrong_code(admin_client.secret)})
    assert wrong.status_code == 400
    # The step used to sign in is spent; the next one confirms.
    confirmed = admin_client.post('/api/admin/auth/confirm', json={'code': admin_code(admin_client.secret, 1)})
    assert confirmed.status_code == 200 and confirmed.get_json()['stepped_up_until']

    assert admin_client.delete(f'/api/admin/users/{victim}').status_code == 200
    assert _one(app_module, 'SELECT COUNT(*) FROM users WHERE id = ?', (victim,))[0] == 0


def test_suspending_needs_a_fresh_code_but_reactivating_does_not(client, app_module, admin_client):
    register(client, username='bob')
    bob = _uid(app_module, 'bob')
    _sql(app_module, 'UPDATE admin_sessions SET stepped_up_until = ?', (_ago(1),))

    assert admin_client.post(f'/api/admin/users/{bob}/toggle-active').status_code == 428
    _sql(app_module, 'UPDATE users SET is_active = 0 WHERE id = ?', (bob,))
    assert admin_client.post(f'/api/admin/users/{bob}/toggle-active').get_json()['is_active'] is True


@pytest.mark.parametrize('method, path, body', [
    ('post', '/api/admin/users/{user}/reset-password', {'new_password': 'a-long-new-password'}),
    ('post', '/api/admin/email/news/send', {'subject': 's', 'body': 'b', 'confirm_count': 0}),
    ('delete', '/api/admin/survey/core/{core}', None),
    ('post', '/api/admin/security/connections/1/revoke', None),
])
def test_each_dangerous_route_asks_for_a_code(client, app_module, admin_client, method, path, body):
    register(client, username='bob')
    core = _one(app_module, 'SELECT id FROM habits WHERE is_core = 1 AND archived = 0 LIMIT 1')['id']
    _sql(app_module, 'UPDATE admin_sessions SET stepped_up_until = ?', (_ago(1),))

    response = getattr(admin_client, method)(path.format(user=_uid(app_module, 'bob'), core=core), json=body)

    assert response.status_code == 428


# --- the device -----------------------------------------------------------------------

def test_without_a_device_certificate_nothing_is_served(app_module, device_check):
    client = fresh_admin_client()
    for path in ('/api/admin/auth/session', '/', '/api/admin/users'):
        response = client.get(path)
        assert response.status_code == 403 and response.get_json()['error'] == 'device_required', path
    response = client.post('/api/admin/auth/login', json={'username': 'boss'})
    assert response.status_code == 403 and response.get_json()['error'] == 'device_required'


def test_the_health_check_needs_no_device(app_module, device_check):
    response = fresh_admin_client().get('/healthz')
    assert response.status_code == 200 and response.get_json()['service'] == 'admin'


def test_another_certificate_is_refused_at_sign_in_and_recorded(app_module, device_check):
    _, secret = make_admin(app_module)
    client = _on_device(fresh_admin_client(), OTHER_DEVICE)

    response = _login(client, secret)

    assert response.status_code == 403 and response.get_json()['error'] == 'device_required'
    attempt = _one(app_module, 'SELECT * FROM admin_login_attempts')
    assert (attempt['username'], attempt['reason']) == ('boss', 'device')
    assert _one(app_module, 'SELECT COUNT(*) FROM admin_sessions')[0] == 0


def test_the_enrolled_certificate_signs_in_in_any_hex_spelling(app_module, device_check):
    _, secret = make_admin(app_module)
    spelled = ':'.join(ADMIN_DEVICE[i:i + 2] for i in range(0, 64, 2)).upper()
    client = _on_device(fresh_admin_client(), spelled)

    assert _login(client, secret).status_code == 200
    assert client.get('/api/admin/users').status_code == 200


def test_a_session_is_bound_to_the_device_it_began_on(app_module, device_check):
    _, secret = make_admin(app_module)
    client = _on_device(fresh_admin_client(), ADMIN_DEVICE)
    assert _login(client, secret).status_code == 200

    _on_device(client, OTHER_DEVICE)
    assert _signed_out(client.get('/api/admin/users'))
    _on_device(client, ADMIN_DEVICE)
    assert client.get('/api/admin/users').status_code == 200


def test_re_enrolling_another_device_ends_the_old_devices_sessions(app_module, device_check):
    _, secret = make_admin(app_module)
    old = _on_device(fresh_admin_client(), ADMIN_DEVICE)
    assert _login(old, secret).status_code == 200

    _sql(app_module, 'UPDATE admins SET device_fingerprint = ?', (OTHER_DEVICE,))

    assert _signed_out(old.get('/api/admin/users'))
    # Carrying the old cookie to the new device does not help either.
    _on_device(old, OTHER_DEVICE)
    assert _signed_out(old.get('/api/admin/users'))
    new = _on_device(fresh_admin_client(), OTHER_DEVICE)
    assert _login(new, secret, offset=1).status_code == 200


# --- the host -------------------------------------------------------------------------

def test_only_the_admin_host_is_served(app_module, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_HOST', 'admin.example.test')
    client = fresh_admin_client()

    assert client.get('/healthz').status_code == 404
    assert client.get('/api/admin/auth/session').status_code == 404
    assert client.get('/healthz', base_url='https://admin.example.test').status_code == 200
    assert client.get('/api/admin/auth/session', base_url='https://admin.example.test').status_code == 200


# --- the audit log ----------------------------------------------------------------------

def test_every_write_is_audited_with_secrets_redacted(client, app_module, admin_client):
    register(client, username='bob')
    bob = _uid(app_module, 'bob')
    assert admin_client.post('/api/admin/invite-codes', json={'label': 'for a friend'}).status_code == 201
    assert admin_client.post(f'/api/admin/users/{bob}/reset-password',
                             json={'new_password': 'a-long-new-password'}).status_code == 200
    assert admin_client.post('/api/admin/auth/confirm',
                             json={'code': admin_code(admin_client.secret, 1)}).status_code == 200
    fresh_admin_client().post('/api/admin/auth/login', json={
        'username': 'boss', 'password': 'not the password at all', 'code': '123456'})

    entries = admin_client.get('/api/admin/security/audit').get_json()['entries']
    by_action = {}
    for entry in entries:
        by_action.setdefault(entry['action'], []).append(entry)

    [invite] = by_action['admin_create_invite_code']
    assert invite['admin'] == 'boss' and invite['outcome'] == 'ok'
    assert invite['detail'] == {'label': 'for a friend'}
    [reset] = by_action['admin_set_password']
    assert reset['detail'] == {'new_password': '[redacted]'}
    assert (reset['target_type'], reset['target_id']) == ('user', str(bob))
    [confirm] = by_action['confirm']
    assert confirm['detail'] == {'code': '[redacted]'}
    logins = by_action['login']
    assert [e['outcome'] for e in logins] == ['refused 401', 'ok']  # newest first
    assert logins[0]['detail'] == {'username': 'boss'}
    raw = str(entries)
    assert 'a-long-new-password' not in raw and 'not the password at all' not in raw


def test_reads_are_not_audited(app_module, admin_client):
    before = _one(app_module, 'SELECT COUNT(*) FROM admin_audit')[0]
    admin_client.get('/api/admin/users')
    admin_client.get('/api/admin/stats')
    assert _one(app_module, 'SELECT COUNT(*) FROM admin_audit')[0] == before


# --- CSRF -------------------------------------------------------------------------------

def _raw_admin_client():
    from admin.server import app as admin_app
    admin_app.test_client_class = FlaskClient
    try:
        return admin_app.test_client()
    finally:
        from conftest import CsrfClient
        admin_app.test_client_class = CsrfClient


def test_a_write_without_the_csrf_header_is_refused(app_module, admin_client):
    raw = _raw_admin_client()
    raw.get('/api/admin/auth/session')  # has the csrf cookie, sends no header
    response = raw.post('/api/admin/auth/login', json={'username': 'boss'})
    assert response.status_code == 403 and response.get_json()['error'] == 'csrf_failed'

    # Signed in, still refused.
    raw.set_cookie('nl_admin', admin_client.get_cookie('nl_admin').value)
    assert raw.get('/api/admin/users').status_code == 200
    response = raw.post('/api/admin/invite-codes', json={'label': 'forged'})
    assert response.status_code == 403 and response.get_json()['error'] == 'csrf_failed'
    assert _one(app_module, 'SELECT COUNT(*) FROM invite_codes')[0] == 0


# --- the CLI ------------------------------------------------------------------------------

def _cli(*argv):
    from admin import cli
    cli.main(list(argv))


def _printed_secret(capsys):
    out = capsys.readouterr().out
    return re.search(r'Secret: ([A-Z2-7]+)', out).group(1), out


def test_the_cli_creates_an_admin_who_can_then_sign_in(app_module, monkeypatch, capsys):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_PASSWORD', ADMIN_PASSWORD)

    _cli('create', '--username', 'ops', '--email', 'ops@example.com', '--device', ADMIN_DEVICE,
         '--label', 'Desk')
    secret, out = _printed_secret(capsys)

    assert 'otpauth://totp/' in out and ADMIN_DEVICE[-8:] in out
    row = _admin_row(app_module, 'ops')
    assert row['totp_secret'] != secret and row['password_hash'] != ADMIN_PASSWORD
    assert (row['email'], row['device_fingerprint'], row['device_label']) == ('ops@example.com', ADMIN_DEVICE, 'Desk')
    assert _login(fresh_admin_client(), secret, username='ops').status_code == 200

    _cli('list')
    listing = capsys.readouterr().out
    assert 'ops' in listing and 'enabled' in listing

    with pytest.raises(SystemExit):
        _cli('create', '--username', 'ops', '--email', 'x@example.com', '--device', ADMIN_DEVICE)


@pytest.mark.parametrize('fingerprint', ['not-a-fingerprint', 'ab' * 31, 'zz' * 32])
def test_the_cli_refuses_a_bad_fingerprint(app_module, monkeypatch, fingerprint):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_PASSWORD', ADMIN_PASSWORD)
    with pytest.raises(SystemExit):
        _cli('create', '--username', 'ops', '--email', 'ops@example.com', '--device', fingerprint)
    make_admin(app_module)
    with pytest.raises(SystemExit):
        _cli('enroll-device', '--username', 'boss', '--device', fingerprint)
    assert _admin_row(app_module)['device_fingerprint'] == ADMIN_DEVICE


def test_the_cli_refuses_a_short_password(app_module, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_PASSWORD', 'short')
    with pytest.raises(SystemExit):
        _cli('create', '--username', 'ops', '--email', 'ops@example.com', '--device', ADMIN_DEVICE)
    assert _admin_row(app_module, 'ops') is None


def test_the_cli_enrolls_a_new_device_and_ends_sessions(app_module, admin_client, capsys, device_check):
    _cli('enroll-device', '--username', 'boss', '--device', OTHER_DEVICE.upper())

    assert _admin_row(app_module)['device_fingerprint'] == OTHER_DEVICE
    assert _one(app_module, 'SELECT COUNT(*) FROM admin_sessions WHERE revoked_at IS NULL')[0] == 0
    assert _login(_on_device(fresh_admin_client(), ADMIN_DEVICE), admin_client.secret, offset=1).status_code == 403
    assert _login(_on_device(fresh_admin_client(), OTHER_DEVICE), admin_client.secret, offset=1).status_code == 200


def test_the_cli_resets_the_authenticator(app_module, admin_client, capsys):
    old = admin_client.secret

    _cli('reset-totp', '--username', 'boss')
    secret, _ = _printed_secret(capsys)

    assert secret != old
    assert _signed_out(admin_client.get('/api/admin/users'))
    assert _login(fresh_admin_client(), old, offset=1).status_code == 401
    assert _login(fresh_admin_client(), secret).status_code == 200


def test_the_cli_changes_the_password(app_module, admin_client, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_ADMIN_PASSWORD', 'an entirely new passphrase')

    _cli('set-password', '--username', 'boss')

    assert _signed_out(admin_client.get('/api/admin/users'))
    _forget_codes(app_module)
    assert _login(fresh_admin_client(), admin_client.secret).status_code == 401
    _forget_codes(app_module)
    assert _login(fresh_admin_client(), admin_client.secret,
                  password='an entirely new passphrase').status_code == 200


def test_the_cli_disables_and_enables(app_module, admin_client):
    _cli('disable', '--username', 'boss')

    assert _signed_out(admin_client.get('/api/admin/users'))
    _forget_codes(app_module)
    assert _login(fresh_admin_client(), admin_client.secret).status_code == 401

    _cli('enable', '--username', 'boss')
    _forget_codes(app_module)
    assert _login(fresh_admin_client(), admin_client.secret).status_code == 200


def test_the_cli_names_an_unknown_admin(app_module):
    with pytest.raises(SystemExit):
        _cli('disable', '--username', 'ghost')


# --- isolation --------------------------------------------------------------------------

def test_the_main_app_serves_no_admin_route(app_module):
    rules = [rule.rule for rule in app_module.app.url_map.iter_rules()]
    assert [r for r in rules if r.startswith('/api/admin') or r == '/admin' or r.startswith('/admin/')] == []


def _sample_url(rule):
    return re.sub(r'<(?:(\w+)(?:\([^)]*\))?:)?(\w+)>',
                  lambda m: '1' if m.group(1) == 'int' else 'x', rule)


def test_every_admin_route_needs_a_session(app_module):
    from admin.server import app as admin_app
    checked = 0
    for rule in admin_app.url_map.iter_rules():
        if not rule.rule.startswith('/api/admin') or rule.rule in OPEN_ENDPOINTS:
            continue
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
            response = fresh_admin_client().open(_sample_url(rule.rule), method=method, json={})
            assert _signed_out(response), (method, rule.rule, response.status_code)
            checked += 1
    assert checked >= 30


def test_admin_tables_are_not_user_tables(app_module):
    conn = _db(app_module)
    try:
        users = {row['name'] for row in conn.execute('PRAGMA table_info(users)')}
        admins = {row['name'] for row in conn.execute('PRAGMA table_info(admins)')}
    finally:
        conn.close()
    assert 'is_admin' not in users
    assert {'username', 'password_hash', 'totp_secret', 'device_fingerprint', 'email'} <= admins


# --- people -------------------------------------------------------------------------------

def _connect_app(app_module, user_id):
    conn = _db(app_module)
    conn.execute("INSERT INTO oauth_clients (client_id, name, redirect_uris) VALUES ('c1', 'Claude', '[]')")
    grant = conn.execute(
        "INSERT INTO oauth_grants (user_id, client_id, app, scope, session_version) "
        "VALUES (?, 'c1', 'claude', 'read write', 0)", (user_id,)).lastrowid
    conn.commit()
    conn.close()
    return grant


def test_a_persons_detail(client, app_module, admin_client):
    register(client, username='bob')
    bob = _uid(app_module, 'bob')
    _connect_app(app_module, bob)

    detail = admin_client.get(f'/api/admin/users/{bob}').get_json()

    assert set(detail) == {'user', 'email', 'deletion', 'connections', 'failed_sign_ins_24h', 'counts'}
    assert detail['user']['username'] == 'bob' and detail['user']['is_active'] is True
    assert 'is_admin' not in detail['user'] and 'password_hash' not in detail['user']
    assert detail['email']['address'] == 'bob@example.com' and 'preferences' in detail['email']
    assert detail['deletion'] is None
    assert [c['client_name'] for c in detail['connections']] == ['claude']
    assert set(detail['counts']) == {'activities', 'logged_days', 'workouts', 'meals'}
    assert admin_client.get('/api/admin/users/9999').status_code == 404


def test_send_reset_emails_the_confirmed_address(client, app_module, admin_client):
    register_quietly(client, username='bob')
    bob = _uid(app_module, 'bob')

    unconfirmed = admin_client.post(f'/api/admin/users/{bob}/send-reset')
    assert unconfirmed.status_code == 400
    assert _one(app_module, "SELECT COUNT(*) FROM email_outbox WHERE kind = 'password_reset'")[0] == 0

    _sql(app_module, 'UPDATE users SET email_verified_at = CURRENT_TIMESTAMP WHERE id = ?', (bob,))
    response = admin_client.post(f'/api/admin/users/{bob}/send-reset')

    assert response.status_code == 200 and response.get_json()['success'] is True
    assert 'bob@example.com' not in response.get_json()['to']  # masked
    mail = _one(app_module, "SELECT * FROM email_outbox WHERE kind = 'password_reset'")
    assert mail['to_address'] == 'bob@example.com' and mail['user_id'] == bob


def test_set_password_uses_the_apps_password_rule(client, app_module, admin_client):
    register(client, username='bob')
    bob = _uid(app_module, 'bob')
    assert admin_client.post(f'/api/admin/users/{bob}/reset-password', json={'new_password': 'a'}).status_code == 400


def test_suspending_signs_the_person_out_and_ends_their_connections(client, app_module, admin_client):
    register(client, username='bob')
    bob = _uid(app_module, 'bob')
    grant = _connect_app(app_module, bob)
    assert client.get('/api/current-user').status_code == 200

    assert admin_client.post(f'/api/admin/users/{bob}/toggle-active').get_json()['is_active'] is False

    assert client.get('/api/current-user').status_code == 302
    assert _one(app_module, 'SELECT revoked_at FROM oauth_grants WHERE id = ?', (grant,))['revoked_at']
    assert admin_client.get('/api/admin/security/connections').get_json()['connections'] == []


def test_stats_no_longer_count_admins(client, app_module, admin_client):
    register(client, username='bob')
    accounts = admin_client.get('/api/admin/stats').get_json()['accounts']
    assert 'admins' not in accounts and accounts['total'] == 1


# --- access: who acted --------------------------------------------------------------------

def test_invite_codes_record_the_admin_by_name(app_module, admin_client):
    admin_client.post('/api/admin/invite-codes', json={'label': 'x'})
    [code] = admin_client.get('/api/admin/invite-codes').get_json()
    assert code['created_by'] == 'boss'
    row = _one(app_module, 'SELECT created_by, created_by_name FROM invite_codes')
    assert row['created_by'] == _admin_row(app_module)['id'] and row['created_by_name'] == 'boss'


# --- content: the shared core survey -------------------------------------------------------

def test_core_questions_are_added_edited_and_archived_here(app_module, admin_client):
    before = admin_client.get('/api/admin/survey/core').get_json()
    assert 'yes-no' in before['types']

    added = admin_client.post('/api/admin/survey/core', json={'name': 'Stretched for ten minutes?',
                                                             'type': 'yes-no', 'weight': 2})
    assert added.status_code == 201
    question = added.get_json()
    assert question['is_core'] is True and question['weight'] == 2
    assert admin_client.post('/api/admin/survey/core', json={'name': ''}).status_code == 400

    edited = admin_client.put(f"/api/admin/survey/core/{question['db_id']}", json={'name': 'Stretched?'})
    assert edited.status_code == 200 and edited.get_json()['name'] == 'Stretched?'
    assert edited.get_json()['weight'] == 2

    assert admin_client.delete(f"/api/admin/survey/core/{question['db_id']}").status_code == 200
    listed = admin_client.get('/api/admin/survey/core').get_json()['questions']
    assert question['db_id'] not in [q['db_id'] for q in listed]
    assert len(listed) == len(before['questions'])
    assert _one(app_module, 'SELECT archived FROM habits WHERE id = ?', (question['db_id'],))['archived'] == 1
    # Archived is gone for editing too.
    assert admin_client.put(f"/api/admin/survey/core/{question['db_id']}", json={'name': 'x'}).status_code == 404


def test_a_personal_question_is_not_core_here(client, app_module, admin_client):
    register(client, username='bob')
    personal = client.post('/api/survey/questions', json={'name': 'Mine', 'type': 'yes-no'}).get_json()
    row = _one(app_module, 'SELECT id FROM habits WHERE slug = ?', (personal['id'],))
    assert admin_client.put(f"/api/admin/survey/core/{row['id']}", json={'name': 'x'}).status_code == 404


def test_the_main_app_refuses_core_edits(client, app_module):
    register(client, username='bob')
    response = client.post('/api/survey/questions', json={'name': 'Everyone now', 'type': 'yes-no', 'is_core': True})
    assert response.status_code == 403
    core = _one(app_module, 'SELECT id FROM habits WHERE is_core = 1 AND archived = 0 LIMIT 1')['id']
    assert client.put(f'/api/survey/questions/{core}', json={'name': 'x'}).status_code == 403
    assert client.delete(f'/api/survey/questions/{core}').status_code == 403


# --- migration 043 ----------------------------------------------------------------------

def test_migration_043_schema(app_module):
    conn = _db(app_module)
    try:
        assert 'is_admin' not in {row['name'] for row in conn.execute('PRAGMA table_info(users)')}
        keys = [(row['from'], row['table']) for row in conn.execute('PRAGMA foreign_key_list(invite_codes)')]
        assert ('created_by', 'users') not in keys and ('used_by', 'users') in keys
        created_by = next(row for row in conn.execute('PRAGMA table_info(invite_codes)')
                          if row['name'] == 'created_by')
        assert created_by['notnull'] == 0
        for table, column in (('invite_codes', 'created_by_name'), ('account_requests', 'decided_by_name'),
                              ('email_campaigns', 'created_by_name')):
            assert column in {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE version LIKE '043%'").fetchone()
    finally:
        conn.close()


def test_an_invite_code_with_no_user_behind_it_is_valid(app_module):
    _sql(app_module, "INSERT INTO invite_codes (code, created_by, created_by_name) VALUES ('c', 999, 'boss')")
    conn = _db(app_module)
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        assert conn.execute('PRAGMA foreign_key_check(invite_codes)').fetchall() == []
    finally:
        conn.close()



# --- the Devices zone -----------------------------------------------------------------

def _device_certificate(days=730):
    """A client certificate like scripts/admin_device_cert.py makes, as (der, sha256 hex)."""
    import base64
    import hashlib
    from datetime import datetime, timedelta, timezone

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Neural Log admin device: Test')])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Neural Log Admin CA')])
    start = datetime.now(timezone.utc) - timedelta(minutes=1)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(start)
            .not_valid_after(start + timedelta(days=days))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    der = cert.public_bytes(serialization.Encoding.DER)
    return base64.b64encode(der).decode(), hashlib.sha256(der).hexdigest()


def test_devices_is_the_admin_centers_alone(client):
    assert_admin_only(client, '/api/admin/devices')


def test_devices_lists_the_enrolled_device_and_where_it_was_seen(app_module, admin_client):
    data = admin_client.get('/api/admin/devices').get_json()

    enrolled = data['enrolled'][0]
    assert (enrolled['admin'], enrolled['you'], enrolled['label']) == ('boss', True, 'Test laptop')
    assert enrolled['fingerprint'] == ADMIN_DEVICE and enrolled['active_sessions'] == 1
    assert data['seen'] == []  # the device check is off here, so no fingerprint was recorded
    assert data['refused'] == {'last_30_days': 0, 'recent': []}


def test_devices_shows_the_certificate_the_handshake_used(app_module, device_check):
    der, fingerprint = _device_certificate()
    _, secret = make_admin(app_module, device=fingerprint)
    client = _on_device(fresh_admin_client(), fingerprint)
    client.environ_base['HTTP_X_CLIENT_CERT_DER'] = der
    assert _login(client, secret).status_code == 200

    data = client.get('/api/admin/devices').get_json()

    device = data['this_device']
    assert device['enrolled'] is True and device['fingerprint'] == fingerprint
    certificate = device['certificate']
    assert certificate['subject'] == 'Neural Log admin device: Test'
    assert certificate['issuer'] == 'Neural Log Admin CA'
    assert certificate['key'] == 'EC secp256r1' and certificate['client_auth'] is True
    assert 728 <= certificate['days_left'] <= 730
    seen = data['seen'][0]
    assert (seen['fingerprint'], seen['current'], seen['enrolled_for'], seen['sessions']) == (fingerprint, True, 'boss', 1)


def test_a_certificate_that_is_not_the_fingerprinted_one_is_not_shown(app_module, device_check):
    other_der, _ = _device_certificate()
    _, fingerprint = _device_certificate()
    _, secret = make_admin(app_module, device=fingerprint)
    client = _on_device(fresh_admin_client(), fingerprint)
    client.environ_base['HTTP_X_CLIENT_CERT_DER'] = other_der
    assert _login(client, secret).status_code == 200

    assert client.get('/api/admin/devices').get_json()['this_device']['certificate'] is None
    client.environ_base['HTTP_X_CLIENT_CERT_DER'] = 'not base64 at all!'
    assert client.get('/api/admin/devices').get_json()['this_device']['certificate'] is None


def test_devices_counts_sign_ins_refused_for_the_wrong_device(app_module, device_check):
    _, secret = make_admin(app_module)
    assert _login(_on_device(fresh_admin_client(), OTHER_DEVICE), secret).status_code == 403
    client = _on_device(fresh_admin_client(), ADMIN_DEVICE)
    assert _login(client, secret, offset=1).status_code == 200

    refused = client.get('/api/admin/devices').get_json()['refused']
    assert refused['last_30_days'] == 1 and refused['recent'][0]['username'] == 'boss'


def test_the_cli_records_when_a_device_was_enrolled(app_module, capsys, monkeypatch):
    from admin import cli

    monkeypatch.setenv('NEURAL_LOG_ADMIN_PASSWORD', ADMIN_PASSWORD)
    cli.main(['create', '--username', 'chief', '--email', 'chief@example.com', '--device', ADMIN_DEVICE])
    first = _one(app_module, "SELECT device_enrolled_at FROM admins WHERE username = 'chief'")[0]
    assert first

    cli.main(['enroll-device', '--username', 'chief', '--device', OTHER_DEVICE])
    row = _one(app_module, "SELECT device_fingerprint, device_enrolled_at FROM admins WHERE username = 'chief'")
    assert row['device_fingerprint'] == OTHER_DEVICE and row['device_enrolled_at'] >= first
