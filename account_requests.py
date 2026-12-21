"""Asking for an account, and an admin saying yes: the way in when sign-up needs an invite.

Registration in production is by invite code (security.registration_mode).
Until now the only way to get one was to know the owner. This module is the
door for everyone else: a public form on the sign-in page (the "Request
access" tab; /request-access opens it), a queue on the admin page, and the
emails either side of it.

## The public form

`POST /api/account-requests` takes a name, an email address and an optional
note. Its answer is the same sentence every time - whether the address is new,
already has an account, already has a request waiting, or was turned down last
week - so the form cannot be used to find out who uses Neural Log.

It also must not be usable to send mail to somebody else. Anyone can type any
address into it, so:

- the acknowledgement (`request_received`) goes to an address at most once in
  30 days, carries none of the words typed into the form, and says what to do
  if the person never asked;
- only one request per address can be waiting, and an address declined in the
  last 30 days is quietly not queued again;
- each IP may file REQUESTS_PER_IP_PER_DAY a day, and the whole form
  REQUESTS_PER_DAY, so the admins' inboxes are bounded as well;
- a hidden field (`website`) that people never see and form-filling bots do:
  a request with it filled is answered as usual and dropped.

Requests are only taken in invite mode. Closed means nobody new for now, so the
page says requests are paused and the endpoint refuses; open needs no request,
so the page points at the sign-up form.

## The admin's queue

Approving a request makes a single-use invite code exactly as the invite-codes
card does (labelled with who it is for, created by the admin who approved it)
and emails it with a link that opens the sign-up form already filled in:
`/login?invite=CODE&email=ADDRESS#register`. The code is in the email and in
the invite_codes table; the email's body is blanked in the outbox once it is
sent (mailer.Kind.has_link_secret). Declining can send a short, reasonless
note, or nothing. An admin can also invite someone directly; that records an
approved request too, so the queue is the one ledger of who was let in and why.

## What is kept, and for how long

A request holds a stranger's name, address, note and IP, so it is not kept
indefinitely. `prune` deletes requests that were decided more than
RETENTION_DAYS ago, and pending ones that were never decided after the same
time, and it runs in the hourly account job (account_api.run_due). When it
deletes a request it also replaces the label it gave the invite code, which
held the same name and address, with a neutral one.

When an account is purged after its 30-day deletion window, the requests filed
under its address go at once (`forget_address`, also from account_api) rather
than waiting out the 90 days. An admin's immediate delete does not reach here;
those requests age out with the rest.
"""
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from flask import Blueprint, jsonify, redirect, request, session

import mailer
import security
from api_support import deferred

log = logging.getLogger(__name__)

requests_bp = Blueprint('account_requests', __name__)

NAME_MAX = 80
NOTE_MAX = 500
REQUESTS_PER_IP_PER_DAY = 5
REQUESTS_PER_DAY = 50
ACK_EVERY_DAYS = 30             # request_received at most once per address in this time
DECLINE_COOLDOWN_DAYS = 30      # a declined address is not queued again in this time
RETENTION_DAYS = 90
PRUNED_LABEL = 'From an account request'
_STAMP = '%Y-%m-%d %H:%M:%S'

#: Said for every accepted-looking submission, whatever happened to it.
GENERIC_REPLY = ('Thanks. Your request is with the people who run this Neural Log. '
                 'If it is approved, an invitation will arrive at that address.')

_CONTROL = re.compile(r'[\x00-\x1f\x7f]')

_get_db = None
_admin_required = None


def init_account_requests(app, get_db_connection, admin_required):
    global _get_db, _admin_required
    _get_db = get_db_connection
    _admin_required = admin_required
    app.register_blueprint(requests_bp)


_admin = deferred(lambda: _admin_required)


def now_utc():
    """The clock, naive UTC. A function so tests can move it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _stamp(moment):
    return moment.strftime(_STAMP)


# --- checking what was typed ------------------------------------------------------

def clean_name(raw):
    """(name, problem). Spaces collapsed; no control characters, markup or links."""
    if not isinstance(raw, str):
        return None, 'Tell us your name.'
    name = ' '.join(raw.split())
    if not name:
        return None, 'Tell us your name.'
    if len(name) > NAME_MAX:
        return None, f'Keep your name under {NAME_MAX} characters.'
    if _CONTROL.search(name) or any(c in name for c in '<>') or '://' in name:
        return None, 'Use just your name.'
    return name, None


def clean_email(raw):
    if not isinstance(raw, str) or not mailer.looks_like_email(raw):
        return None, 'Enter an email address like name@example.com.'
    return mailer.normalise_address(raw), None


def clean_note(raw):
    if raw is None:
        return '', None
    if not isinstance(raw, str):
        return None, 'The note should be text.'
    note = raw.strip()
    if len(note) > NOTE_MAX:
        return None, f'Keep the note under {NOTE_MAX} characters.'
    # Line breaks are fine in a note; other control characters are not.
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', note):
        return None, 'The note has characters it cannot hold.'
    return note, None


def signup_url(code, email):
    """The invitation's link: the sign-up form, open, with the code and address filled in."""
    return f'{mailer.app_url()}/login?invite={quote(code, safe="")}&email={quote(email, safe="")}#register'


# --- the public form --------------------------------------------------------------

@requests_bp.route('/request-access', methods=['GET'])
def request_access_page():
    """The form is the sign-in page's "Request access" tab (templates/login.html).

    This address stays so links already shared keep working; it opens that tab.
    """
    return redirect('/login#request')


def _generic():
    return jsonify({'success': True, 'message': GENERIC_REPLY}), 202


@requests_bp.route('/api/account-requests', methods=['POST'])
def file_request():
    mode = security.registration_mode()
    if mode == security.CLOSED:
        return jsonify({'success': False, 'error': 'closed',
                        'message': 'Requests are paused right now. Try again another time.'}), 403
    if mode == security.OPEN:
        return jsonify({'success': False, 'error': 'open',
                        'message': 'No request needed: anyone can create an account here.'}), 409

    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    name, problem = clean_name(data.get('name'))
    email, email_problem = clean_email(data.get('email'))
    note, note_problem = clean_note(data.get('note'))
    problem = problem or email_problem or note_problem
    if problem:
        return jsonify({'success': False, 'error': 'invalid', 'message': problem}), 400

    # The honeypot: answered like anything else, then dropped.
    if str(data.get('website') or '').strip():
        log.info('account request: honeypot filled, dropped')
        return _generic()

    ip = security.client_ip()
    now = now_utc()
    day_ago = _stamp(now - timedelta(days=1))
    conn = _get_db()
    try:
        from_ip = conn.execute('SELECT COUNT(*) FROM account_requests WHERE ip = ? AND created_at > ?',
                               (ip, day_ago)).fetchone()[0]
        today = conn.execute('SELECT COUNT(*) FROM account_requests WHERE ip IS NOT NULL '
                             'AND created_at > ?', (day_ago,)).fetchone()[0]
        if from_ip >= REQUESTS_PER_IP_PER_DAY or today >= REQUESTS_PER_DAY:
            response = jsonify({'success': False, 'error': 'rate_limited',
                                'message': 'That is a lot of requests from here today. Try again tomorrow.'})
            response.headers['Retry-After'] = '3600'
            return response, 429

        if _quietly_skip(conn, email, now):
            return _generic()

        conn.execute('INSERT INTO account_requests (name, email, note, status, ip, created_at) '
                     "VALUES (?, ?, ?, 'pending', ?, ?)", (name, email, note or None, ip, _stamp(now)))
        _acknowledge(conn, email, now)
        _tell_admins(conn, name, email, note)
        conn.commit()
    finally:
        conn.close()
    return _generic()


def _quietly_skip(conn, email, now):
    """Whether this address gets the generic answer and nothing else.

    It already has an account, already has a request waiting, or was declined
    recently. None of these may show in the reply.
    """
    if conn.execute('SELECT 1 FROM users WHERE lower(email) = ?', (email,)).fetchone():
        return True
    if conn.execute("SELECT 1 FROM account_requests WHERE email = ? AND status = 'pending'",
                    (email,)).fetchone():
        return True
    cooldown = _stamp(now - timedelta(days=DECLINE_COOLDOWN_DAYS))
    return conn.execute("SELECT 1 FROM account_requests WHERE email = ? AND status = 'declined' "
                        'AND decided_at > ?', (email, cooldown)).fetchone() is not None


def _acknowledge(conn, email, now):
    """request_received, unless this address had one in the last ACK_EVERY_DAYS."""
    since = _stamp(now - timedelta(days=ACK_EVERY_DAYS))
    if conn.execute("SELECT 1 FROM email_outbox WHERE kind = 'request_received' AND to_address = ? "
                    'AND created_at > ?', (email, since)).fetchone():
        return None
    return mailer.enqueue(conn, 'request_received', email, {'login_url': f'{mailer.app_url()}/login'})


def _tell_admins(conn, name, email, note):
    admins = conn.execute('SELECT id FROM users WHERE is_admin = 1 AND is_active = 1 '
                          'AND email_verified_at IS NOT NULL ORDER BY id').fetchall()
    context = {'name': name, 'email': email, 'note': note or '',
               'admin_url': f'{mailer.app_url()}/admin'}
    for (admin_id,) in admins:
        mailer.enqueue_for_user(conn, 'admin_new_request', admin_id, context)


# --- the admin's queue ------------------------------------------------------------

def _invite(conn, request_id, name, email, admin_id):
    """Make a single-use code for this request, mark it approved and queue the invitation.

    No commit. Returns (code, emailed).
    """
    code = secrets.token_urlsafe(12)
    label = f'{name} <{email}>'[:160]
    cursor = conn.execute('INSERT INTO invite_codes (code, label, created_by) VALUES (?, ?, ?)',
                          (code, label, admin_id))
    conn.execute("UPDATE account_requests SET status = 'approved', decided_at = ?, decided_by = ?, "
                 'invite_code_id = ? WHERE id = ?',
                 (_stamp(now_utc()), admin_id, cursor.lastrowid, request_id))
    emailed = mailer.enqueue(conn, 'invitation', email, {
        'name': name, 'invite_code': code, 'signup_url': signup_url(code, email),
        'login_url': f'{mailer.app_url()}/login',
    })
    return code, emailed is not None


def _has_account(conn, email):
    return conn.execute('SELECT 1 FROM users WHERE lower(email) = ?', (email,)).fetchone() is not None


def _reply_invited(code, email, emailed):
    message = ('Invitation sent.' if emailed else
               'Approved, but the invitation could not be emailed to that address. '
               'Share the code yourself.')
    return jsonify({'success': True, 'code': code, 'emailed': emailed,
                    'signup_url': signup_url(code, email), 'message': message})


@requests_bp.route('/api/admin/account-requests', methods=['GET'])
@_admin
def list_requests():
    show = request.args.get('status', 'pending')
    where = "WHERE r.status = 'pending'" if show != 'all' else ''
    conn = _get_db()
    try:
        rows = conn.execute(
            'SELECT r.id, r.name, r.email, r.note, r.status, r.created_at, r.decided_at, '
            'decider.username AS decided_by, ic.code AS invite_code, '
            'redeemer.username AS invite_used_by, ic.revoked AS invite_revoked, '
            'EXISTS (SELECT 1 FROM users u WHERE lower(u.email) = r.email) AS has_account '
            'FROM account_requests r '
            'LEFT JOIN users decider ON decider.id = r.decided_by '
            'LEFT JOIN invite_codes ic ON ic.id = r.invite_code_id '
            'LEFT JOIN users redeemer ON redeemer.id = ic.used_by '
            f'{where} ORDER BY (r.status = \'pending\') DESC, r.created_at DESC, r.id DESC LIMIT 500'
        ).fetchall()
        pending = conn.execute("SELECT COUNT(*) FROM account_requests WHERE status = 'pending'").fetchone()[0]
    finally:
        conn.close()
    items = []
    for row in rows:
        item = dict(row)
        item['has_account'] = bool(item['has_account'])
        item['invite_revoked'] = bool(item['invite_revoked'])
        items.append(item)
    return jsonify({'requests': items, 'pending': pending, 'retention_days': RETENTION_DAYS})


def _pending_request(conn, request_id):
    return conn.execute("SELECT * FROM account_requests WHERE id = ?", (request_id,)).fetchone()


@requests_bp.route('/api/admin/account-requests/<int:request_id>/approve', methods=['POST'])
@_admin
def approve_request(request_id):
    conn = _get_db()
    try:
        row = _pending_request(conn, request_id)
        if not row:
            return jsonify({'success': False, 'message': 'That request is gone.'}), 404
        if row['status'] != 'pending':
            return jsonify({'success': False, 'message': f"That request was already {row['status']}."}), 409
        if _has_account(conn, row['email']):
            return jsonify({'success': False, 'message': 'That address already has an account.'}), 409
        code, emailed = _invite(conn, row['id'], row['name'], row['email'], session['user_id'])
        conn.commit()
    finally:
        conn.close()
    log.info('account request %s approved', request_id)
    return _reply_invited(code, row['email'], emailed)


@requests_bp.route('/api/admin/account-requests/<int:request_id>/decline', methods=['POST'])
@_admin
def decline_request(request_id):
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    notify = data.get('notify') is True
    conn = _get_db()
    try:
        row = _pending_request(conn, request_id)
        if not row:
            return jsonify({'success': False, 'message': 'That request is gone.'}), 404
        if row['status'] != 'pending':
            return jsonify({'success': False, 'message': f"That request was already {row['status']}."}), 409
        conn.execute("UPDATE account_requests SET status = 'declined', decided_at = ?, decided_by = ? "
                     'WHERE id = ?', (_stamp(now_utc()), session['user_id'], request_id))
        emailed = False
        if notify:
            emailed = mailer.enqueue(conn, 'request_declined', row['email'], {}) is not None
        conn.commit()
    finally:
        conn.close()
    log.info('account request %s declined', request_id)
    return jsonify({'success': True, 'emailed': emailed})


@requests_bp.route('/api/admin/invitations', methods=['POST'])
@_admin
def invite_directly():
    """Invite someone who never filed a request. Recorded as an approved request."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    name, problem = clean_name(data.get('name'))
    email, email_problem = clean_email(data.get('email'))
    problem = problem or email_problem
    if problem:
        return jsonify({'success': False, 'message': problem}), 400
    conn = _get_db()
    try:
        if _has_account(conn, email):
            return jsonify({'success': False, 'message': 'That address already has an account.'}), 409
        # A request already waiting for this address is the one being answered.
        row = conn.execute("SELECT id FROM account_requests WHERE email = ? AND status = 'pending' "
                           'ORDER BY id LIMIT 1', (email,)).fetchone()
        if row:
            conn.execute('UPDATE account_requests SET name = ? WHERE id = ?', (name, row['id']))
            request_id = row['id']
        else:
            request_id = conn.execute(
                "INSERT INTO account_requests (name, email, status, created_at) VALUES (?, ?, 'pending', ?)",
                (name, email, _stamp(now_utc()))).lastrowid
        code, emailed = _invite(conn, request_id, name, email, session['user_id'])
        conn.commit()
    finally:
        conn.close()
    log.info('direct invitation %s sent', request_id)
    return _reply_invited(code, email, emailed)


# --- retention (run by account_api's hourly job) ----------------------------------

def _expired_where(now):
    cutoff = _stamp(now - timedelta(days=RETENTION_DAYS))
    return ("(status = 'pending' AND created_at < ?) OR "
            "(status != 'pending' AND COALESCE(decided_at, created_at) < ?)"), (cutoff, cutoff)


def prune_due(conn, now=None):
    where, params = _expired_where(now or now_utc())
    return conn.execute(f'SELECT 1 FROM account_requests WHERE {where} LIMIT 1', params).fetchone() is not None


def _delete(conn, where, params):
    conn.execute('UPDATE invite_codes SET label = ? WHERE id IN '
                 f'(SELECT invite_code_id FROM account_requests WHERE ({where}) AND invite_code_id IS NOT NULL)',
                 (PRUNED_LABEL, *params))
    return conn.execute(f'DELETE FROM account_requests WHERE {where}', params).rowcount


def prune(conn, now=None):
    """Delete requests past RETENTION_DAYS. No commit. Returns how many went."""
    where, params = _expired_where(now or now_utc())
    return _delete(conn, where, params)


def forget_address(conn, email):
    """Delete every request filed under `email`. No commit. For an account being purged."""
    email = mailer.normalise_address(email)
    if not email:
        return 0
    return _delete(conn, 'email = ?', (email,))
