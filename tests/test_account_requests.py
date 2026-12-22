"""Requesting an account, the admin's queue, and the account notices by email.

account_requests.py and the update@ notices in account_api.py. Email goes to
the memory backend (conftest._email_in_memory); these tests read the outbox.
"""
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

import account_requests
import mailer
from conftest import assert_admin_only, login, register


# --- helpers ----------------------------------------------------------------------

def _db(app_module):
    return app_module.get_db_connection()


def _uid(app_module, username):
    conn = _db(app_module)
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _confirm(app_module, username, address):
    conn = _db(app_module)
    conn.execute('UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP WHERE username = ?',
                 (address, username))
    conn.commit()
    conn.close()


def _outbox(app_module, kind=None):
    conn = _db(app_module)
    try:
        sql = 'SELECT * FROM email_outbox'
        rows = conn.execute(sql + (' WHERE kind = ?' if kind else '') + ' ORDER BY id',
                            (kind,) if kind else ()).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _requests(app_module):
    conn = _db(app_module)
    try:
        return [dict(row) for row in conn.execute('SELECT * FROM account_requests ORDER BY id')]
    finally:
        conn.close()


def _set(app_module, sql, params=()):
    conn = _db(app_module)
    conn.execute(sql, params)
    conn.commit()
    conn.close()


@pytest.fixture()
def admin(client, app_module, monkeypatch, admin_client):
    """The admin center, signed in as `boss` (boss@example.com).

    alice is an ordinary member with a confirmed address, so an address with an
    account exists; registration is by invite; the main client is signed out.
    """
    register(client, username='alice')
    _confirm(app_module, 'alice', 'alice@example.com')
    # Signing up queued alice's own confirmation link; these tests count what
    # the request flow sends, so start from an empty outbox.
    _set(app_module, 'DELETE FROM email_outbox')
    _set(app_module, 'DELETE FROM email_tokens')
    client.post('/logout')
    monkeypatch.setenv('REGISTRATION_MODE', 'invite')
    monkeypatch.delenv('REGISTRATION_CODE', raising=False)
    return admin_client


def _admin_id(app_module, username='boss'):
    conn = _db(app_module)
    try:
        return conn.execute('SELECT id FROM admins WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _ask(client, name='Dana Scully', email='dana@example.com', note='Friend of Alice', **extra):
    return client.post('/api/account-requests', json={'name': name, 'email': email, 'note': note, **extra})


GENERIC = account_requests.GENERIC_REPLY


# --- the public form ----------------------------------------------------------------

def test_the_sign_in_page_has_a_request_access_tab_in_invite_mode(client, admin):
    html = client.get('/login').get_data(as_text=True)
    assert 'id="tab-request"' in html and '>Request access</button>' in html
    assert 'id="request-form"' in html and 'id="request-name"' in html and 'name="website"' in html
    assert 'No invite yet? Request access' in html and '--tabs: 3' in html
    # The old address opens the tab, so links already shared keep working.
    old = client.get('/request-access')
    assert old.status_code == 302 and old.headers['Location'].endswith('/login#request')


def test_a_request_is_recorded_acknowledged_and_admins_are_told(client, app_module, admin):
    response = _ask(client)
    assert response.status_code == 202
    assert response.get_json() == {'success': True, 'message': GENERIC}

    [row] = _requests(app_module)
    assert (row['name'], row['email'], row['note'], row['status']) == (
        'Dana Scully', 'dana@example.com', 'Friend of Alice', 'pending')
    assert row['ip']

    [ack] = _outbox(app_module, 'request_received')
    assert ack['to_address'] == 'dana@example.com' and ack['sender'] == 'hello'
    # Nothing typed into the form is repeated back to the address it names.
    assert 'Dana' not in ack['text_body'] and 'Friend of Alice' not in ack['html_body']

    # Admins are told at their admins.email, not as users.
    [note] = _outbox(app_module, 'admin_new_request')
    assert note['to_address'] == 'boss@example.com' and note['user_id'] is None
    assert 'Dana Scully' in note['text_body'] and 'Friend of Alice' in note['text_body']
    assert '/#/access' in note['text_body']

    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 2
    froms = {msg['From'] for msg in mailer.SENT}
    assert froms == {'Neural Log <hello@neurallog.adityamore.dev>'}


@pytest.mark.parametrize('change', [
    'UPDATE admins SET email = NULL',
    "UPDATE admins SET email = ''",
    "UPDATE admins SET disabled_at = CURRENT_TIMESTAMP",
])
def test_admins_without_an_address_or_disabled_are_not_emailed(client, app_module, admin, change):
    _set(app_module, change)
    _ask(client)
    assert _outbox(app_module, 'admin_new_request') == []
    assert len(_requests(app_module)) == 1


def test_every_enabled_admin_with_an_address_is_told(client, app_module, admin):
    from conftest import make_admin
    make_admin(app_module, username='deputy', email='deputy@example.com', device='cd' * 32)
    _ask(client)
    assert {n['to_address'] for n in _outbox(app_module, 'admin_new_request')} == {
        'boss@example.com', 'deputy@example.com'}


def test_the_reply_is_the_same_whatever_the_address(client, app_module, admin):
    first = _ask(client)
    again = _ask(client, name='Someone Else')                 # a request is already waiting
    existing = _ask(client, email='ALICE@example.com')          # already has an account
    for response in (first, again, existing):
        assert response.status_code == 202
        assert response.get_json()['message'] == GENERIC
    # One pending row per address; nothing for the account holder.
    assert [r['email'] for r in _requests(app_module)] == ['dana@example.com']
    assert [m['to_address'] for m in _outbox(app_module, 'request_received')] == ['dana@example.com']


def test_the_honeypot_drops_the_request_silently(client, app_module, admin):
    response = _ask(client, website='http://spam.example')
    assert response.status_code == 202 and response.get_json()['message'] == GENERIC
    assert _requests(app_module) == [] and _outbox(app_module) == []


@pytest.mark.parametrize('payload, fragment', [
    ({'name': '', 'email': 'a@b.co'}, 'name'),
    ({'name': 'x' * 81, 'email': 'a@b.co'}, '80'),
    ({'name': '<b>Hi</b>', 'email': 'a@b.co'}, 'name'),
    ({'name': 'Visit http://spam.example', 'email': 'a@b.co'}, 'name'),
    ({'name': 'Dana', 'email': 'not-an-address'}, 'email'),
    ({'name': 'Dana', 'email': 'a@b.co\r\nBcc: x@y.z'}, 'email'),
    ({'name': 'Dana', 'email': 'a@b.co', 'note': 'n' * 501}, '500'),
    ({'name': 'Dana', 'email': 'a@b.co', 'note': 7}, 'note'),
])
def test_inputs_are_checked(client, app_module, admin, payload, fragment):
    response = client.post('/api/account-requests', json=payload)
    assert response.status_code == 400
    assert fragment in response.get_json()['message'].lower()
    assert _requests(app_module) == []


def test_each_ip_may_file_five_a_day(client, app_module, admin):
    for n in range(5):
        assert _ask(client, email=f'p{n}@example.com').status_code == 202
    blocked = _ask(client, email='p5@example.com')
    assert blocked.status_code == 429
    assert blocked.get_json()['error'] == 'rate_limited'
    assert len(_requests(app_module)) == 5
    # Another address (another IP) still gets through.
    other = client.post('/api/account-requests', json={'name': 'Fox', 'email': 'fox@example.com'},
                        headers={'X-Forwarded-For': '203.0.113.9'})
    assert other.status_code == 202
    # A day later the first IP may ask again.
    _set(app_module, "UPDATE account_requests SET created_at = datetime('now', '-25 hours')")
    assert _ask(client, email='p5@example.com').status_code == 202


def test_the_whole_form_has_a_daily_ceiling(client, app_module, admin, monkeypatch):
    monkeypatch.setattr(account_requests, 'REQUESTS_PER_DAY', 3)
    for n in range(3):
        client.post('/api/account-requests', json={'name': 'N', 'email': f'n{n}@example.com'},
                    headers={'X-Forwarded-For': f'198.51.100.{n}'})
    response = client.post('/api/account-requests', json={'name': 'N', 'email': 'n9@example.com'},
                           headers={'X-Forwarded-For': '198.51.100.99'})
    assert response.status_code == 429


def test_an_address_is_acknowledged_at_most_once_a_month(client, app_module, admin):
    _ask(client)
    [row] = _requests(app_module)
    admin.post(f"/api/admin/account-requests/{row['id']}/decline", json={'notify': False})
    # Declined just now: asking again is answered and dropped.
    _ask(client)
    assert len(_requests(app_module)) == 1
    # Thirty-one days on the decline has cooled, the request is taken, but the
    # acknowledgement is not sent again unless the last one is a month old.
    _set(app_module, "UPDATE account_requests SET decided_at = datetime('now', '-31 days')")
    _set(app_module, "UPDATE email_outbox SET created_at = datetime('now', '-29 days')")
    _ask(client)
    assert len(_requests(app_module)) == 2
    assert len(_outbox(app_module, 'request_received')) == 1
    _ask(client, email='dana@example.com')  # pending again: nothing new
    _set(app_module, "DELETE FROM account_requests WHERE status = 'pending'")
    _set(app_module, "UPDATE email_outbox SET created_at = datetime('now', '-31 days')")
    _ask(client)
    assert len(_outbox(app_module, 'request_received')) == 2


def test_closed_mode_pauses_requests(client, app_module, admin, monkeypatch):
    monkeypatch.setenv('REGISTRATION_MODE', 'closed')
    page = client.get('/login').get_data(as_text=True)
    assert 'Requests are paused' in page and 'id="request-name"' not in page
    response = _ask(client)
    assert response.status_code == 403 and response.get_json()['error'] == 'closed'
    assert _requests(app_module) == [] and _outbox(app_module) == []


def test_open_mode_has_no_request_tab(client, app_module, admin, monkeypatch):
    monkeypatch.setenv('REGISTRATION_MODE', 'open')
    page = client.get('/login').get_data(as_text=True)
    assert 'id="tab-request"' not in page and '--tabs: 2' in page
    assert _ask(client).status_code == 409
    assert _requests(app_module) == []


# --- the admin's queue -------------------------------------------------------------

@pytest.mark.parametrize('method, path', [
    ('get', '/api/admin/account-requests'),
    ('post', '/api/admin/account-requests/1/approve'),
    ('post', '/api/admin/account-requests/1/decline'),
    ('post', '/api/admin/invitations'),
])
def test_the_queue_is_admin_center_only(client, app_module, admin, monkeypatch, method, path):
    _ask(client)
    assert_admin_only(client, path, method.upper())
    # A signed-in member of the main app is no closer.
    monkeypatch.setenv('REGISTRATION_MODE', 'open')
    register(client, username='bob')
    assert_admin_only(client, path, method.upper())
    assert [r['status'] for r in _requests(app_module)] == ['pending']


def test_the_list_shows_pending_then_everything(client, app_module, admin):
    _ask(client)
    _ask(client, name='Fox Mulder', email='fox@example.com', note='')
    pending = admin.get('/api/admin/account-requests').get_json()
    assert pending['pending'] == 2 and pending['retention_days'] == 90
    assert {r['email'] for r in pending['requests']} == {'dana@example.com', 'fox@example.com'}
    fox = next(r for r in pending['requests'] if r['email'] == 'fox@example.com')
    assert fox['note'] is None and fox['has_account'] is False and 'ip' not in fox
    admin.post(f"/api/admin/account-requests/{fox['id']}/decline", json={})
    assert [r['email'] for r in admin.get('/api/admin/account-requests').get_json()['requests']] == [
        'dana@example.com']
    everything = admin.get('/api/admin/account-requests?status=all').get_json()['requests']
    assert [r['status'] for r in everything] == ['pending', 'declined']
    assert everything[1]['decided_by'] == 'boss'  # the acting admin, by name


def test_approving_sends_a_working_single_use_invitation(client, app_module, admin):
    _ask(client)
    [row] = _requests(app_module)
    response = admin.post(f"/api/admin/account-requests/{row['id']}/approve")
    assert response.status_code == 200
    body = response.get_json()
    assert body['emailed'] is True and body['code']

    [approved] = _requests(app_module)
    # Recorded against the admin (admins.id, and the name for history).
    assert approved['status'] == 'approved' and approved['decided_by'] == _admin_id(app_module)
    assert approved['decided_by_name'] == 'boss'
    conn = _db(app_module)
    code = dict(conn.execute('SELECT * FROM invite_codes WHERE id = ?', (approved['invite_code_id'],)).fetchone())
    conn.close()
    assert code['code'] == body['code'] and code['created_by'] == _admin_id(app_module)
    assert code['created_by_name'] == 'boss'
    assert code['label'] == 'Dana Scully <dana@example.com>'

    [invite] = _outbox(app_module, 'invitation')
    assert invite['to_address'] == 'dana@example.com' and invite['user_id'] is None
    assert body['code'] in invite['text_body'] and 'Works once' in invite['text_body']
    # Getting started lives in the welcome email now; the invitation stays on the code.
    assert 'Create account' in invite['text_body'] and 'tour' not in invite['text_body']
    link = body['signup_url']
    assert link in invite['text_body']
    parsed = urlparse(link)
    assert parsed.path == '/login' and parsed.fragment == 'register'
    assert parse_qs(parsed.query) == {'invite': [body['code']], 'email': ['dana@example.com']}

    # Sent, then the code is blanked from the stored body.
    assert mailer.run_due(app_module.get_db_connection, sleep=None) >= 1
    assert body['code'] not in _outbox(app_module, 'invitation')[0]['text_body']

    # Approving twice is refused.
    assert admin.post(f"/api/admin/account-requests/{row['id']}/approve").status_code == 409

    # The code signs Dana up, once.
    client.post('/logout')
    signed_up = register(client, username='dana', email='dana@example.com', invite_code=body['code'])
    assert signed_up.status_code in (200, 201), signed_up.get_json()
    client.post('/logout')
    again = register(client, username='dana2', invite_code=body['code'])
    assert again.status_code == 403


def test_the_sign_in_page_fills_in_the_invitation(client, admin):
    html = client.get('/login?invite=abc&email=dana%40example.com').get_data(as_text=True)
    assert "params.get('invite')" in html and "switchTab('register')" in html
    assert 'id="register-invite"' in html and 'id="register-email"' in html


def test_approving_an_address_that_has_an_account_is_refused(client, app_module, admin):
    _ask(client, email='carol@example.com')
    _set(app_module, "INSERT INTO users (username, password_hash, email) VALUES ('carol', 'x', 'Carol@example.com')")
    [row] = _requests(app_module)
    assert admin.post(f"/api/admin/account-requests/{row['id']}/approve").status_code == 409
    assert _outbox(app_module, 'invitation') == []


@pytest.mark.parametrize('notify', [True, False])
def test_declining_sends_a_short_note_only_when_asked(client, app_module, admin, notify):
    _ask(client)
    [row] = _requests(app_module)
    response = admin.post(f"/api/admin/account-requests/{row['id']}/decline", json={'notify': notify})
    assert response.status_code == 200 and response.get_json()['emailed'] is notify
    assert _requests(app_module)[0]['status'] == 'declined'
    sent = _outbox(app_module, 'request_declined')
    if notify:
        [note] = sent
        assert note['to_address'] == 'dana@example.com'
        assert "can't offer one right now" in note['text_body']
        assert 'Friend of Alice' not in note['text_body']
    else:
        assert sent == []
    assert _outbox(app_module, 'invitation') == []
    assert admin.post(f"/api/admin/account-requests/{row['id']}/decline").status_code == 409


def test_an_admin_can_invite_someone_directly(client, app_module, admin):
    bad = admin.post('/api/admin/invitations', json={'name': 'Walter', 'email': 'nope'})
    assert bad.status_code == 400
    response = admin.post('/api/admin/invitations', json={'name': 'Walter Skinner', 'email': 'Walter@Example.com'})
    assert response.status_code == 200
    [row] = _requests(app_module)
    assert (row['name'], row['email'], row['status'], row['ip']) == (
        'Walter Skinner', 'walter@example.com', 'approved', None)
    [invite] = _outbox(app_module, 'invitation')
    assert invite['to_address'] == 'walter@example.com'
    assert response.get_json()['code'] in invite['text_body']
    # An address with an account is refused.
    assert admin.post('/api/admin/invitations',
                       json={'name': 'Alice', 'email': 'alice@example.com'}).status_code == 409


def test_inviting_directly_answers_a_waiting_request(client, app_module, admin):
    _ask(client)
    admin.post('/api/admin/invitations', json={'name': 'Dana K. Scully', 'email': 'dana@example.com'})
    [row] = _requests(app_module)
    assert row['status'] == 'approved' and row['name'] == 'Dana K. Scully'


def test_a_suppressed_address_is_approved_but_not_emailed(client, app_module, admin):
    _ask(client)
    conn = _db(app_module)
    mailer.suppress(conn, 'dana@example.com', 'bounce')
    conn.commit()
    conn.close()
    [row] = _requests(app_module)
    body = admin.post(f"/api/admin/account-requests/{row['id']}/approve").get_json()
    assert body['emailed'] is False and body['code'] and 'Share the code' in body['message']


# --- retention ---------------------------------------------------------------------

def _run(app_module, now=None):
    import account_api
    return account_api.run_due(app_module.get_db_connection, app_module.purge_account,
                               now=now or datetime.now(timezone.utc))


def test_requests_are_deleted_ninety_days_on(client, app_module, admin):
    for n, email in enumerate(['old-pending@example.com', 'old-decided@example.com',
                               'recent-decided@example.com', 'new@example.com']):
        client.post('/api/account-requests', json={'name': 'N', 'email': email},
                    headers={'X-Forwarded-For': f'192.0.2.{n}'})
    ids = {r['email']: r['id'] for r in _requests(app_module)}
    admin.post(f"/api/admin/account-requests/{ids['old-decided@example.com']}/approve")
    admin.post(f"/api/admin/account-requests/{ids['recent-decided@example.com']}/decline", json={})
    _set(app_module, "UPDATE account_requests SET created_at = datetime('now', '-120 days') "
                     "WHERE email != 'new@example.com'")
    _set(app_module, "UPDATE account_requests SET decided_at = datetime('now', '-91 days') "
                     "WHERE email = 'old-decided@example.com'")

    assert _run(app_module) == []
    assert sorted(r['email'] for r in _requests(app_module)) == ['new@example.com', 'recent-decided@example.com']
    # The invite code it made loses the name and address it was labelled with.
    conn = _db(app_module)
    labels = [row[0] for row in conn.execute('SELECT label FROM invite_codes')]
    conn.close()
    assert labels == [account_requests.PRUNED_LABEL]
    # The lease was released.
    conn = _db(app_module)
    assert conn.execute("SELECT COUNT(*) FROM job_leases").fetchone()[0] == 0
    conn.close()


def test_purging_an_account_forgets_its_requests(client, app_module, admin):
    import account_api
    _ask(client, email='bob@example.com')
    _ask(client, email='other@example.com')
    bob_request = next(r for r in _requests(app_module) if r['email'] == 'bob@example.com')
    code = admin.post(f"/api/admin/account-requests/{bob_request['id']}/approve").get_json()['code']
    client.post('/logout')
    register(client, username='bob', email='Bob@example.com', invite_code=code)
    client.post('/api/account/delete', json={'password': 'password123', 'confirm': 'bob'})
    bob = _uid(app_module, 'bob')

    purged = _run(app_module, datetime.now(timezone.utc) + timedelta(days=account_api.RECOVERY_DAYS, minutes=1))
    assert purged == [bob]
    assert [r['email'] for r in _requests(app_module)] == ['other@example.com']


# --- account notices (update@) -----------------------------------------------------

def _bob(client, app_module, confirmed=True):
    """alice and bob, signed in as bob; bob's address confirmed if asked."""
    register(client, username='alice')
    client.post('/logout')
    register(client, username='bob')
    if confirmed:
        _confirm(app_module, 'bob', 'bob@example.com')
    # Their sign-up confirmation links are not what these tests count.
    _set(app_module, 'DELETE FROM email_outbox')
    return _uid(app_module, 'bob')


def _delete(client):
    return client.post('/api/account/delete', json={'password': 'password123', 'confirm': 'bob'})


def test_deleting_queues_the_scheduled_notice(client, app_module):
    bob = _bob(client, app_module)
    response = _delete(client)
    assert response.status_code == 200
    [notice] = _outbox(app_module, 'deletion_scheduled')
    assert notice['to_address'] == 'bob@example.com' and notice['sender'] == 'update'
    assert notice['user_id'] == bob
    purge = datetime.strptime(response.get_json()['purge_after'], '%Y-%m-%d %H:%M:%S')
    date = f'{purge:%B} {purge.day}, {purge:%Y}'
    assert date in notice['subject'] and date in notice['text_body']
    assert 'Restore my account' in notice['text_body'] and 'Download my data' in notice['text_body']
    assert '/login' in notice['text_body']
    assert mailer.run_due(app_module.get_db_connection, sleep=None) == 1
    assert mailer.SENT[0]['From'] == 'Neural Log Account <update@neurallog.adityamore.dev>'


def test_no_notice_goes_to_an_unconfirmed_address(client, app_module, admin_client):
    import account_api
    bob = _bob(client, app_module, confirmed=False)
    _set(app_module, "UPDATE users SET email = 'bob@example.com' WHERE id = ?", (bob,))
    _delete(client)
    _run(app_module, datetime.now(timezone.utc) + timedelta(days=account_api.RECOVERY_DAYS - 3))
    admin_client.post(f'/api/admin/users/{bob}/restore')
    assert _outbox(app_module) == []


def test_the_week_left_reminder_goes_once(client, app_module):
    import account_api
    bob = _bob(client, app_module)
    _delete(client)
    now = datetime.now(timezone.utc)

    # Eight days to go: not yet.
    assert _run(app_module, now + timedelta(days=account_api.RECOVERY_DAYS - 8)) == []
    assert _outbox(app_module, 'deletion_reminder') == []

    # Six days to go: once, however many hours the job runs.
    for hours in (0, 1, 2):
        _run(app_module, now + timedelta(days=account_api.RECOVERY_DAYS - 6, hours=hours))
    [reminder] = _outbox(app_module, 'deletion_reminder')
    assert reminder['to_address'] == 'bob@example.com' and reminder['user_id'] == bob
    purge_after = _db(app_module).execute('SELECT purge_after FROM users WHERE id = ?', (bob,)).fetchone()[0]
    assert reminder['dedupe_key'] == f'deletion-reminder:{bob}:{purge_after}'
    assert 'One week left' in reminder['subject']
    assert 'Restore my account' in reminder['text_body']


def test_restoring_queues_the_restored_notice(client, app_module, admin_client):
    bob = _bob(client, app_module)
    _delete(client)
    # The owner restores from the recovery page.
    assert login(client, username='bob').get_json()['recovery'] is True
    assert client.post('/account/recovery/restore').status_code == 302
    [notice] = _outbox(app_module, 'account_restored')
    assert notice['to_address'] == 'bob@example.com' and notice['user_id'] == bob
    assert 'An admin restored it' not in notice['text_body']

    # Deleted again and restored by an admin.
    _delete(client)
    assert admin_client.post(f'/api/admin/users/{bob}/restore').status_code == 200
    notices = _outbox(app_module, 'account_restored')
    assert len(notices) == 2 and 'restored by an administrator' in notices[1]['text_body']
    # A second deletion got its own scheduled notice.
    assert len(_outbox(app_module, 'deletion_scheduled')) == 2


def test_restoring_an_account_that_is_not_pending_sends_nothing(client, app_module, admin_client):
    bob = _bob(client, app_module)
    client.post('/logout')
    assert admin_client.post(f'/api/admin/users/{bob}/restore').status_code == 404
    assert _outbox(app_module) == []


@pytest.mark.parametrize('kind', ['invitation', 'request_received', 'request_declined', 'admin_new_request',
                                  'deletion_scheduled', 'deletion_reminder', 'account_restored'])
def test_every_kind_here_renders_both_parts(kind):
    context = {'name': 'Dana', 'email': 'dana@example.com', 'note': 'hi', 'invite_code': 'CODE',
               'signup_url': 'https://x.test/s', 'login_url': 'https://x.test/login', 'admin_url': 'https://x.test/admin',
               'purge_date': 'January 20, 2027', 'recovery_days': 30, 'by_admin': False, 'username': 'dana',
               'app_url': 'https://x.test', 'settings_url': 'https://x.test/s', 'privacy_url': 'https://x.test/p',
               'unsubscribe_url': None}
    subject, html, text = mailer.render(kind, context)
    assert subject and '<html' in html and text.strip()
    assert mailer.KINDS[kind].sender == ('update' if kind.startswith(('deletion', 'account')) else 'hello')


def test_signing_up_from_the_invitation_confirms_that_address(client, app_module, admin):
    _ask(client)
    [row] = _requests(app_module)
    code = admin.post(f"/api/admin/account-requests/{row['id']}/approve").get_json()['code']
    client.post('/logout')
    assert register(client, username='dana', email='Dana@Example.com', invite_code=code).status_code == 201
    conn = _db(app_module)
    user = conn.execute("SELECT email, email_verified_at FROM users WHERE username = 'dana'").fetchone()
    conn.close()
    assert user['email'] == 'dana@example.com' and user['email_verified_at']
    assert _outbox(app_module, 'confirm_email') == []
    [welcome] = _outbox(app_module, 'welcome')
    assert welcome['to_address'] == 'dana@example.com'


def test_signing_up_from_the_invitation_with_another_address_still_asks_to_confirm(
        client, app_module, admin):
    _ask(client)
    [row] = _requests(app_module)
    code = admin.post(f"/api/admin/account-requests/{row['id']}/approve").get_json()['code']
    client.post('/logout')
    assert register(client, username='dana', email='other@example.com', invite_code=code).status_code == 201
    conn = _db(app_module)
    user = conn.execute("SELECT email_verified_at FROM users WHERE username = 'dana'").fetchone()
    conn.close()
    assert user['email_verified_at'] is None
    [confirm] = _outbox(app_module, 'confirm_email')
    assert confirm['to_address'] == 'other@example.com'
    assert _outbox(app_module, 'welcome') == []
