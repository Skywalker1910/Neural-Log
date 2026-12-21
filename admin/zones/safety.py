"""Security: the audit log, sign-in failures, connected apps and admin sessions."""
import json
from datetime import timedelta

from flask import g, jsonify, request

import mcp_auth
import security
from admin import auth
from admin.server import db


def _limit(default=100, high=500):
    try:
        return max(1, min(high, int(request.args.get('limit', default))))
    except (TypeError, ValueError):
        return default


def register(app):

    @app.route('/api/admin/security/audit')
    @auth.admin_required
    def admin_audit():
        params = []
        where = ''
        before = request.args.get('before')
        if before and before.isdigit():
            where = 'WHERE a.id < ?'
            params.append(int(before))
        params.append(_limit())
        conn = db()
        try:
            rows = conn.execute(
                'SELECT a.*, admins.username AS admin FROM admin_audit a '
                f'LEFT JOIN admins ON admins.id = a.admin_id {where} ORDER BY a.id DESC LIMIT ?',
                params).fetchall()
        finally:
            conn.close()
        entries = []
        for row in rows:
            entry = dict(row)
            try:
                entry['detail'] = json.loads(entry['detail'] or '{}')
            except ValueError:
                entry['detail'] = {}
            entry['created_at'] = auth.iso(entry['created_at'])
            entries.append(entry)
        return jsonify({'entries': entries, 'next_before': entries[-1]['id'] if len(entries) == params[-1] else None})

    @app.route('/api/admin/security/sign-ins')
    @auth.admin_required
    def admin_sign_ins():
        since = auth.stamp(auth.now() - timedelta(hours=24))
        conn = db()
        try:
            app_failures = conn.execute(
                'SELECT username, ip, COUNT(*) AS attempts, MAX(attempted_at) AS last_at FROM login_attempts '
                'WHERE attempted_at > ? GROUP BY username, ip ORDER BY last_at DESC LIMIT 200',
                (since,)).fetchall()
            locked = []
            window = auth.stamp(auth.now() - timedelta(seconds=security.LOCKOUT_WINDOW_SECONDS))
            for row in conn.execute('SELECT username, COUNT(*) AS n FROM login_attempts WHERE attempted_at > ? '
                                    'GROUP BY username HAVING n >= ?',
                                    (window, security.MAX_FAILURES_PER_USERNAME)):
                locked.append({'username': row['username'], 'ip': None,
                               'retry_after': security.login_retry_after(conn, row['username'], '')})
            for row in conn.execute('SELECT ip, COUNT(*) AS n FROM login_attempts WHERE attempted_at > ? '
                                    'GROUP BY ip HAVING n >= ?', (window, security.MAX_FAILURES_PER_IP)):
                locked.append({'username': None, 'ip': row['ip'],
                               'retry_after': security.login_retry_after(conn, '', row['ip'])})
            admin_failures = conn.execute(
                'SELECT username, ip, reason, created_at FROM admin_login_attempts WHERE created_at > ? '
                'ORDER BY id DESC LIMIT 200', (since,)).fetchall()
        finally:
            conn.close()
        return jsonify({
            'app_failures': [dict(row) for row in app_failures],
            'locked': locked,
            'admin_failures': [{**dict(row), 'created_at': auth.iso(row['created_at'])} for row in admin_failures],
        })

    @app.route('/api/admin/security/connections')
    @auth.admin_required
    def admin_connections():
        conn = db()
        try:
            rows = conn.execute(
                'SELECT g.id, g.user_id, u.username, g.app AS client_name, g.scope, g.created_at, g.last_used_at '
                'FROM oauth_grants g JOIN users u ON u.id = g.user_id WHERE g.revoked_at IS NULL '
                'ORDER BY COALESCE(g.last_used_at, g.created_at) DESC').fetchall()
        finally:
            conn.close()
        return jsonify({'connections': [dict(row) for row in rows]})

    @app.route('/api/admin/security/connections/<int:grant_id>/revoke', methods=['POST'])
    @auth.confirm_required
    def admin_revoke_connection(grant_id):
        conn = db()
        try:
            if not conn.execute('SELECT 1 FROM oauth_grants WHERE id = ? AND revoked_at IS NULL',
                                (grant_id,)).fetchone():
                return jsonify({'success': False, 'message': 'That connection is already gone.'}), 404
            mcp_auth.revoke_grant(conn, grant_id)
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True})

    @app.route('/api/admin/security/sessions')
    @auth.admin_required
    def admin_sessions():
        moment = auth.stamp(auth.now())
        idle = auth.stamp(auth.now() - timedelta(minutes=auth.IDLE_MINUTES))
        conn = db()
        try:
            rows = conn.execute(
                'SELECT s.*, admins.username AS admin, admins.device_label FROM admin_sessions s '
                'JOIN admins ON admins.id = s.admin_id WHERE s.revoked_at IS NULL AND s.expires_at > ? '
                'AND s.last_seen_at > ? ORDER BY s.last_seen_at DESC', (moment, idle)).fetchall()
        finally:
            conn.close()
        return jsonify({'sessions': [{
            'id': row['id'], 'admin': row['admin'], 'device_label': row['device_label'],
            'fingerprint_tail': (row['device_fingerprint'] or '')[-8:] or None,
            'ip': row['ip'], 'user_agent': row['user_agent'],
            'created_at': auth.iso(row['created_at']), 'last_seen_at': auth.iso(row['last_seen_at']),
            'expires_at': auth.iso(row['expires_at']), 'current': row['id'] == g.admin_session['id'],
        } for row in rows]})

    @app.route('/api/admin/security/sessions/<int:session_id>/revoke', methods=['POST'])
    @auth.admin_required
    def admin_revoke_session(session_id):
        conn = db()
        try:
            revoked = conn.execute('UPDATE admin_sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL',
                                   (auth.stamp(auth.now()), session_id)).rowcount
            conn.commit()
        finally:
            conn.close()
        if not revoked:
            return jsonify({'success': False, 'message': 'That session has already ended.'}), 404
        return jsonify({'success': True})
