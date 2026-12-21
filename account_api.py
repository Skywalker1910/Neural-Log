"""A person's control over their own account: delete it, take their data, change their mind.

## Deleting is a request, then a wait, then a purge

`POST /api/account/delete` does not delete anything. It marks the account
(migration 036), sets is_active = 0 so every job, the leaderboard, Pulse notes
and the connected-app check skip it, signs out every session and disconnects
every app. The rows stay where they are, and that is the recovery snapshot:
for thirty days, signing in with the right password lands on a recovery page
(templates/account_recovery.html) that can restore the account or download it.

After purge_after, a background thread deletes it with the same function the
admin's delete button uses (account_data.purge_user_data via app.purge_account),
so there is one deletion path, not two that drift.

## Pending deletion is not suspension

is_active = 0 has meant "suspended by an admin" since migration 019, and a
suspended account must stay locked out however good its password is. Pending
deletion is is_active = 0 *and* deletion_requested_at set; only that state is
offered recovery.

## The recovery session is not a session

A person on the recovery page has proven their password but has not got their
account back. Their cookie carries `recovery_user_id`, never `user_id`, so
login_required refuses every page and endpoint of the app; only the recovery
page, its restore button and the data export accept it.

## The emails about it (update@)

Three notices go to the account's confirmed address, and only to a confirmed
one (mailer.enqueue_for_user; no address, no email, nothing else changes):

- `deletion_scheduled` when the request is made, with the date and how to
  change one's mind. Queued after is_active goes to 0, which that kind allows.
- `deletion_reminder` seven days before purge_after, from the hourly job. Its
  dedupe key (`deletion-reminder:{user_id}:{purge_after}`) makes it once per
  request, however many hours the job sees it as due.
- `account_restored` when the owner or an admin restores. Queued after
  is_active goes back to 1, because that kind is not for inactive accounts.

Each is queued in the same transaction as the change it describes.

## The hourly job does three things

Under one lease (`account_purge`): queue the week-left reminders, delete
account requests past their retention (account_requests.prune), and purge
accounts whose thirty days are up. Purging an account also deletes the
account requests filed under its address (account_requests.forget_address).
"""
import logging
import os
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone

from flask import (Blueprint, Response, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash
from werkzeug.wsgi import wrap_file

import account_requests
import data_export
import mailer
import mcp_auth
import security
from api_support import deferred

log = logging.getLogger(__name__)

account_bp = Blueprint('account', __name__)

RECOVERY_DAYS = 30
REMINDER_DAYS = 7               # deletion_reminder goes this long before the purge
EXPORT_COOLDOWN_SECONDS = 180
LEASE_NAME = 'account_purge'
LEASE_SECONDS = 600
POLL_SECONDS = 3600            # hourly: the purge lands within the hour after its date
_STAMP = '%Y-%m-%d %H:%M:%S'   # SQLite's CURRENT_TIMESTAMP format, UTC

_get_db = None
_login_required = None
_admin_required = None
_purge_account = None
_streaks = None

_started = False
_start_lock = threading.Lock()


def init_account(app, get_db_connection, login_required, admin_required, purge_account, streaks):
    """`purge_account(conn, user_id)` deletes an account without committing;
    `streaks(conn, user_id)` returns {'current_streak', 'longest_streak'}."""
    global _get_db, _login_required, _admin_required, _purge_account, _streaks
    _get_db = get_db_connection
    _login_required = login_required
    _admin_required = admin_required
    _purge_account = purge_account
    _streaks = streaks
    app.register_blueprint(account_bp)


_auth = deferred(lambda: _login_required)
_admin = deferred(lambda: _admin_required)


def now_utc():
    """The clock. A function so tests can move it thirty days on."""
    return datetime.now(timezone.utc)


def _stamp(moment):
    return moment.astimezone(timezone.utc).strftime(_STAMP)


def _parse(stamp):
    if not stamp:
        return None
    try:
        return datetime.strptime(str(stamp)[:19], _STAMP).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# --- the states ------------------------------------------------------------------

def is_pending_deletion(user):
    """Asked to be deleted and not yet restored. Inactive, with a request date."""
    return bool(user) and not user['is_active'] and bool(user['deletion_requested_at'])


def in_recovery_window(user, now=None):
    """Pending deletion and still within the thirty days."""
    if not is_pending_deletion(user):
        return False
    purge_after = _parse(user['purge_after'])
    return purge_after is not None and (now or now_utc()) < purge_after


def begin_recovery(user):
    """Give a pending account a recovery-only cookie. Called by the login route."""
    session.clear()
    session['recovery_user_id'] = user['id']
    session['recovery_version'] = int(user['session_version'] or 0)


def _recovery_user(conn):
    """The account this cookie may recover, or None."""
    user_id = session.get('recovery_user_id')
    if not user_id:
        return None
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    if not in_recovery_window(user):
        return None
    if int(user['session_version'] or 0) != int(session.get('recovery_version') or 0):
        return None
    return user


def _signed_in_user(conn):
    """The fully signed-in account, checked the way login_required checks it."""
    user_id = session.get('user_id')
    if not user_id:
        return None
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    if not user or not user['is_active']:
        return None
    if int(session.get('session_version') or 0) != int(user['session_version'] or 0):
        return None
    return user


def restore(conn, user_id, by_admin=False):
    """Take an account out of pending deletion and say so by email. No commit.

    Returns whether it was pending. The email is queued after is_active is back
    to 1: account_restored is not a kind that goes to inactive accounts.
    """
    restored = conn.execute(
        'UPDATE users SET is_active = 1, deletion_requested_at = NULL, purge_after = NULL '
        'WHERE id = ? AND is_active = 0 AND deletion_requested_at IS NOT NULL',
        (user_id,),
    ).rowcount > 0
    if restored:
        mailer.enqueue_for_user(conn, 'account_restored', user_id, {'by_admin': by_admin})
    return restored


def purge_date_label(stamp):
    """"January 20, 2027" for a stored UTC stamp, as the recovery page writes it."""
    moment = _parse(stamp)
    return f'{moment:%B} {moment.day}, {moment:%Y}' if moment else ''


def _login_url():
    return f'{mailer.app_url()}/login'


# --- deleting ------------------------------------------------------------------------

@account_bp.route('/api/account/delete', methods=['POST'])
@_auth
def request_deletion():
    """Schedule this account for deletion. Needs the password and the username typed out."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    password = data.get('password') if isinstance(data.get('password'), str) else ''
    confirm = str(data.get('confirm') or '').strip()
    user_id = session['user_id']
    ip = security.client_ip()

    conn = _get_db()
    try:
        user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
        # The same limit as sign-in, against the same username: this endpoint
        # checks a password, so it must not be a way around that limit.
        retry_after = security.login_retry_after(conn, user['username'], ip)
        if retry_after:
            return security.rate_limit_response(retry_after)
        if not password or not check_password_hash(user['password_hash'], password):
            security.record_login_failure(conn, user['username'], ip)
            conn.commit()
            return jsonify({'success': False, 'error': 'wrong_password',
                            'message': 'That password is not right.'}), 400
        if confirm.lower() != user['username'].lower():
            return jsonify({'success': False, 'error': 'confirm_mismatch',
                            'message': f"Type your username, {user['username']}, to confirm."}), 400
        if user['is_admin']:
            admins = conn.execute(
                'SELECT COUNT(*) FROM users WHERE is_admin = 1 AND is_active = 1').fetchone()[0]
            if admins <= 1:
                return jsonify({'success': False, 'error': 'last_admin',
                                'message': 'You are the only admin. Make someone else an admin '
                                           'before deleting this account.'}), 400

        now = now_utc()
        purge_after = now + timedelta(days=RECOVERY_DAYS)
        conn.execute(
            'UPDATE users SET is_active = 0, deletion_requested_at = ?, purge_after = ?, '
            'session_version = session_version + 1 WHERE id = ?',
            (_stamp(now), _stamp(purge_after), user_id),
        )
        # Connected apps end for good: restoring the account does not bring
        # them back, the same rule as suspension.
        mcp_auth.revoke_all(conn, user_id)
        mailer.enqueue_for_user(conn, 'deletion_scheduled', user_id, {
            'purge_date': purge_date_label(_stamp(purge_after)),
            'recovery_days': RECOVERY_DAYS, 'login_url': _login_url(),
        }, dedupe_key=f'deletion-scheduled:{user_id}:{_stamp(purge_after)}')
        security.clear_login_failures(conn, user['username'], ip)
        conn.commit()
    finally:
        conn.close()

    session.clear()
    log.info('account %s scheduled for deletion on %s', user_id, _stamp(purge_after))
    return jsonify({'success': True, 'purge_after': _stamp(purge_after),
                    'recovery_days': RECOVERY_DAYS, 'redirect': '/login?deleted=1'})


# --- recovering ---------------------------------------------------------------------

@account_bp.route('/account/recovery', methods=['GET'])
def recovery_page():
    conn = _get_db()
    try:
        user = _recovery_user(conn)
    finally:
        conn.close()
    if not user:
        session.pop('recovery_user_id', None)
        session.pop('recovery_version', None)
        return redirect(url_for('login'))
    purge_after = _parse(user['purge_after'])
    # Rounded up: a window that ends in 29 days and 23 hours is "30 days left".
    days_left = max(0, -(-int((purge_after - now_utc()).total_seconds()) // 86400)) if purge_after else 0
    return render_template(
        'account_recovery.html',
        username=user['username'],
        purge_date=f'{purge_after:%B} {purge_after.day}, {purge_after:%Y}' if purge_after else '',
        days_left=days_left,
    )


@account_bp.route('/account/recovery/restore', methods=['POST'])
def recovery_restore():
    conn = _get_db()
    try:
        user = _recovery_user(conn)
        if not user:
            return redirect(url_for('login'))
        restore(conn, user['id'])
        conn.commit()
        user = conn.execute('SELECT * FROM users WHERE id = ?', (user['id'],)).fetchone()
    finally:
        conn.close()

    session.clear()
    session['user_id'] = user['id']
    session['username'] = user['username']
    session['is_admin'] = bool(user['is_admin'])
    session['session_version'] = user['session_version']
    log.info('account %s restored by its owner', user['id'])
    return redirect('/')


# --- exporting ------------------------------------------------------------------------

@account_bp.route('/api/account/export', methods=['GET'])
def export_data():
    """The whole account as a ZIP. Signed in, or on the recovery page."""
    conn = _get_db()
    try:
        user = _signed_in_user(conn) or _recovery_user(conn)
        if not user:
            return jsonify({'success': False, 'error': 'unauthorized',
                            'message': 'Sign in to download your data.'}), 401

        now = now_utc()
        previous = user['last_export_at']
        claimed = conn.execute(
            'UPDATE users SET last_export_at = ? WHERE id = ? '
            'AND (last_export_at IS NULL OR last_export_at <= ?)',
            (_stamp(now), user['id'], _stamp(now - timedelta(seconds=EXPORT_COOLDOWN_SECONDS))),
        ).rowcount
        conn.commit()
        if not claimed:
            last = _parse(previous) or now
            wait = max(1, int(EXPORT_COOLDOWN_SECONDS - (now - last).total_seconds()))
            response = jsonify({'success': False, 'error': 'rate_limited',
                                'message': f'You just downloaded your data. Try again in about '
                                           f'{max(1, round(wait / 60))} minute(s).',
                                'retry_after': wait})
            response.status_code = 429
            response.headers['Retry-After'] = str(wait)
            return response

        try:
            archive, filename = data_export.build_archive(
                conn, user['id'], streaks=_streaks(conn, user['id']), now=now)
        except Exception:
            # Give the cooldown back: a failure should not cost a retry.
            conn.execute('UPDATE users SET last_export_at = ? WHERE id = ?', (previous, user['id']))
            conn.commit()
            raise
    finally:
        conn.close()

    archive.seek(0, os.SEEK_END)
    size = archive.tell()
    archive.seek(0)
    response = Response(wrap_file(request.environ, archive), mimetype='application/zip',
                        direct_passthrough=True)
    response.headers['Content-Length'] = str(size)
    response.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.headers['Cache-Control'] = 'no-store'
    return response


# --- the admin's view -----------------------------------------------------------------

@account_bp.route('/api/admin/account-deletions', methods=['GET'])
@_admin
def pending_deletions():
    conn = _get_db()
    try:
        rows = conn.execute(
            'SELECT id, username, email, created_at, deletion_requested_at, purge_after '
            'FROM users WHERE is_active = 0 AND deletion_requested_at IS NOT NULL '
            'ORDER BY purge_after').fetchall()
    finally:
        conn.close()
    return jsonify([dict(row) for row in rows])


@account_bp.route('/api/admin/users/<int:user_id>/restore', methods=['POST'])
@_admin
def admin_restore(user_id):
    conn = _get_db()
    try:
        restored = restore(conn, user_id, by_admin=True)
        conn.commit()
    finally:
        conn.close()
    if not restored:
        return jsonify({'success': False, 'message': 'That account is not pending deletion.'}), 404
    log.info('account %s restored by an admin', user_id)
    return jsonify({'success': True})


# --- the purge ------------------------------------------------------------------------

def _acquire(conn, holder):
    acquired = conn.execute(
        'INSERT INTO job_leases (name, holder, expires_at) '
        "VALUES (?, ?, datetime('now', ?)) "
        'ON CONFLICT(name) DO UPDATE SET holder = excluded.holder, expires_at = excluded.expires_at '
        "WHERE job_leases.expires_at < datetime('now') OR job_leases.holder = excluded.holder",
        (LEASE_NAME, holder, f'+{LEASE_SECONDS} seconds'),
    ).rowcount
    conn.commit()
    return bool(acquired)


def _release(conn, holder):
    conn.execute('DELETE FROM job_leases WHERE name = ? AND holder = ?', (LEASE_NAME, holder))
    conn.commit()


_PURGE_DUE = ('SELECT id FROM users WHERE is_active = 0 AND deletion_requested_at IS NOT NULL '
              'AND purge_after IS NOT NULL AND purge_after <= ?')

# Pending deletion, a confirmed address, purge inside the week, and no reminder
# queued for this request yet. The outbox check keeps the hourly look cheap;
# the dedupe key is what actually guarantees once.
_REMINDER_DUE = (
    'SELECT id, purge_after FROM users WHERE is_active = 0 AND deletion_requested_at IS NOT NULL '
    'AND email_verified_at IS NOT NULL AND purge_after > ? AND purge_after <= ? '
    "AND NOT EXISTS (SELECT 1 FROM email_outbox o WHERE o.dedupe_key = "
    "'deletion-reminder:' || users.id || ':' || users.purge_after)")


def reminder_key(user_id, purge_after):
    return f'deletion-reminder:{user_id}:{purge_after}'


def _reminders_due(conn, now):
    return conn.execute(_REMINDER_DUE + ' ORDER BY id',
                        (_stamp(now), _stamp(now + timedelta(days=REMINDER_DAYS)))).fetchall()


def send_reminders(conn, now):
    """Queue the week-left reminder for each account that is due one. No commit."""
    queued = 0
    for row in _reminders_due(conn, now):
        if mailer.enqueue_for_user(conn, 'deletion_reminder', row['id'], {
            'purge_date': purge_date_label(row['purge_after']), 'login_url': _login_url(),
        }, dedupe_key=reminder_key(row['id'], row['purge_after'])):
            queued += 1
    return queued


def _anything_due(conn, now):
    return bool(conn.execute(_PURGE_DUE + ' LIMIT 1', (_stamp(now),)).fetchone()
                or _reminders_due(conn, now)
                or account_requests.prune_due(conn, now.astimezone(timezone.utc).replace(tzinfo=None)))


def run_due(get_db_connection, purge_account, now=None, holder=None):
    """The hourly pass: reminders, request retention, then the purge.

    Returns the ids purged, or None if another worker holds the lease.

    Idempotent and cheap when there is nothing to do: a few indexed SELECTs.
    Each account is its own transaction, so a failure part-way leaves the others
    done and this one intact to retry next time. The condition is re-checked
    inside the delete's transaction so an account restored a moment ago is
    never purged.
    """
    now = now or now_utc()
    holder = holder or f'{os.getpid()}-{uuid.uuid4().hex[:8]}'
    conn = get_db_connection()
    acquired = False
    try:
        if not _anything_due(conn, now):
            return []
        acquired = _acquire(conn, holder)
        if not acquired:
            return None
        for step, work in (('reminders', lambda: send_reminders(conn, now)),
                           ('request retention',
                            lambda: account_requests.prune(conn, now.astimezone(timezone.utc).replace(tzinfo=None)))):
            try:
                work()
                conn.commit()
            except Exception:  # noqa: BLE001 - one step must not stop the purge
                conn.rollback()
                log.exception('account job: %s failed', step)
        purged = []
        for (user_id,) in conn.execute(_PURGE_DUE + ' ORDER BY id', (_stamp(now),)).fetchall():
            try:
                still_due = conn.execute(_PURGE_DUE + ' AND id = ?', (_stamp(now), user_id)).fetchone()
                if still_due:
                    email = conn.execute('SELECT email FROM users WHERE id = ?', (user_id,)).fetchone()[0]
                    account_requests.forget_address(conn, email)
                    purge_account(conn, user_id)
                    conn.commit()
                    purged.append(user_id)
            except Exception:  # noqa: BLE001 - one account must not stop the rest
                conn.rollback()
                log.exception('account purge: user %s failed', user_id)
        if purged:
            log.info('account purge: deleted %s account(s) after %s days', len(purged), RECOVERY_DAYS)
        return purged
    finally:
        try:
            if acquired:
                _release(conn, holder)
        finally:
            conn.close()


def start(get_db_connection, purge_account):
    """Start the hourly check in this process. Idempotent.

    Called from Gunicorn's post_fork, like the weekly reviews: one thread per
    worker, a lease so only one purges. NEURAL_LOG_ACCOUNT_PURGE=0 turns it off.
    """
    global _started
    if os.environ.get('NEURAL_LOG_ACCOUNT_PURGE', '1') == '0':
        return
    with _start_lock:
        if _started:
            return
        _started = True

    holder = f'{os.getpid()}-{uuid.uuid4().hex[:8]}'

    def loop():
        stop = threading.Event()
        stop.wait(random.uniform(30, 120))
        while True:
            try:
                run_due(get_db_connection, purge_account, holder=holder)
            except Exception:  # noqa: BLE001 - the thread must outlive one bad hour
                log.exception('account purge: check failed')
            stop.wait(POLL_SECONDS)

    threading.Thread(target=loop, name='account-purge', daemon=True).start()
