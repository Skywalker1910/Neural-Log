"""People: every account, its state, and what an admin may do to it.

Carried over from the old /admin page: the list, suspend and reactivate,
restore from pending deletion, set a password, delete. New: a person's detail
(email, connected apps, failed sign-ins, how much they have logged) and
"send a reset email", which is how a password should normally be reset - the
admin never learns it. Setting one by hand stays, behind a fresh code, for
accounts with no confirmed address.

There is no "make admin" any more: admins are not users.
"""
from datetime import timedelta

from flask import jsonify, request

import account_api
import account_email
import mailer
import mcp_auth
import security
from admin import auth
from admin.server import core, db


LIST_SQL = '''
    SELECT users.id, users.username, users.email, users.email_verified_at, users.is_active,
           users.leaderboard_opt_out, users.is_synthetic, users.created_at,
           users.deletion_requested_at, users.purge_after,
           (SELECT COUNT(*) FROM activities WHERE user_id = users.id) AS activity_count,
           (SELECT COUNT(*) FROM daily_log WHERE user_id = users.id) AS logged_days,
           (SELECT MAX(date) FROM daily_log WHERE user_id = users.id) AS last_logged_on,
           COALESCE((SELECT SUM(total_xp) FROM daily_xp WHERE user_id = users.id), 0) AS total_xp
    FROM users
'''


def _user_payload(row):
    user = dict(row)
    for key in ('is_active', 'leaderboard_opt_out', 'is_synthetic'):
        user[key] = bool(user[key])
    user['email_confirmed'] = bool(user.pop('email_verified_at', None))
    user['pending_deletion'] = bool(user.get('deletion_requested_at')) and not user['is_active']
    return user


def _missing():
    return jsonify({'success': False, 'message': 'User not found'}), 404


def register(app):

    @app.route('/api/admin/users')
    @auth.admin_required
    def admin_users():
        conn = db()
        try:
            rows = conn.execute(LIST_SQL + ' ORDER BY users.is_active DESC, users.created_at DESC').fetchall()
        finally:
            conn.close()
        return jsonify([_user_payload(row) for row in rows])

    @app.route('/api/admin/users/<int:user_id>')
    @auth.admin_required
    def admin_user_detail(user_id):
        conn = db()
        try:
            row = conn.execute(LIST_SQL + ' WHERE users.id = ?', (user_id,)).fetchone()
            if row is None:
                return _missing()
            account = conn.execute('SELECT username, email, email_verified_at FROM users WHERE id = ?',
                                   (user_id,)).fetchone()
            connections = conn.execute(
                'SELECT id, app AS client_name, scope, created_at, last_used_at FROM oauth_grants '
                'WHERE user_id = ? AND revoked_at IS NULL ORDER BY created_at DESC', (user_id,)).fetchall()
            since = (auth.now() - timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
            failures = conn.execute('SELECT COUNT(*) FROM login_attempts WHERE username = ? AND attempted_at > ?',
                                    (account['username'], since)).fetchone()[0]
            counts = {
                'activities': row['activity_count'],
                'logged_days': row['logged_days'],
                'workouts': conn.execute('SELECT COUNT(*) FROM workout_sessions WHERE user_id = ?',
                                         (user_id,)).fetchone()[0],
                'meals': conn.execute('SELECT COUNT(*) FROM food_entries WHERE user_id = ?',
                                      (user_id,)).fetchone()[0],
            }
            preferences = mailer.preferences(conn, user_id)
        finally:
            conn.close()
        user = _user_payload(row)
        return jsonify({
            'user': user,
            'email': {'address': account['email'], 'verified_at': account['email_verified_at'],
                      'preferences': preferences},
            'deletion': {'scheduled_for': row['purge_after']} if user['pending_deletion'] else None,
            'connections': [dict(item) for item in connections],
            'failed_sign_ins_24h': failures,
            'counts': counts,
        })

    @app.route('/api/admin/users/<int:user_id>/toggle-active', methods=['POST'])
    @auth.admin_required
    def admin_toggle_active(user_id):
        """Suspend (needs a fresh code) or reactivate an account."""
        conn = db()
        try:
            user = conn.execute('SELECT is_active FROM users WHERE id = ?', (user_id,)).fetchone()
            if not user:
                return _missing()
            new_active = 0 if user['is_active'] else 1
            if not new_active and not auth.stepped_up(auth.g.admin_session):
                return auth.needs_confirmation()
            # Turning on an account that asked to be deleted is a restore (the
            # deletion request is cleared and account_restored emailed).
            if not (new_active and account_api.restore(conn, user_id, by_admin=True)):
                conn.execute('UPDATE users SET is_active = ? WHERE id = ?', (new_active, user_id))
            if not new_active:
                # Suspension signs the account out everywhere and ends every
                # connected app for good, so reactivating brings neither back.
                core()._bump_session_version(conn, user_id)
                mcp_auth.revoke_all(conn, user_id)
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'is_active': bool(new_active)})

    @app.route('/api/admin/users/<int:user_id>/restore', methods=['POST'])
    @auth.admin_required
    def admin_restore(user_id):
        conn = db()
        try:
            restored = account_api.restore(conn, user_id, by_admin=True)
            conn.commit()
        finally:
            conn.close()
        if not restored:
            return jsonify({'success': False, 'message': 'That account is not pending deletion.'}), 404
        return jsonify({'success': True})

    @app.route('/api/admin/users/<int:user_id>/send-reset', methods=['POST'])
    @auth.admin_required
    def admin_send_reset(user_id):
        conn = db()
        try:
            user = conn.execute('SELECT id, is_active FROM users WHERE id = ?', (user_id,)).fetchone()
            if not user:
                return _missing()
            address = mailer.confirmed_address(conn, user_id)
            if not address:
                return jsonify({'success': False, 'message': 'This account has no confirmed email address. '
                                'Set a password instead.'}), 400
            if not user['is_active']:
                return jsonify({'success': False, 'message': 'Reactivate the account first.'}), 400
            queued = account_email.send_reset(conn, user_id, address)
            conn.commit()
        finally:
            conn.close()
        if not queued:
            return jsonify({'success': False, 'message': 'The email could not be queued (the address may be '
                            'on the do-not-send list).'}), 409
        return jsonify({'success': True, 'to': account_email.mask_address(address)})

    @app.route('/api/admin/users/<int:user_id>/reset-password', methods=['POST'])
    @auth.confirm_required
    def admin_set_password(user_id):
        data = request.get_json(silent=True)
        new_password = (data or {}).get('new_password', '') if isinstance(data, dict) else ''
        problem = security.password_problem(new_password)
        if problem:
            return jsonify({'success': False, 'message': problem}), 400
        conn = db()
        try:
            if not conn.execute('SELECT 1 FROM users WHERE id = ?', (user_id,)).fetchone():
                return _missing()
            conn.execute('UPDATE users SET password_hash = ? WHERE id = ?',
                         (core().generate_password_hash(new_password), user_id))
            # A reset is for an account that may be in the wrong hands: sign it out.
            core()._bump_session_version(conn, user_id)
            account_email.notify_password_changed(conn, user_id, 'by an administrator')
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True})

    @app.route('/api/admin/users/<int:user_id>', methods=['DELETE'])
    @auth.confirm_required
    def admin_delete_user(user_id):
        conn = db()
        try:
            if not conn.execute('SELECT 1 FROM users WHERE id = ?', (user_id,)).fetchone():
                return _missing()
            core().purge_account(conn, user_id)
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True})

    @app.route('/api/admin/account-deletions')
    @auth.admin_required
    def admin_pending_deletions():
        conn = db()
        try:
            rows = conn.execute(
                'SELECT id, username, email, created_at, deletion_requested_at, purge_after '
                'FROM users WHERE is_active = 0 AND deletion_requested_at IS NOT NULL '
                'ORDER BY purge_after').fetchall()
        finally:
            conn.close()
        return jsonify([dict(row) for row in rows])
