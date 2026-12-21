"""Overview and System: how the deployment is, and what needs attention.

`/api/admin/stats` is the old page's numbers, kept for the Workspace view;
`/api/admin/overview` is the front page; `/api/admin/system` is the machinery
(database, migrations, backups, configuration - by name, never by value).
"""
import os
import platform
import sqlite3
from datetime import timedelta
from pathlib import Path

from flask import jsonify

import security
from admin import auth
from admin.server import core, db


JOB_LABELS = {
    'weekly_reviews': 'Weekly letters and Sunday reviews',
    'email_outbox': 'Email sender',
    'account_purge': 'Account purge and reminders',
    'pulse_notes': 'Pulse notes',
}

# Settings whose presence matters. Only whether each is set is ever reported.
CONFIG_NAMES = (
    'SECRET_KEY', 'NEURAL_LOG_DOMAIN', 'PUBLIC_URL', 'REGISTRATION_MODE', 'REGISTRATION_CODE',
    'OPENAI_API_KEY', 'NEURAL_LOG_SMTP_HOST', 'NEURAL_LOG_SMTP_USER', 'NEURAL_LOG_SMTP_PASSWORD',
    'NEURAL_LOG_EMAIL_DOMAIN', 'PULSE_VAPID_PUBLIC_KEY', 'PULSE_VAPID_PRIVATE_KEY', 'NEURAL_LOG_ADMIN_KEY',
    'NEURAL_LOG_ADMIN_HOST', 'NEURAL_LOG_ADMIN_DEVICE_CHECK',
)


def _count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def _accounts(conn):
    return {
        'total': _count(conn, 'SELECT COUNT(*) FROM users'),
        'synthetic': _count(conn, 'SELECT COUNT(*) FROM users WHERE is_synthetic = 1'),
        'active': _count(conn, 'SELECT COUNT(*) FROM users WHERE is_active = 1'),
        'active_this_week': _count(conn, "SELECT COUNT(DISTINCT user_id) FROM daily_log "
                                         "WHERE date >= date('now', '-6 days')"),
        'pending_deletion': _count(conn, 'SELECT COUNT(*) FROM users WHERE is_active = 0 '
                                         'AND deletion_requested_at IS NOT NULL'),
    }


def _file_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def register(app):

    @app.route('/api/admin/stats')
    @auth.admin_required
    def admin_stats():
        conn = db()
        try:
            accounts = _accounts(conn)
            payload = {
                'accounts': {key: accounts[key] for key in ('total', 'synthetic', 'active', 'active_this_week')},
                'logging': {'activities': _count(conn, 'SELECT COUNT(*) FROM activities'),
                            'days': _count(conn, 'SELECT COUNT(*) FROM daily_log')},
                'features': {
                    'workouts': _count(conn, 'SELECT COUNT(*) FROM workout_sessions'),
                    'meals': _count(conn, 'SELECT COUNT(*) FROM food_entries'),
                    'learning_sessions': _count(conn, 'SELECT COUNT(*) FROM learning_sessions'),
                    'goals': _count(conn, 'SELECT COUNT(*) FROM goals'),
                    'habits': _count(conn, 'SELECT COUNT(*) FROM habits WHERE is_core = 0'),
                },
                'registration_mode': security.registration_mode(),
                'database_integrity': conn.execute('PRAGMA quick_check').fetchone()[0],
            }
        finally:
            conn.close()
        payload.update({'version': core().__version__, 'commit': core().__commit__, 'backup': core().read_backup_status()})
        return jsonify(payload)

    @app.route('/api/admin/overview')
    @auth.admin_required
    def admin_overview():
        week_ahead = (auth.now() + timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S')
        conn = db()
        try:
            accounts = _accounts(conn)
            attention = {
                'pending_requests': _count(conn, "SELECT COUNT(*) FROM account_requests WHERE status = 'pending'"),
                'failed_email': _count(conn, "SELECT COUNT(*) FROM email_outbox WHERE status = 'failed'"),
                'queued_email': _count(conn, "SELECT COUNT(*) FROM email_outbox WHERE status = 'queued'"),
                'purging_within_7_days': _count(conn, 'SELECT COUNT(*) FROM users WHERE is_active = 0 AND '
                                                      'deletion_requested_at IS NOT NULL AND purge_after <= ?',
                                                (week_ahead,)),
            }
            jobs = [{'name': row['name'], 'label': JOB_LABELS.get(row['name'], row['name']),
                     'holder': row['holder'], 'expires_at': row['expires_at']}
                    for row in conn.execute('SELECT name, holder, expires_at FROM job_leases ORDER BY name')]
            integrity = conn.execute('PRAGMA quick_check').fetchone()[0]
        finally:
            conn.close()
        attention['backup'] = core().read_backup_status()
        return jsonify({'version': core().__version__, 'commit': core().__commit__,
                        'registration_mode': security.registration_mode(), 'database_integrity': integrity,
                        'accounts': accounts, 'attention': attention, 'jobs': jobs})

    @app.route('/api/admin/system')
    @auth.admin_required
    def admin_system():
        database = Path(core().DATABASE)
        applied_files = sorted(p.stem for p in (Path(core().__file__).resolve().parent / 'migrations').glob('*.sql'))
        conn = db()
        try:
            applied = [row[0] for row in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]
            integrity = conn.execute('PRAGMA integrity_check').fetchone()[0]
            tables = []
            # A full-text index is one virtual table over several shadow tables
            # (journal_fts_data, _idx, ...): list the index, not its innards.
            virtual = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL TABLE%'")]
            for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                        "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
                if any(name.startswith(f'{table}_') for table in virtual):
                    continue
                tables.append({'name': name, 'rows': _count(conn, f'SELECT COUNT(*) FROM "{name}"')})
        finally:
            conn.close()
        applied_set = set(applied)
        return jsonify({
            'version': core().__version__, 'commit': core().__commit__,
            'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version,
            'database': {'size_bytes': _file_size(database), 'wal_bytes': _file_size(f'{database}-wal'),
                         'integrity': integrity},
            'migrations': {'applied': len(applied), 'latest': applied[-1] if applied else None,
                           'pending': [name for name in applied_files if name not in applied_set]},
            'backup': core().read_backup_status(),
            'config': [{'name': name, 'set': bool((os.environ.get(name) or '').strip())} for name in CONFIG_NAMES],
            'tables': tables,
        })
