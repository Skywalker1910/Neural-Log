"""Devices: the device each admin is enrolled to, and every device seen.

Read-only on purpose. Enrolling or moving a device is `admin.cli
enroll-device` over SSH (docs/admin/ADMIN-CENTER.md): if a page could do it,
a stolen session could add a device of its own.
"""
from datetime import timedelta

from flask import g, jsonify

from admin import auth
from admin.server import db

REFUSALS_SHOWN = 20
SEEN_SHOWN = 50


def _tail(fingerprint):
    return (fingerprint or '')[-8:] or None


def register(app):

    @app.route('/api/admin/devices')
    @auth.admin_required
    def admin_devices():
        moment = auth.now()
        live = auth.stamp(moment)
        idle = auth.stamp(moment - timedelta(minutes=auth.IDLE_MINUTES))
        month = auth.stamp(moment - timedelta(days=30))
        conn = db()
        try:
            admins = conn.execute(
                'SELECT id, username, device_fingerprint, device_label, device_enrolled_at, disabled_at, '
                'last_login_at FROM admins ORDER BY username').fetchall()
            active = {row['admin_id']: row['n'] for row in conn.execute(
                'SELECT admin_id, COUNT(*) AS n FROM admin_sessions WHERE revoked_at IS NULL '
                'AND expires_at > ? AND last_seen_at > ? GROUP BY admin_id', (live, idle))}
            # One row per device that has had a session, with its latest one's details.
            seen = conn.execute(
                'SELECT s.device_fingerprint AS fingerprint, MIN(s.created_at) AS first_seen, '
                'MAX(s.last_seen_at) AS last_seen, COUNT(*) AS sessions, '
                '(SELECT ip FROM admin_sessions l WHERE l.device_fingerprint = s.device_fingerprint '
                ' ORDER BY l.last_seen_at DESC, l.id DESC LIMIT 1) AS last_ip, '
                '(SELECT user_agent FROM admin_sessions l WHERE l.device_fingerprint = s.device_fingerprint '
                ' ORDER BY l.last_seen_at DESC, l.id DESC LIMIT 1) AS last_user_agent '
                'FROM admin_sessions s WHERE s.device_fingerprint IS NOT NULL '
                'GROUP BY s.device_fingerprint ORDER BY last_seen DESC LIMIT ?', (SEEN_SHOWN,)).fetchall()
            refused_count = conn.execute(
                "SELECT COUNT(*) FROM admin_login_attempts WHERE reason = 'device' AND created_at > ?",
                (month,)).fetchone()[0]
            refused = conn.execute(
                "SELECT username, ip, created_at FROM admin_login_attempts WHERE reason = 'device' "
                'ORDER BY created_at DESC, id DESC LIMIT ?', (REFUSALS_SHOWN,)).fetchall()
        finally:
            conn.close()

        enrolled_to = {row['device_fingerprint']: row for row in admins if row['device_fingerprint']}
        presented = auth.presented_fingerprint()
        mine = g.admin['device_fingerprint'] or ''

        return jsonify({
            'device_check': auth.device_check_enabled(),
            'this_device': {
                'fingerprint': presented or None,
                'label': g.admin['device_label'],
                'enrolled': bool(presented and mine and presented == mine),
                'certificate': auth.presented_certificate(),
            },
            'enrolled': [{
                'admin': row['username'],
                'you': row['id'] == g.admin['id'],
                'label': row['device_label'],
                'fingerprint': row['device_fingerprint'],
                'enrolled_at': auth.iso(row['device_enrolled_at']),
                'last_login_at': auth.iso(row['last_login_at']),
                'disabled': row['disabled_at'] is not None,
                'active_sessions': active.get(row['id'], 0),
            } for row in admins],
            'seen': [{
                'fingerprint': row['fingerprint'],
                'fingerprint_tail': _tail(row['fingerprint']),
                'enrolled_for': enrolled_to[row['fingerprint']]['username'] if row['fingerprint'] in enrolled_to else None,
                'label': enrolled_to[row['fingerprint']]['device_label'] if row['fingerprint'] in enrolled_to else None,
                'current': row['fingerprint'] == presented,
                'first_seen': auth.iso(row['first_seen']),
                'last_seen': auth.iso(row['last_seen']),
                'sessions': row['sessions'],
                'last_ip': row['last_ip'],
                'last_user_agent': row['last_user_agent'],
            } for row in seen],
            'refused': {
                'last_30_days': refused_count,
                'recent': [{'username': row['username'], 'ip': row['ip'], 'at': auth.iso(row['created_at'])}
                           for row in refused],
            },
        })
