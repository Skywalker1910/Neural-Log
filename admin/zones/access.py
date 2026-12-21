"""Access: who may join. Account requests, invitations and invite codes.

The request queue and direct invitations came from account_requests.py, invite
codes from app.py; the domain logic (making a code, emailing an invitation,
retention) stays in account_requests.py, which the public request form also
uses. Who decided is recorded by admin id and, for reading history, by name.
"""
import secrets

from flask import jsonify, request

import account_requests as requests_domain
import mailer
import security
from admin import auth
from admin.server import db


def _invite(conn, request_id, name, email):
    """account_requests._invite, attributed to the signed-in admin. No commit."""
    code, emailed = requests_domain._invite(conn, request_id, name, email, auth.actor_id())
    conn.execute('UPDATE account_requests SET decided_by_name = ? WHERE id = ?', (auth.actor_name(), request_id))
    conn.execute('UPDATE invite_codes SET created_by_name = ? WHERE code = ?', (auth.actor_name(), code))
    return code, emailed


def register(app):

    @app.route('/api/admin/account-requests')
    @auth.admin_required
    def admin_list_requests():
        show = request.args.get('status', 'pending')
        where = "WHERE r.status = 'pending'" if show != 'all' else ''
        conn = db()
        try:
            rows = conn.execute(
                'SELECT r.id, r.name, r.email, r.note, r.status, r.created_at, r.decided_at, '
                'r.decided_by_name AS decided_by, ic.code AS invite_code, '
                'redeemer.username AS invite_used_by, ic.revoked AS invite_revoked, '
                'EXISTS (SELECT 1 FROM users u WHERE lower(u.email) = r.email) AS has_account '
                'FROM account_requests r '
                'LEFT JOIN invite_codes ic ON ic.id = r.invite_code_id '
                'LEFT JOIN users redeemer ON redeemer.id = ic.used_by '
                f"{where} ORDER BY (r.status = 'pending') DESC, r.created_at DESC, r.id DESC LIMIT 500"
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
        return jsonify({'requests': items, 'pending': pending, 'retention_days': requests_domain.RETENTION_DAYS})

    @app.route('/api/admin/account-requests/<int:request_id>/approve', methods=['POST'])
    @auth.admin_required
    def admin_approve_request(request_id):
        conn = db()
        try:
            row = requests_domain._pending_request(conn, request_id)
            if not row:
                return jsonify({'success': False, 'message': 'That request is gone.'}), 404
            if row['status'] != 'pending':
                return jsonify({'success': False, 'message': f"That request was already {row['status']}."}), 409
            if requests_domain._has_account(conn, row['email']):
                return jsonify({'success': False, 'message': 'That address already has an account.'}), 409
            code, emailed = _invite(conn, row['id'], row['name'], row['email'])
            conn.commit()
        finally:
            conn.close()
        return requests_domain._reply_invited(code, row['email'], emailed)

    @app.route('/api/admin/account-requests/<int:request_id>/decline', methods=['POST'])
    @auth.admin_required
    def admin_decline_request(request_id):
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        notify = data.get('notify') is True
        conn = db()
        try:
            row = requests_domain._pending_request(conn, request_id)
            if not row:
                return jsonify({'success': False, 'message': 'That request is gone.'}), 404
            if row['status'] != 'pending':
                return jsonify({'success': False, 'message': f"That request was already {row['status']}."}), 409
            conn.execute("UPDATE account_requests SET status = 'declined', decided_at = ?, decided_by = ?, "
                         'decided_by_name = ? WHERE id = ?',
                         (requests_domain._stamp(requests_domain.now_utc()), auth.actor_id(), auth.actor_name(),
                          request_id))
            emailed = False
            if notify:
                emailed = mailer.enqueue(conn, 'request_declined', row['email'], {}) is not None
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'emailed': emailed})

    @app.route('/api/admin/invitations', methods=['POST'])
    @auth.admin_required
    def admin_invite_directly():
        """Invite someone who never filed a request. Recorded as an approved request."""
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        name, problem = requests_domain.clean_name(data.get('name'))
        email, email_problem = requests_domain.clean_email(data.get('email'))
        problem = problem or email_problem
        if problem:
            return jsonify({'success': False, 'message': problem}), 400
        conn = db()
        try:
            if requests_domain._has_account(conn, email):
                return jsonify({'success': False, 'message': 'That address already has an account.'}), 409
            row = conn.execute("SELECT id FROM account_requests WHERE email = ? AND status = 'pending' "
                               'ORDER BY id LIMIT 1', (email,)).fetchone()
            if row:
                conn.execute('UPDATE account_requests SET name = ? WHERE id = ?', (name, row['id']))
                request_id = row['id']
            else:
                request_id = conn.execute(
                    "INSERT INTO account_requests (name, email, status, created_at) VALUES (?, ?, 'pending', ?)",
                    (name, email, requests_domain._stamp(requests_domain.now_utc()))).lastrowid
            code, emailed = _invite(conn, request_id, name, email)
            conn.commit()
        finally:
            conn.close()
        return requests_domain._reply_invited(code, email, emailed)

    @app.route('/api/admin/invite-codes')
    @auth.admin_required
    def admin_list_invite_codes():
        conn = db()
        try:
            rows = conn.execute('''
                SELECT ic.id, ic.code, ic.label, ic.revoked, ic.created_at, ic.used_at,
                       ic.created_by_name AS created_by, redeemer.username AS used_by
                FROM invite_codes ic
                LEFT JOIN users redeemer ON redeemer.id = ic.used_by
                ORDER BY ic.created_at DESC, ic.id DESC
            ''').fetchall()
        finally:
            conn.close()
        return jsonify([dict(row) for row in rows])

    @app.route('/api/admin/invite-codes', methods=['POST'])
    @auth.admin_required
    def admin_create_invite_code():
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        label = (str(data.get('label') or '')).strip()[:160] or None
        code = secrets.token_urlsafe(12)
        conn = db()
        try:
            conn.execute('INSERT INTO invite_codes (code, label, created_by, created_by_name) VALUES (?, ?, ?, ?)',
                         (code, label, auth.actor_id(), auth.actor_name()))
            conn.commit()
        finally:
            conn.close()
        return jsonify({'code': code, 'label': label}), 201

    @app.route('/api/admin/invite-codes/<int:code_id>/revoke', methods=['POST'])
    @auth.admin_required
    def admin_revoke_invite_code(code_id):
        conn = db()
        try:
            row = conn.execute('SELECT used_by FROM invite_codes WHERE id = ?', (code_id,)).fetchone()
            if not row:
                return jsonify({'success': False, 'message': 'Code not found.'}), 404
            if row['used_by'] is not None:
                return jsonify({'success': False, 'message': 'Code has already been used.'}), 400
            conn.execute('UPDATE invite_codes SET revoked = 1 WHERE id = ?', (code_id,))
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True})

    @app.route('/api/admin/registration')
    @auth.admin_required
    def admin_registration():
        return jsonify({'mode': security.registration_mode()})
