"""Your email address: given at sign-up, confirmed by a link, and your way back in.

Until now an account's email was an optional, unchecked box on the sign-up
form, and the only way back into an account with a forgotten password was to
ask the person who ran the server. This module makes the address part of the
account and gives it a job:

- **Sign-up asks for it** (app.register calls `send_confirmation`). It is kept
  lower-cased and unconfirmed, and a confirm_email goes out in the same
  transaction that creates the account.
- **Confirming** is `GET /email/confirm?t=...`, a page with a button, and the
  button's POST. Mail scanners and link previews fetch every link in a message,
  so the GET only looks at the token (mailer.peek_token); only the POST spends
  it. The page carries the CSRF token as a form field like any Jinja form, so
  the path is not exempt (it is not in security.COOKIELESS_PATHS). Confirming
  needs no session: the link is the proof. The first time an account confirms
  an address it gets the welcome email.
- **One account per confirmed address.** Reset finds an account by it, so a
  second account confirming the same address would make "forgot my password"
  ambiguous. migrations/041 enforces it with a unique index; the code checks
  first so the person is told why.
- **Changing the address** (`POST /api/account/email`) needs the password, sets
  the new one unconfirmed, sends it a link, and tells the old confirmed address
  that it changed. `POST /api/account/email/resend` sends the link again.
- **Forgot password** (`POST /api/password/forgot`) takes a username or a
  confirmed address and always answers the same thing, so it cannot be used to
  learn who has an account. A reset link goes only to a confirmed address, works
  once, and lasts 30 minutes. `GET /reset-password?t=...` is the page it opens;
  `POST /api/password/reset` sets the password, signs out every session and,
  because connected apps' grants are tied to the session_version
  (mcp_auth._user_can_connect), disconnects every app too. It does not sign
  the person in: they sign in with the new password, which proves it works.
- Every password change, here or in Settings, emails password_changed.

## Throttles

Anything that sends mail on request is a way to fill somebody's inbox, so each
request is noted in email_requests (migrations/041) and counted:

| Request              | Limit                                                     |
|----------------------|-----------------------------------------------------------|
| confirmation links   | one a minute (resend), CONFIRM_PER_DAY a day per account  |
| forgot password      | FORGOT_PER_IP per 15 minutes per address: a 429           |
|                      | FORGOT_PER_ACCOUNT an hour per account: silently skipped, |
|                      | since a 429 would say the account exists                  |

Caller addresses are stored only as an HMAC under the app's secret key.
"""
import hashlib
import hmac
import sqlite3
from datetime import timedelta

from flask import jsonify, make_response, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import email_policy
import mailer
import security
import time_zones

CONFIRM_TTL = timedelta(hours=24)
RESET_TTL = timedelta(minutes=30)
CONFIRM_GAP_SECONDS = 60
CONFIRM_PER_DAY = 6
FORGOT_WINDOW_SECONDS = 15 * 60
FORGOT_PER_IP = 5
FORGOT_PER_ACCOUNT = 3  # an hour

FORGOT_MESSAGE = ('If that matches an account with a confirmed email address, a link to reset '
                  'the password is on its way. It works once, for 30 minutes. Check your spam '
                  'folder if it has not arrived in a few minutes.')
EXPIRED_RESET = 'This reset link has expired or was already used. Ask for a new one from the sign-in page.'

_get_db = None
_bump_session_version = None
_secret = b''


def init_account_email(app, get_db_connection, login_required, bump_session_version):
    """Register the routes. bump_session_version is app._bump_session_version."""
    global _get_db, _bump_session_version, _secret
    _get_db = get_db_connection
    _bump_session_version = bump_session_version
    key = app.secret_key
    _secret = key if isinstance(key, bytes) else str(key).encode('utf-8')

    app.add_url_rule('/email/confirm', 'email_confirm', confirm_page, methods=['GET', 'POST'])
    app.add_url_rule('/api/account/email', 'account_email_change',
                     login_required(change_address), methods=['POST'])
    app.add_url_rule('/api/account/email/resend', 'account_email_resend',
                     login_required(resend), methods=['POST'])
    app.add_url_rule('/api/password/forgot', 'password_forgot', forgot, methods=['POST'])
    app.add_url_rule('/reset-password', 'password_reset_page', reset_page, methods=['GET'])
    app.add_url_rule('/api/password/reset', 'password_reset', reset, methods=['POST'])


# --- helpers --------------------------------------------------------------------------

def _ip_hash():
    return hmac.new(_secret, security.client_ip().encode('utf-8'), hashlib.sha256).hexdigest()


def _count(conn, action, column, value, seconds):
    return conn.execute(
        f'SELECT COUNT(*) FROM email_requests WHERE action = ? AND {column} = ? '
        "AND created_at > datetime('now', ?)", (action, value, f'-{int(seconds)} seconds'),
    ).fetchone()[0]


def _note(conn, action, user_id=None, ip_hash=None):
    conn.execute('INSERT INTO email_requests (action, user_id, ip_hash) VALUES (?, ?, ?)',
                 (action, user_id, ip_hash))
    conn.execute("DELETE FROM email_requests WHERE created_at <= datetime('now', '-1 day')")


def _too_many(message, retry_after):
    response = make_response(jsonify({'success': False, 'error': 'rate_limited', 'message': message}), 429)
    response.headers['Retry-After'] = str(int(retry_after))
    return response


def _confirm_throttle(conn, user_id, gap=True):
    """A 429 response if this account may not be sent another link now, else None."""
    if gap and _count(conn, 'confirm', 'user_id', user_id, CONFIRM_GAP_SECONDS):
        return _too_many('We just sent a link. You can ask for another in a minute.', CONFIRM_GAP_SECONDS)
    if _count(conn, 'confirm', 'user_id', user_id, 24 * 3600) >= CONFIRM_PER_DAY:
        return _too_many('That is as many links as we send in a day. Try again tomorrow.', 3600)
    return None


def confirmed_elsewhere(conn, address, user_id):
    """Whether another account has `address` confirmed."""
    return conn.execute(
        'SELECT 1 FROM users WHERE lower(email) = ? AND email_verified_at IS NOT NULL AND id != ?',
        (mailer.normalise_address(address), user_id),
    ).fetchone() is not None


def _local_moment(conn, user_id):
    moment = time_zones.local_now(conn, user_id)
    return (f'{moment:%A} {moment.day} {moment:%B %Y} at {moment:%H:%M} '
            f'({time_zones.user_time_zone(conn, user_id)})')


def mask_address(address):
    """a•••@example.com: enough to recognise, not enough to copy."""
    local, _, host = (address or '').partition('@')
    return f'{local[:1]}•••@{host}' if host else ''


def send_confirmation(conn, user_id, address):
    """Issue a confirm token for `address` and queue the email. No commit.

    Returns the outbox id, or None if mailer refused (a suppressed address).
    The request is noted, so it counts toward the per-account limits.
    """
    raw = mailer.issue_token(conn, user_id, 'confirm', address, CONFIRM_TTL)
    _note(conn, 'confirm', user_id=user_id)
    return mailer.enqueue(conn, 'confirm_email', address, {
        'confirm_url': f'{mailer.app_url()}/email/confirm?t={raw}',
        'expires_in': '24 hours',
    }, user_id=user_id)


def confirm_by_invitation(conn, user_id, address, invite_code):
    """Treat an emailed invitation as proof of the address. No commit.

    An invitation from the request queue (account_requests.py) went to one
    address with a single-use code in it. Signing up with that code *and* that
    address proves the person reads that inbox, so a second "confirm your
    email" would only be a chore. Returns whether the address was confirmed; on
    False the caller sends the ordinary confirmation link.
    """
    address = mailer.normalise_address(address)
    if not invite_code or not address:
        return False
    invited = conn.execute(
        "SELECT 1 FROM account_requests r JOIN invite_codes c ON c.id = r.invite_code_id "
        "WHERE c.code = ? AND c.used_by = ? AND r.status = 'approved' AND r.email = ?",
        (invite_code, user_id, address)).fetchone()
    if not invited:
        return False
    taken = conn.execute(
        'SELECT 1 FROM users WHERE lower(email) = ? AND email_verified_at IS NOT NULL AND id != ?',
        (address, user_id)).fetchone()
    if taken:
        return False
    conn.execute('UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP WHERE id = ?',
                 (address, user_id))
    mailer.enqueue_for_user(conn, 'welcome', user_id, {
        'help_url': f'{mailer.app_url()}/help',
    }, dedupe_key=f'welcome:{user_id}')
    return True


def notify_password_changed(conn, user_id, how):
    """Queue password_changed to the confirmed address, if there is one. No commit."""
    return mailer.enqueue_for_user(conn, 'password_changed', user_id, {
        'changed_at': _local_moment(conn, user_id),
        'how': how,
        'forgot_url': f'{mailer.app_url()}/login?forgot=1',
    })


def _json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


# --- confirming -----------------------------------------------------------------------

def confirm_page():
    """The page a confirmation link opens, and the button on it.

    GET never spends the token (see the module docstring). States: ask, done,
    already, taken (confirmed on another account), stale (the account's address
    changed since the link was sent), invalid (expired, used or mangled).
    """
    token = request.values.get('t', '')
    conn = _get_db()
    try:
        row = mailer.peek_token(conn, token, 'confirm')
        if not row:
            # A spent link whose address is confirmed did its job - most often
            # the person clicked twice. Say so rather than "this link failed".
            spent = mailer.find_token(conn, token, 'confirm')
            if spent and spent['used_at']:
                owner = conn.execute('SELECT username, email, email_verified_at FROM users '
                                     'WHERE id = ?', (spent['user_id'],)).fetchone()
                if (owner and owner['email_verified_at']
                        and mailer.normalise_address(owner['email']) == spent['email']):
                    return render_template('email_confirm.html', state='already', token='',
                                           address=spent['email'], username=owner['username'])
            return render_template('email_confirm.html', state='invalid', token=''), 400
        user = conn.execute('SELECT id, username, email, email_verified_at FROM users WHERE id = ?',
                            (row['user_id'],)).fetchone()
        if not user or mailer.normalise_address(user['email']) != row['email']:
            return render_template('email_confirm.html', state='stale', token=''), 400
        if confirmed_elsewhere(conn, row['email'], user['id']):
            return render_template('email_confirm.html', state='taken', token='',
                                   address=row['email']), 409
        # HEAD is a GET without the body, and mail scanners send it to every
        # link: it must never spend the token. Only the button's POST does.
        if request.method in ('GET', 'HEAD'):
            return render_template('email_confirm.html', state='ask', token=token,
                                   address=row['email'], username=user['username'])

        if not mailer.consume_token(conn, token, 'confirm'):
            return render_template('email_confirm.html', state='invalid', token=''), 400
        already = bool(user['email_verified_at'])
        if not already:
            try:
                conn.execute('UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP '
                             'WHERE id = ?', (row['email'], user['id']))
            except sqlite3.IntegrityError:
                # Somebody else confirmed it in the moment since the check above.
                conn.rollback()
                return render_template('email_confirm.html', state='taken', token='',
                                       address=row['email']), 409
            # dedupe_key: the welcome goes once per account, whatever it confirms later.
            mailer.enqueue_for_user(conn, 'welcome', user['id'], {
                'help_url': f'{mailer.app_url()}/help',
            }, dedupe_key=f'welcome:{user["id"]}')
        conn.commit()
        return render_template('email_confirm.html', state='already' if already else 'done',
                               token='', address=row['email'], username=user['username'])
    finally:
        conn.close()


# --- changing the address -------------------------------------------------------------

def change_address():
    data = _json_body()
    address = data.get('email') if isinstance(data.get('email'), str) else ''
    password = data.get('password') if isinstance(data.get('password'), str) else ''
    address = address.strip()
    if not mailer.looks_like_email(address):
        return jsonify({'success': False, 'message': 'Enter a whole email address, like name@example.com.'}), 400
    if email_policy.problem(address):
        return jsonify({'success': False, 'message': email_policy.PROBLEM}), 400
    if not password:
        return jsonify({'success': False, 'message': 'Enter your password to change your email.'}), 400
    address = mailer.normalise_address(address)
    user_id = session['user_id']
    ip = security.client_ip()

    conn = _get_db()
    try:
        user = conn.execute('SELECT username, password_hash, email, email_verified_at FROM users '
                            'WHERE id = ?', (user_id,)).fetchone()
        # A wrong password here counts like a wrong one at sign-in, so this is
        # not a side door for guessing it.
        retry_after = security.login_retry_after(conn, user['username'], ip)
        if retry_after:
            return security.rate_limit_response(retry_after)
        if not check_password_hash(user['password_hash'], password):
            security.record_login_failure(conn, user['username'], ip)
            return jsonify({'success': False, 'message': 'That password is not right.'}), 400

        current = mailer.normalise_address(user['email'])
        if address == current:
            if user['email_verified_at']:
                return jsonify({'success': False, 'message': 'That is already your confirmed address.'}), 400
            return jsonify({'success': False,
                            'message': 'That address is already waiting for confirmation. Use Resend.'}), 400
        if confirmed_elsewhere(conn, address, user_id):
            return jsonify({'success': False,
                            'message': 'That address is confirmed on another Neural Log account.'}), 409
        # Only the daily cap: a typo fixed straight after sign-up is not a flood.
        throttled = _confirm_throttle(conn, user_id, gap=False)
        if throttled:
            return throttled

        old_confirmed = current if user['email_verified_at'] else None
        conn.execute('UPDATE users SET email = ?, email_verified_at = NULL WHERE id = ?',
                     (address, user_id))
        queued = send_confirmation(conn, user_id, address)
        if queued is None:
            conn.rollback()
            return jsonify({'success': False,
                            'message': 'We cannot send to that address: mail to it bounced before. '
                                       'Try a different one.'}), 400
        if old_confirmed:
            mailer.enqueue(conn, 'email_changed', old_confirmed, {
                'new_address': mask_address(address),
                'changed_at': _local_moment(conn, user_id),
                'forgot_url': f'{mailer.app_url()}/login?forgot=1',
            }, user_id=user_id)
        conn.commit()
        return jsonify({'success': True, 'email': address, 'confirmed': False,
                        'message': f'We sent a confirmation link to {address}.'})
    finally:
        conn.close()


def resend():
    user_id = session['user_id']
    conn = _get_db()
    try:
        user = conn.execute('SELECT email, email_verified_at FROM users WHERE id = ?',
                            (user_id,)).fetchone()
        address = mailer.normalise_address(user['email'])
        if not mailer.looks_like_email(address):
            return jsonify({'success': False, 'message': 'Add an email address first.'}), 400
        if user['email_verified_at']:
            return jsonify({'success': False, 'message': 'Your address is already confirmed.'}), 400
        throttled = _confirm_throttle(conn, user_id)
        if throttled:
            return throttled
        if send_confirmation(conn, user_id, address) is None:
            conn.rollback()
            return jsonify({'success': False,
                            'message': 'We cannot send to that address: mail to it bounced before. '
                                       'Change it to a different one.'}), 400
        conn.commit()
        return jsonify({'success': True, 'message': f'We sent a new link to {address}.'})
    finally:
        conn.close()


# --- forgot and reset -----------------------------------------------------------------

def _find_account(conn, identifier):
    if '@' in identifier:
        return conn.execute(
            'SELECT * FROM users WHERE lower(email) = ? AND email_verified_at IS NOT NULL',
            (mailer.normalise_address(identifier),)).fetchone()
    return conn.execute('SELECT * FROM users WHERE username = ?', (identifier,)).fetchone()


def forgot():
    """Send a reset link if the identifier names an account with a confirmed address.

    The answer is the same whether or not anything matched, and whether or not
    the per-account limit stopped the email; only the per-address limit, which
    says nothing about any account, is a visible 429.
    """
    identifier = _json_body().get('identifier')
    identifier = identifier.strip()[:254] if isinstance(identifier, str) else ''
    if not identifier:
        return jsonify({'success': False, 'message': 'Enter your username or email address.'}), 400
    ip_hash = _ip_hash()
    conn = _get_db()
    try:
        if _count(conn, 'forgot', 'ip_hash', ip_hash, FORGOT_WINDOW_SECONDS) >= FORGOT_PER_IP:
            return _too_many('Too many reset requests from here. Try again in a few minutes.',
                             FORGOT_WINDOW_SECONDS)
        user = _find_account(conn, identifier)
        address = mailer.confirmed_address(conn, user['id']) if user else None
        sendable = bool(address and user['is_active']
                        and _count(conn, 'forgot', 'user_id', user['id'], 3600) < FORGOT_PER_ACCOUNT)
        _note(conn, 'forgot', user_id=user['id'] if user else None, ip_hash=ip_hash)
        if sendable:
            send_reset(conn, user['id'], address)
        conn.commit()
        return jsonify({'success': True, 'message': FORGOT_MESSAGE})
    finally:
        conn.close()


def send_reset(conn, user_id, address):
    """Issue a reset link to `address` and queue the email. No commit.

    The forgot-password form and the admin center's "Send reset email" both
    come here, so the link, its lifetime and the email are the same either way.
    """
    raw = mailer.issue_token(conn, user_id, 'reset', address, RESET_TTL)
    return mailer.enqueue(conn, 'password_reset', address, {
        'reset_url': f'{mailer.app_url()}/reset-password?t={raw}',
        'expires_in': '30 minutes',
        'requested_at': _local_moment(conn, user_id),
    }, user_id=user_id)


def _live_reset(conn, token):
    """(token row, user row) for a reset link that can still be used, else None.

    Beyond the token itself: the account must be active, and its confirmed
    address must still be the one the link was sent to.
    """
    row = mailer.peek_token(conn, token, 'reset')
    if not row:
        return None
    user = conn.execute('SELECT * FROM users WHERE id = ?', (row['user_id'],)).fetchone()
    if (not user or not user['is_active'] or not user['email_verified_at']
            or mailer.normalise_address(user['email']) != row['email']):
        return None
    return row, user


def reset_page():
    token = request.args.get('t', '')
    conn = _get_db()
    try:
        live = _live_reset(conn, token)
    finally:
        conn.close()
    if not live:
        return render_template('password_reset.html', state='invalid', token='',
                               username=''), 400
    return render_template('password_reset.html', state='form', token=token,
                           username=live[1]['username'])


def reset():
    data = _json_body()
    token = data.get('token') if isinstance(data.get('token'), str) else ''
    password = data.get('password')
    conn = _get_db()
    try:
        live = _live_reset(conn, token)
        if not live:
            return jsonify({'success': False, 'error': 'expired', 'message': EXPIRED_RESET}), 400
        problem = security.password_problem(password)
        if problem:
            return jsonify({'success': False, 'message': problem}), 400
        _, user = live
        if not mailer.consume_token(conn, token, 'reset'):
            return jsonify({'success': False, 'error': 'expired', 'message': EXPIRED_RESET}), 400
        conn.execute('UPDATE users SET password_hash = ? WHERE id = ?',
                     (generate_password_hash(password), user['id']))
        # Every session, and with them every connected app's grant, ends.
        _bump_session_version(conn, user['id'])
        notify_password_changed(conn, user['id'], 'with a reset link')
        conn.commit()
        # The lockout was about guessing the old password; it does not carry over.
        security.clear_login_failures(conn, user['username'], security.client_ip())
        return jsonify({'success': True,
                        'message': 'Your password is changed. Sign in with it now.'})
    finally:
        conn.close()
