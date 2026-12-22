"""Connected apps: how Claude and ChatGPT get to act for one person, and no one else.

Neural Log is its own OAuth 2.1 authorization server, and the MCP endpoint
(mcp_server.py) is the one resource it guards. Both Claude and ChatGPT expect
exactly this for a connector that touches a person's account: neither accepts a
pasted API key, and a password must never pass through either of them.

## The flow, as the person sees it

1. They paste `https://<site>/mcp` into Claude or ChatGPT as a connector.
2. The app finds this server's metadata (RFC 9728, then RFC 8414), registers
   itself (RFC 7591) and opens `/oauth/authorize` in their browser.
3. Not signed in? Neural Log's own sign-in page, with its lockout and invite
   rules, then straight back. Nothing is approved by being signed in alone.
4. A consent page names the app, the account, and what it may do: read, and
   optionally log. Allow issues a one-use code to the app's registered
   address; Deny tells the app no.
5. The app swaps the code for tokens, proving with PKCE that it is the same app
   that started. From then on every MCP call carries a token that speaks for
   that account only.

## What keeps it narrow

- **Redirects go only where a real client lives.** An app may register only
  `https` addresses on Claude's and OpenAI's domains, or a loopback address for
  a program on the person's own computer. A code can never be sent anywhere an
  attacker could read it, so a look-alike app named "Claude" gains nothing.
- **PKCE S256 is required**, codes live ten minutes and work once. A code used
  twice revokes the connection it made.
- **Tokens are stored hashed.** Access tokens last an hour; refresh tokens
  rotate on every use, and a used one presented again revokes the connection.
- **Connections die with the session they came from.** Changing your password,
  suspension or account deletion disconnects every app (see `principal`).
- **The person can see and cut every connection** in Settings.
"""
import base64
import hashlib
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote, urlencode, urlsplit

from flask import Blueprint, jsonify, make_response, redirect, render_template, request, session

import achievements
import mailer
import security
import time_zones
from api_support import deferred

mcp_auth_bp = Blueprint('mcp_auth', __name__)
log = logging.getLogger(__name__)

_get_db = None
_login_required = None
_evaluate_badges = None

SCOPE_READ = 'log:read'
SCOPE_WRITE = 'log:write'
SCOPES = (SCOPE_READ, SCOPE_WRITE)

ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=60)
CODE_TTL = timedelta(minutes=10)

#: Where an app may ask for the code to be sent: exactly these hosts, not their
#: subdomains - an open redirect anywhere under a big domain would otherwise be
#: a way to collect codes. Add more with MCP_REDIRECT_HOSTS (comma separated),
#: only for a client you trust, because a code goes there.
DEFAULT_REDIRECT_HOSTS = ('claude.ai', 'claude.com', 'chatgpt.com', 'platform.openai.com')
LOOPBACK_HOSTS = ('localhost', '127.0.0.1', '[::1]')

#: Registering costs nothing and needs no account. Per address it is limited so
#: one caller cannot fill the table; the site-wide ceiling is far above what
#: real use needs, and apps that never connected anyone are pruned after a day,
#: so nobody can lock everyone else out of connecting.
MAX_REGISTRATIONS_PER_IP_PER_HOUR = 20
MAX_REGISTRATIONS_PER_HOUR = 2000

#: A refresh token presented again this soon after it was exchanged is treated
#: as a client retrying, not as theft: refused, but the connection is kept.
REFRESH_RETRY_GRACE = timedelta(seconds=30)

_PKCE_VERIFIER = re.compile(r'^[A-Za-z0-9\-._~]{43,128}$')


def init_mcp_auth(app, get_db_connection, login_required, evaluate_badges=None):
    global _get_db, _login_required, _evaluate_badges
    _get_db = get_db_connection
    _login_required = login_required
    # app.evaluate_badges: connecting Claude or ChatGPT unlocks an achievement,
    # checked as soon as the connection's first tokens are issued.
    _evaluate_badges = evaluate_badges
    app.register_blueprint(mcp_auth_bp)


_auth = deferred(lambda: _login_required)


# --- small helpers -------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


def _stamp(moment):
    """SQLite's CURRENT_TIMESTAMP format, in UTC, so the two compare as text."""
    return moment.strftime('%Y-%m-%d %H:%M:%S')


def _hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def base_url():
    """This site's origin. PUBLIC_URL pins it; otherwise the request's own host,
    which in production is Caddy's, passed through ProxyFix."""
    configured = (os.environ.get('PUBLIC_URL') or '').strip().rstrip('/')
    return configured or request.host_url.rstrip('/')


def resource_url():
    return base_url() + '/mcp'


def _redirect_hosts():
    extra = [h.strip().lower() for h in (os.environ.get('MCP_REDIRECT_HOSTS') or '').split(',') if h.strip()]
    return tuple(DEFAULT_REDIRECT_HOSTS) + tuple(extra)


#: What a redirect address may contain at all. Python and browsers disagree on
#: backslashes, percent-escapes and stray characters - `https://evil\.claude.ai`
#: is a claude.ai subdomain to urlsplit and `evil` to a browser - so anything
#: that could be read two ways is refused before it is parsed.
_SAFE_URI = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9\-._~/!$&'()*+,;=:@]*)?(\?[A-Za-z0-9\-._~/!$&'()*+,;=:@?]*)?$")
_SAFE_HOST = re.compile(r'^[a-z0-9.-]+$')


def redirect_uri_allowed(uri):
    """An https address on exactly a known client's host, or loopback for a
    program on this computer. Strict on purpose: a code goes wherever this says."""
    if not isinstance(uri, str) or len(uri) > 500 or not _SAFE_URI.match(uri):
        return False
    try:
        parts = urlsplit(uri)
        host = (parts.hostname or '').lower()
        parts.port  # noqa: B018 - raises ValueError on a malformed port
    except ValueError:
        return False
    if parts.fragment or not host or parts.username or parts.password or '@' in parts.netloc:
        return False
    netloc_host = parts.netloc.rsplit(':', 1)[0].lower() if not parts.netloc.startswith('[') else parts.netloc.split(']')[0] + ']'
    if parts.scheme == 'http' and netloc_host in LOOPBACK_HOSTS:
        return True
    if parts.scheme != 'https' or not _SAFE_HOST.match(host) or host != netloc_host:
        return False
    return host in _redirect_hosts()


def app_label(redirect_uri, fallback='An app'):
    """Who an app really is, judged by the one address this code goes to - not
    by the name it gave itself, which anyone registering can set to "Claude",
    and not by some other address it also registered."""
    if not redirect_uri_allowed(redirect_uri):
        return fallback
    host = (urlsplit(redirect_uri).hostname or '').lower()
    if host in ('claude.ai', 'claude.com'):
        return 'Claude'
    if host in ('chatgpt.com', 'platform.openai.com'):
        return 'ChatGPT'
    if host in ('localhost', '127.0.0.1', '::1'):
        return f'{fallback} (on your computer)'
    return f'{fallback} ({host})'


def app_brand(redirect_uri):
    """'claude', 'chatgpt' or None: whose brand an email may show for this app.

    Judged exactly as app_label judges the name - by the verified redirect
    host, never the name the client registered - so an app that calls itself
    "Claude" from anywhere else gets the generic plug, not Claude's mark.
    """
    if not redirect_uri_allowed(redirect_uri):
        return None
    host = (urlsplit(redirect_uri).hostname or '').lower()
    if host in ('claude.ai', 'claude.com'):
        return 'claude'
    if host in ('chatgpt.com', 'platform.openai.com'):
        return 'chatgpt'
    return None


def _client(conn, client_id):
    if not client_id or not isinstance(client_id, str) or len(client_id) > 100:
        return None
    return conn.execute('SELECT * FROM oauth_clients WHERE client_id = ?', (client_id,)).fetchone()


def _client_uris(client):
    try:
        uris = json.loads(client['redirect_uris'])
    except (TypeError, ValueError):
        return []
    return [uri for uri in uris if isinstance(uri, str)]


def _no_store(response, status=200):
    response = make_response(response, status)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return response


def _oauth_error(error, description, status=400):
    return _no_store(jsonify({'error': error, 'error_description': description}), status)


def _public(response):
    """Discovery documents are public and read by browser-based tools too."""
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Cache-Control'] = 'public, max-age=3600'
    return response


def _signed_in_user(conn):
    """The signed-in account, held to the same standard as login_required."""
    user_id = session.get('user_id')
    if not user_id:
        return None
    user = conn.execute(
        'SELECT id, username, is_active, session_version FROM users WHERE id = ?', (user_id,),
    ).fetchone()
    if not user or not user['is_active']:
        return None
    if int(session.get('session_version') or 0) != int(user['session_version'] or 0):
        return None
    return user


def parse_scope(raw):
    """Requested scopes, keeping only ours. Nothing named means both: an app that
    does not ask still gets a consent page that decides."""
    asked = [s for s in str(raw or '').split() if s in SCOPES]
    return set(asked) if asked else set(SCOPES)


def scope_string(scopes):
    return ' '.join(s for s in SCOPES if s in scopes)


# --- discovery -----------------------------------------------------------------

def _authorization_server_metadata():
    base = base_url()
    return {
        'issuer': base,
        'authorization_endpoint': f'{base}/oauth/authorize',
        'token_endpoint': f'{base}/oauth/token',
        'registration_endpoint': f'{base}/oauth/register',
        'revocation_endpoint': f'{base}/oauth/revoke',
        'response_types_supported': ['code'],
        'response_modes_supported': ['query'],
        'grant_types_supported': ['authorization_code', 'refresh_token'],
        'code_challenge_methods_supported': ['S256'],
        'token_endpoint_auth_methods_supported': ['none', 'client_secret_post', 'client_secret_basic'],
        'revocation_endpoint_auth_methods_supported': ['none', 'client_secret_post', 'client_secret_basic'],
        'scopes_supported': list(SCOPES),
        'authorization_response_iss_parameter_supported': True,
        'service_documentation': 'https://github.com/Skywalker1910/Neural-Log/blob/main/docs/pulse/MCP.md',
    }


@mcp_auth_bp.route('/.well-known/oauth-authorization-server')
@mcp_auth_bp.route('/.well-known/oauth-authorization-server/mcp')
def authorization_server_metadata():
    return _public(jsonify(_authorization_server_metadata()))


def protected_resource_metadata_url():
    return base_url() + '/.well-known/oauth-protected-resource/mcp'


@mcp_auth_bp.route('/.well-known/oauth-protected-resource')
@mcp_auth_bp.route('/.well-known/oauth-protected-resource/mcp')
def protected_resource_metadata():
    return _public(jsonify({
        'resource': resource_url(),
        'authorization_servers': [base_url()],
        'scopes_supported': list(SCOPES),
        'bearer_methods_supported': ['header'],
        'resource_name': 'Neural Log',
        'resource_documentation': 'https://github.com/Skywalker1910/Neural-Log/blob/main/docs/pulse/MCP.md',
    }))


# --- registration (RFC 7591) ---------------------------------------------------

_CONTROL = re.compile(r'[\x00-\x1f\x7f]')


@mcp_auth_bp.route('/oauth/register', methods=['POST'])
def register_client():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _oauth_error('invalid_client_metadata', 'Send the client metadata as a JSON object.')

    uris = data.get('redirect_uris')
    if not isinstance(uris, list) or not uris or len(uris) > 5:
        return _oauth_error('invalid_redirect_uri', 'Give between one and five redirect_uris.')
    bad = [uri for uri in uris if not redirect_uri_allowed(uri)]
    if bad:
        return _oauth_error(
            'invalid_redirect_uri',
            'Neural Log sends codes only to Claude, ChatGPT or a loopback address on your own computer.',
        )

    grant_types = data.get('grant_types') or ['authorization_code', 'refresh_token']
    if not isinstance(grant_types, list) or not set(grant_types) <= {'authorization_code', 'refresh_token'}:
        return _oauth_error('invalid_client_metadata', 'Only authorization_code and refresh_token are supported.')
    response_types = data.get('response_types') or ['code']
    if response_types != ['code']:
        return _oauth_error('invalid_client_metadata', 'Only the code response type is supported.')

    method = data.get('token_endpoint_auth_method') or 'none'
    if method not in ('none', 'client_secret_post', 'client_secret_basic'):
        return _oauth_error('invalid_client_metadata', f'Unsupported token_endpoint_auth_method "{method}".')

    name = _CONTROL.sub('', str(data.get('client_name') or '')).strip()[:80] or 'An app'
    ip = security.client_ip()

    conn = _get_db()
    try:
        # Apps that registered and never connected anyone, a day on.
        conn.execute(
            'DELETE FROM oauth_clients WHERE created_at < ? AND client_id NOT IN '
            '(SELECT client_id FROM oauth_grants)',
            (_stamp(_now() - timedelta(days=1)),),
        )
        since = _stamp(_now() - timedelta(hours=1))
        from_here = conn.execute(
            'SELECT COUNT(*) FROM oauth_clients WHERE created_at >= ? AND registered_ip = ?', (since, ip),
        ).fetchone()[0]
        everywhere = conn.execute(
            'SELECT COUNT(*) FROM oauth_clients WHERE created_at >= ?', (since,),
        ).fetchone()[0]
        if from_here >= MAX_REGISTRATIONS_PER_IP_PER_HOUR or everywhere >= MAX_REGISTRATIONS_PER_HOUR:
            conn.commit()
            return _oauth_error('temporarily_unavailable', 'Too many new apps this hour. Try again later.', 429)

        client_id = 'nlc_' + secrets.token_urlsafe(18)
        secret = 'nls_' + secrets.token_urlsafe(32) if method != 'none' else None
        conn.execute(
            'INSERT INTO oauth_clients (client_id, secret_hash, name, redirect_uris, registered_ip) '
            'VALUES (?, ?, ?, ?, ?)',
            (client_id, _hash(secret) if secret else None, name, json.dumps(uris), ip),
        )
        conn.commit()
    finally:
        conn.close()

    body = {
        'client_id': client_id,
        'client_id_issued_at': int(_now().timestamp()),
        'client_name': name,
        'redirect_uris': uris,
        'grant_types': grant_types,
        'response_types': ['code'],
        'token_endpoint_auth_method': method,
        'scope': scope_string(SCOPES),
    }
    if secret:
        body['client_secret'] = secret
        body['client_secret_expires_at'] = 0
    return _no_store(jsonify(body), 201)


# --- authorize: sign-in, consent, code ------------------------------------------

def _with_query(uri, **params):
    clean = {key: value for key, value in params.items() if value is not None}
    return uri + ('&' if '?' in uri else '?') + urlencode(clean)


def _error_page(message, status=400):
    return render_template('oauth_consent.html', error=message), status


@mcp_auth_bp.route('/oauth/authorize', methods=['GET', 'POST'])
def authorize():
    params = request.args if request.method in ('GET', 'HEAD') else request.form
    conn = _get_db()
    try:
        client = _client(conn, params.get('client_id'))
        redirect_uri = params.get('redirect_uri') or ''
        # Until the client and its address check out, nothing is redirected
        # anywhere: an error sent to an unverified address is an open redirect.
        if client is None:
            return _error_page('This app is not registered with Neural Log. Start the connection again from the app.')
        if redirect_uri not in _client_uris(client):
            return _error_page('This app asked to be answered at an address it did not register. Nothing was shared.')

        state = params.get('state')
        iss = base_url()

        def refuse(error, description):
            return redirect(_with_query(redirect_uri, error=error, error_description=description,
                                        state=state, iss=iss))

        if params.get('response_type') != 'code':
            return refuse('unsupported_response_type', 'Only response_type=code is supported.')
        challenge = params.get('code_challenge') or ''
        if params.get('code_challenge_method') != 'S256' or not _PKCE_VERIFIER.match(challenge):
            return refuse('invalid_request', 'PKCE with code_challenge_method=S256 is required.')
        resource = (params.get('resource') or '').rstrip('/')
        if resource and resource != resource_url():
            return refuse('invalid_target', 'The only resource here is ' + resource_url())

        requested = parse_scope(params.get('scope'))

        user = _signed_in_user(conn)
        if user is None:
            if request.method == 'POST':
                # Signed out between the consent page and its button.
                return refuse('access_denied', 'The person was signed out before approving.')
            return redirect('/login?next=' + quote(request.full_path.rstrip('?'), safe=''))

        label = app_label(redirect_uri, fallback=client['name'])

        if request.method in ('GET', 'HEAD'):
            target = urlsplit(redirect_uri)
            response = make_response(render_template(
                'oauth_consent.html',
                error=None,
                app_label=label,
                app_host=target.hostname,
                username=user['username'],
                user_id=user['id'],
                asks_write=SCOPE_WRITE in requested,
                params={key: params.get(key) or '' for key in (
                    'client_id', 'redirect_uri', 'response_type', 'code_challenge',
                    'code_challenge_method', 'state', 'scope', 'resource')},
            ))
            # Allow then sends the browser on to the app. form-action governs
            # where a form's redirect may land, so the app's origin is added for
            # this one page and nowhere else.
            origin = f'{target.scheme}://{target.netloc}'
            response.headers['Content-Security-Policy'] = (
                "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; "
                f"form-action 'self' {origin}"
            )
            response.headers['Cache-Control'] = 'no-store'
            return response

        # POST: the consent form. CSRF was checked before this ran.
        if str(params.get('account')) != str(user['id']):
            return refuse('access_denied', 'The signed-in account changed before approving.')
        if params.get('decision') != 'allow':
            return refuse('access_denied', 'The person declined.')

        granted = {SCOPE_READ}
        if SCOPE_WRITE in requested and params.get('allow_write') == 'on':
            granted.add(SCOPE_WRITE)

        code = 'nlo_' + secrets.token_urlsafe(32)
        conn.execute(
            'INSERT INTO oauth_codes (code_hash, client_id, user_id, redirect_uri, code_challenge, '
            'scope, session_version, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (_hash(code), client['client_id'], user['id'], redirect_uri, challenge,
             scope_string(granted), int(user['session_version'] or 0), _stamp(_now() + CODE_TTL)),
        )
        conn.commit()
        return redirect(_with_query(redirect_uri, code=code, state=state, iss=iss))
    finally:
        conn.close()


# --- tokens --------------------------------------------------------------------

def _client_credentials():
    """(client_id, client_secret) from Basic auth or the form body."""
    header = request.headers.get('Authorization', '')
    if header.lower().startswith('basic '):
        try:
            decoded = base64.b64decode(header[6:]).decode('utf-8')
            client_id, _, secret = decoded.partition(':')
            return unquote(client_id), unquote(secret)
        except (ValueError, UnicodeDecodeError):
            return None, None
    return request.form.get('client_id'), request.form.get('client_secret')


def _authenticate_client(conn):
    client_id, secret = _client_credentials()
    client = _client(conn, client_id)
    if client is None:
        return None
    if client['secret_hash']:
        if not secret or not secrets.compare_digest(_hash(secret), client['secret_hash']):
            return None
    return client


def revoke_all(conn, user_id):
    """End every connection an account has. For suspension."""
    conn.execute(
        'UPDATE oauth_grants SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND revoked_at IS NULL',
        (user_id,),
    )
    conn.execute('DELETE FROM oauth_tokens WHERE user_id = ?', (user_id,))
    conn.execute('DELETE FROM oauth_codes WHERE user_id = ?', (user_id,))


def revoke_grant(conn, grant_id):
    conn.execute(
        'UPDATE oauth_grants SET revoked_at = CURRENT_TIMESTAMP WHERE id = ? AND revoked_at IS NULL',
        (grant_id,),
    )
    conn.execute('DELETE FROM oauth_tokens WHERE grant_id = ?', (grant_id,))


def _issue_tokens(conn, grant_id, user_id, scope):
    now = _now()
    access = 'nla_' + secrets.token_urlsafe(32)
    refresh = 'nlr_' + secrets.token_urlsafe(32)
    conn.executemany(
        'INSERT INTO oauth_tokens (token_hash, grant_id, user_id, kind, expires_at) VALUES (?, ?, ?, ?, ?)',
        [
            (_hash(access), grant_id, user_id, 'access', _stamp(now + ACCESS_TTL)),
            (_hash(refresh), grant_id, user_id, 'refresh', _stamp(now + REFRESH_TTL)),
        ],
    )
    # Housekeeping: tokens that can never be used again.
    conn.execute(
        'DELETE FROM oauth_tokens WHERE expires_at < ? OR (used_at IS NOT NULL AND used_at < ?)',
        (_stamp(now), _stamp(now - timedelta(days=1))),
    )
    conn.execute('DELETE FROM oauth_codes WHERE expires_at < ?', (_stamp(now - timedelta(days=1)),))
    return {
        'access_token': access,
        'token_type': 'Bearer',
        'expires_in': int(ACCESS_TTL.total_seconds()),
        'refresh_token': refresh,
        'scope': scope,
    }


def _queue_connected_email(conn, user_id, grant_id, app_name, scope, now, brand=None):
    """Queue the security@ "an app can now use your Neural Log" email.

    Only for a new grant, keyed by its id, so nothing a client does with
    refresh tokens sends it again. It goes to a confirmed address only, and
    any failure is logged and rolled back to a savepoint: an email must never
    cost someone the connection they just approved.
    """
    conn.execute('SAVEPOINT app_connected_email')
    try:
        local = now.astimezone(time_zones.zone_info(time_zones.user_time_zone(conn, user_id)))
        when = f"{local.strftime('%A, %B')} {local.day} at {local.strftime('%I:%M %p').lstrip('0')} ({local.tzname()})"
        mailer.enqueue_for_user(conn, 'app_connected', user_id, {
            'app_name': app_name,
            'connected_at': when,
            'can_write': SCOPE_WRITE in parse_scope(scope),
            'app_brand': brand,
            'apps_url': f'{mailer.app_url()}/settings?zone=apps',
        }, dedupe_key=f'app-connected:{int(grant_id)}')
    except Exception:  # noqa: BLE001
        log.exception('app_connected email for grant %s not queued', grant_id)
        conn.execute('ROLLBACK TO SAVEPOINT app_connected_email')
    conn.execute('RELEASE SAVEPOINT app_connected_email')


def _user_can_connect(conn, user_id, session_version=None):
    user = conn.execute(
        'SELECT is_active, session_version FROM users WHERE id = ?', (user_id,),
    ).fetchone()
    if not user or not user['is_active']:
        return None
    if session_version is not None and int(session_version) != int(user['session_version'] or 0):
        return None
    return user


@mcp_auth_bp.route('/oauth/token', methods=['POST'])
def token():
    conn = _get_db()
    try:
        client = _authenticate_client(conn)
        if client is None:
            return _oauth_error('invalid_client', 'Unknown app, or its secret did not match.', 401)

        grant_type = request.form.get('grant_type')
        now = _now()

        if grant_type == 'authorization_code':
            code = request.form.get('code') or ''
            row = conn.execute('SELECT * FROM oauth_codes WHERE code_hash = ?', (_hash(code),)).fetchone()
            if row is None or row['client_id'] != client['client_id']:
                return _oauth_error('invalid_grant', 'That code is not valid for this app.')
            if row['used_at'] is not None:
                # Replayed: whoever holds it is not the app it was issued to.
                if row['grant_id']:
                    revoke_grant(conn, row['grant_id'])
                    conn.commit()
                return _oauth_error('invalid_grant', 'That code was already used.')
            if row['expires_at'] < _stamp(now):
                return _oauth_error('invalid_grant', 'That code has expired. Connect again.')
            if request.form.get('redirect_uri') != row['redirect_uri']:
                return _oauth_error('invalid_grant', 'redirect_uri does not match the one authorized.')
            verifier = request.form.get('code_verifier') or ''
            if not _PKCE_VERIFIER.match(verifier):
                return _oauth_error('invalid_grant', 'A PKCE code_verifier is required.')
            expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
            if not secrets.compare_digest(expected, row['code_challenge']):
                return _oauth_error('invalid_grant', 'The code_verifier does not match.')

            # Approved under the session_version of that moment: a password
            # change since then means whoever pressed Allow may not be the owner.
            user = _user_can_connect(conn, row['user_id'], row['session_version'])
            if user is None:
                return _oauth_error('invalid_grant', 'This account cannot be connected. Connect again.')

            claimed = conn.execute(
                'UPDATE oauth_codes SET used_at = ? WHERE id = ? AND used_at IS NULL',
                (_stamp(now), row['id']),
            ).rowcount
            if not claimed:
                return _oauth_error('invalid_grant', 'That code was already used.')

            cursor = conn.execute(
                'INSERT INTO oauth_grants (user_id, client_id, app, scope, session_version) '
                'VALUES (?, ?, ?, ?, ?)',
                (row['user_id'], client['client_id'], app_label(row['redirect_uri'], client['name']),
                 row['scope'], int(row['session_version'])),
            )
            grant_id = cursor.lastrowid
            conn.execute('UPDATE oauth_codes SET grant_id = ? WHERE id = ?', (grant_id, row['id']))
            body = _issue_tokens(conn, grant_id, row['user_id'], row['scope'])
            # Tell the account's confirmed address, once per new connection
            # (a refresh below is not a new one).
            _queue_connected_email(conn, row['user_id'], grant_id,
                                   app_label(row['redirect_uri'], client['name']), row['scope'], now,
                                   brand=app_brand(row['redirect_uri']))
            conn.commit()
            achievements.evaluate_quietly(_evaluate_badges, conn, row['user_id'])
            return _no_store(jsonify(body))

        if grant_type == 'refresh_token':
            presented = request.form.get('refresh_token') or ''
            row = conn.execute(
                'SELECT t.*, g.client_id, g.scope, g.session_version, g.revoked_at '
                'FROM oauth_tokens t JOIN oauth_grants g ON g.id = t.grant_id '
                "WHERE t.token_hash = ? AND t.kind = 'refresh'",
                (_hash(presented),),
            ).fetchone()
            if row is None or row['client_id'] != client['client_id']:
                return _oauth_error('invalid_grant', 'That refresh token is not valid for this app.')
            if row['used_at'] is not None:
                if row['used_at'] >= _stamp(now - REFRESH_RETRY_GRACE):
                    # Two refreshes in flight at once, or a retry after a lost
                    # reply: the client holds the new pair already.
                    return _oauth_error('invalid_grant', 'That refresh token was just exchanged.')
                revoke_grant(conn, row['grant_id'])
                conn.commit()
                return _oauth_error('invalid_grant', 'That refresh token was already used. Connect again.')
            if row['revoked_at'] is not None or row['expires_at'] < _stamp(now):
                return _oauth_error('invalid_grant', 'This connection has ended. Connect again.')
            if _user_can_connect(conn, row['user_id'], row['session_version']) is None:
                revoke_grant(conn, row['grant_id'])
                conn.commit()
                return _oauth_error('invalid_grant', 'This connection has ended. Connect again.')

            claimed = conn.execute(
                'UPDATE oauth_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL',
                (_stamp(now), row['id']),
            ).rowcount
            if not claimed:
                return _oauth_error('invalid_grant', 'That refresh token was already used.')
            body = _issue_tokens(conn, row['grant_id'], row['user_id'], row['scope'])
            conn.commit()
            return _no_store(jsonify(body))

        return _oauth_error('unsupported_grant_type', 'Use authorization_code or refresh_token.')
    finally:
        conn.close()


@mcp_auth_bp.route('/oauth/revoke', methods=['POST'])
def revoke():
    """RFC 7009. Answers 200 whatever happens, so it says nothing about tokens."""
    conn = _get_db()
    try:
        client = _authenticate_client(conn)
        presented = request.form.get('token') or ''
        row = conn.execute(
            'SELECT t.grant_id, g.client_id FROM oauth_tokens t '
            'JOIN oauth_grants g ON g.id = t.grant_id WHERE t.token_hash = ?',
            (_hash(presented),),
        ).fetchone()
        if row and client and row['client_id'] == client['client_id']:
            revoke_grant(conn, row['grant_id'])
            conn.commit()
    finally:
        conn.close()
    return _no_store(jsonify({}))


# --- what the MCP endpoint asks -------------------------------------------------

class Principal:
    """One verified token: who it speaks for, through which app, allowed what."""

    def __init__(self, user_id, username, grant_id, scopes, app):
        self.user_id = user_id
        self.username = username
        self.grant_id = grant_id
        self.scopes = scopes
        self.app = app

    @property
    def can_write(self):
        return SCOPE_WRITE in self.scopes


def principal(conn, authorization_header):
    """The Principal behind `Authorization: Bearer ...`, or None.

    Every condition a signed-in browser is held to applies here too: the account
    is active, and the grant was made under the account's current
    session_version, so a password change disconnects every app.
    """
    header = authorization_header or ''
    if not header.lower().startswith('bearer '):
        return None
    presented = header[7:].strip()
    if not presented or len(presented) > 200:
        return None
    row = conn.execute(
        'SELECT t.grant_id, t.expires_at, g.user_id, g.scope, g.app, g.session_version, '
        'g.revoked_at, g.last_used_at, u.username, u.is_active, u.session_version AS current_version '
        'FROM oauth_tokens t JOIN oauth_grants g ON g.id = t.grant_id '
        'JOIN users u ON u.id = g.user_id '
        "WHERE t.token_hash = ? AND t.kind = 'access'",
        (_hash(presented),),
    ).fetchone()
    now = _now()
    if (row is None or row['revoked_at'] is not None or row['expires_at'] < _stamp(now)
            or not row['is_active']
            or int(row['session_version']) != int(row['current_version'] or 0)):
        return None

    if row['last_used_at'] is None or row['last_used_at'] < _stamp(now - timedelta(minutes=1)):
        conn.execute('UPDATE oauth_grants SET last_used_at = ? WHERE id = ?',
                     (_stamp(now), row['grant_id']))
        conn.commit()

    return Principal(row['user_id'], row['username'], row['grant_id'],
                     set(row['scope'].split()), row['app'])


# --- Settings: the person's own view of their connections ------------------------

@mcp_auth_bp.route('/api/connections')
@_auth
def list_connections():
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        version = conn.execute('SELECT session_version FROM users WHERE id = ?', (user_id,)).fetchone()
        rows = conn.execute(
            'SELECT g.id, g.app, g.scope, g.created_at, g.last_used_at FROM oauth_grants g '
            'WHERE g.user_id = ? AND g.revoked_at IS NULL AND g.session_version = ? '
            'ORDER BY g.created_at DESC',
            (user_id, int(version['session_version'] or 0) if version else 0),
        ).fetchall()
        recent = conn.execute(
            'SELECT id, action_type, summary, status, via, created_at, effect FROM ai_actions '
            'WHERE user_id = ? AND via IS NOT NULL ORDER BY id DESC LIMIT 8',
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    connections = []
    for row in rows:
        connections.append({
            'id': row['id'],
            'app': row['app'],
            'can_write': SCOPE_WRITE in (row['scope'] or '').split(),
            'connected_at': row['created_at'],
            'last_used_at': row['last_used_at'],
        })
    return jsonify({
        'mcp_url': resource_url(),
        'connections': connections,
        'recent_changes': [{
            'id': row['id'],
            'type': row['action_type'],
            'summary': row['summary'],
            'via': row['via'],
            'status': row['status'],
            'undoable': bool(row['effect']) and row['status'] == 'applied',
            'created_at': row['created_at'],
        } for row in recent],
    })


@mcp_auth_bp.route('/api/connections/<int:grant_id>', methods=['DELETE'])
@_auth
def disconnect(grant_id):
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        owned = conn.execute(
            'SELECT id FROM oauth_grants WHERE id = ? AND user_id = ? AND revoked_at IS NULL',
            (grant_id, user_id),
        ).fetchone()
        if owned is None:
            return jsonify({'error': 'No such connection.'}), 404
        revoke_grant(conn, grant_id)
        conn.commit()
    finally:
        conn.close()
    return jsonify({'success': True})


def delete_account(conn, user_id):
    """Everything this module holds about a person. Called from account deletion."""
    conn.execute('DELETE FROM oauth_tokens WHERE user_id = ?', (user_id,))
    conn.execute('DELETE FROM oauth_codes WHERE user_id = ?', (user_id,))
    conn.execute('DELETE FROM oauth_grants WHERE user_id = ?', (user_id,))
