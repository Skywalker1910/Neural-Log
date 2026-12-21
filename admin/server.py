"""The admin center's Flask app: `gunicorn admin.server:app`.

Every request passes, in order:

1. **Host.** Only NEURAL_LOG_ADMIN_HOST is served (when set). Caddy routes by
   host already; this is the second lock in case it ever does not.
2. **Device.** With the device check on, a request without an enrolled
   certificate's fingerprint gets 403 `device_required` - before any page,
   form or credential check.
3. **Session.** The cookie's session, if live and on its own device, sets
   `g.admin`. Routes decide what needs one (admin_required) and what needs a
   fresh code as well (confirm_required).
4. **CSRF.** The main app's double-submit check, on this host's own cookie.

After it, every write (and every refusal of one) is written to admin_audit.
"""
import json
import os
import platform
import sqlite3
from pathlib import Path

from flask import Flask, abort, g, jsonify, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

import security
from admin import auth


ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / 'frontend' / 'dist-admin'

# Fields never written to the audit log, whatever the request carried.
REDACT = {'password', 'new_password', 'code', 'current_password', 'token'}
AUDIT_STRING_LIMIT = 200

#: Stricter than the main app's: the admin SPA has no inline scripts and loads
#: nothing from elsewhere. The email preview is an iframe of srcdoc, which
#: inherits this policy - its inline styles are why style-src allows them.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "frame-src 'self' about: data: blob:; frame-ancestors 'none'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'"
)


def admin_host():
    return (os.environ.get('NEURAL_LOG_ADMIN_HOST') or '').strip().lower()


def admin_url():
    host = admin_host()
    if host:
        return f'https://{host}'
    return os.environ.get('NEURAL_LOG_ADMIN_URL', 'http://127.0.0.1:5001').rstrip('/')


def core():
    """The main app's module, as a library: get_db_connection, purge_account and
    friends. Looked up per call rather than bound at import, so whichever copy
    is loaded (tests load a fresh one per test) is the one used."""
    import app
    return app


def db():
    return core().get_db_connection()


def create_app():
    app = Flask('neural_log_admin', static_folder=str(ROOT / 'static'), static_url_path='/static')
    # No Flask session is used - the admin session is its own cookie - but a key
    # keeps Flask from ever signing anything with an empty one.
    app.config['SECRET_KEY'] = security.resolve_secret_key()
    app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024
    if security.IS_PRODUCTION:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.before_request
    def _gate():
        g.admin = None
        g.admin_session = None
        host = admin_host()
        if host and (request.host or '').split(':')[0].lower() != host:
            abort(404)
        if request.path == '/healthz':
            return None
        if auth.device_check_enabled() and not auth.presented_fingerprint():
            return device_refused()
        conn = db()
        try:
            g.admin_session, g.admin = auth.load_session(conn)
        finally:
            conn.close()
        return None

    # The main app's CSRF check, errors and headers, on this app's own cookies.
    security.init_csrf(app)
    security.init_error_handlers(app)

    @app.after_request
    def _audit(response):
        if request.method in security.SAFE_METHODS or not request.path.startswith('/api/admin/'):
            return response
        if request.path == '/api/admin/auth/login':
            return response  # written by the login route, which knows who tried
        try:
            record_audit(request.endpoint or request.path, response.status_code)
        except sqlite3.Error:
            app.logger.exception('Could not write the admin audit entry')
        return response

    security.init_security_headers(app)

    @app.after_request
    def _headers(response):
        # Registered last, so it runs first and setdefault above keeps it.
        response.headers['Content-Security-Policy'] = CONTENT_SECURITY_POLICY
        response.headers['Cache-Control'] = response.headers.get('Cache-Control') or 'no-store'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
        return response

    @app.route('/healthz')
    def healthz():
        return jsonify({'status': 'ok', 'version': core().__version__, 'commit': core().__commit__,
                        'service': 'admin'})

    register_auth_routes(app)

    from admin import zones
    zones.register(app)

    @app.route('/', defaults={'path': ''})
    @app.route('/<path:path>')
    def spa(path):
        if path.startswith('api/'):
            abort(404)
        candidate = (DIST / path).resolve() if path else None
        if candidate and candidate.is_file() and DIST.resolve() in candidate.parents:
            response = send_from_directory(DIST, path)
            if path.startswith('assets/'):
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            return response
        if not (DIST / 'index.html').is_file() and not (DIST / 'admin.html').is_file():
            return ('The admin center has not been built. Run npm run build in frontend/.', 503)
        name = 'admin.html' if (DIST / 'admin.html').is_file() else 'index.html'
        return send_from_directory(DIST, name)

    return app


def device_refused():
    return jsonify({'success': False, 'error': 'device_required',
                    'message': 'This device is not enrolled for the admin center.'}), 403


# --- the audit log --------------------------------------------------------------

def _redacted(value):
    if isinstance(value, dict):
        return {key: ('[redacted]' if key in REDACT else _redacted(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [_redacted(item) for item in value[:20]]
    if isinstance(value, str) and len(value) > AUDIT_STRING_LIMIT:
        return value[:AUDIT_STRING_LIMIT] + '...'
    return value


def record_audit(action, status, admin_id=None, detail=None, target=None):
    body = request.get_json(silent=True) if detail is None else detail
    payload = _redacted(body) if isinstance(body, dict) else {}
    if request.args:
        payload['query'] = _redacted(dict(request.args))
    args = request.view_args or {}
    target_type, target_id = target or (None, None)
    if target is None and args:
        key = next(iter(args))
        target_type, target_id = key.removesuffix('_id'), str(args[key])
    outcome = 'ok' if status < 400 else f'refused {status}'
    if admin_id is None and getattr(g, 'admin', None) is not None:
        admin_id = g.admin['id']
    conn = db()
    try:
        conn.execute('INSERT INTO admin_audit (admin_id, action, target_type, target_id, detail, outcome, ip, '
                     'created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                     (admin_id, action, target_type, target_id, json.dumps(payload, default=str)[:4000],
                      outcome, security.client_ip(), auth.stamp(auth.now())))
        conn.commit()
    finally:
        conn.close()


# --- signing in -----------------------------------------------------------------

def register_auth_routes(app):

    @app.route('/api/admin/auth/session')
    def session_state():
        if g.admin is None:
            return jsonify({'signed_in': False})
        return jsonify(auth.session_payload(g.admin_session, g.admin))

    @app.route('/api/admin/auth/login', methods=['POST'])
    def login():
        data = request.get_json(silent=True)
        data = data if isinstance(data, dict) else {}
        username = str(data.get('username') or '').strip()[:64]
        password = data.get('password') if isinstance(data.get('password'), str) else ''
        code = str(data.get('code') or '')
        ip = security.client_ip()
        conn = db()
        try:
            wait = auth.retry_after(conn, username, ip)
            if wait:
                record_audit('login', 429, detail={'username': username}, target=('admin', username))
                return jsonify({'success': False, 'error': 'rate_limited', 'retry_after': wait,
                                'message': f'Too many attempts. Try again in {max(1, wait // 60)} minutes.'}), 429
            admin = conn.execute('SELECT * FROM admins WHERE username = ? AND disabled_at IS NULL',
                                 (username,)).fetchone()
            # The device first: a certificate that is not this admin's enrolled
            # one never gets as far as a password check.
            if admin is not None and not auth.device_matches(admin['device_fingerprint']):
                auth.record_failure(conn, username, ip, 'device')
                conn.commit()
                record_audit('login', 403, detail={'username': username, 'reason': 'device'},
                             target=('admin', username))
                return device_refused()
            ok = auth.password_ok(admin, password)
            reason = 'password'
            if ok:
                ok = auth.verify_totp(conn, admin, code)
                reason = 'code'
            if not ok:
                auth.record_failure(conn, username, ip, reason if admin is not None else 'unknown')
                conn.commit()
                record_audit('login', 401, detail={'username': username}, target=('admin', username))
                return jsonify({'success': False, 'error': 'invalid',
                                'message': 'That username, password and code do not match.'}), 401
            token, row = auth.start_session(conn, admin)
            conn.commit()
        finally:
            conn.close()
        record_audit('login', 200, admin_id=admin['id'], detail={'username': username},
                     target=('admin', str(admin['id'])))
        return auth.set_cookie(jsonify(auth.session_payload(row, admin)), token)

    @app.route('/api/admin/auth/logout', methods=['POST'])
    def logout():
        if g.admin_session is not None:
            conn = db()
            try:
                conn.execute('UPDATE admin_sessions SET revoked_at = ? WHERE id = ?',
                             (auth.stamp(auth.now()), g.admin_session['id']))
                conn.commit()
            finally:
                conn.close()
        return auth.clear_cookie(jsonify({'success': True}))

    @app.route('/api/admin/auth/confirm', methods=['POST'])
    @auth.admin_required
    def confirm():
        data = request.get_json(silent=True)
        code = str((data or {}).get('code') or '') if isinstance(data, dict) else ''
        conn = db()
        try:
            admin = conn.execute('SELECT * FROM admins WHERE id = ?', (g.admin['id'],)).fetchone()
            if not auth.verify_totp(conn, admin, code):
                auth.record_failure(conn, admin['username'], security.client_ip(), 'step-up')
                conn.commit()
                return jsonify({'success': False, 'error': 'invalid', 'message': 'That code did not work.'}), 400
            until = auth.now() + auth.timedelta(minutes=auth.STEP_UP_MINUTES)
            conn.execute('UPDATE admin_sessions SET stepped_up_until = ? WHERE id = ?',
                         (auth.stamp(until), g.admin_session['id']))
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'stepped_up_until': auth.iso(until)})


def runtime():
    return {'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version}


app = create_app()
