"""Who may use the admin center: one device, a password, a TOTP code.

Three locks, each checked on every request rather than once at sign-in:

1. **The device.** In production Caddy completes the TLS handshake only for a
   client certificate signed by the admin CA, and passes that certificate's
   SHA-256 fingerprint to this app in `X-Client-Cert-Fingerprint` (Caddy
   overwrites the header, so a client cannot supply its own). The fingerprint
   must be the one enrolled for the admin - any other certificate, even one
   signed by the same CA, is refused. Locally there is no Caddy, so the check
   is off unless NEURAL_LOG_ADMIN_DEVICE_CHECK=1.
2. **The password**, hashed with Werkzeug's scrypt, like the main app's.
3. **A TOTP code** (RFC 6238: HMAC-SHA1, 30-second steps, 6 digits, one step
   of drift either way). The secret is stored Fernet-encrypted under
   NEURAL_LOG_ADMIN_KEY, and each accepted time step is recorded so a code
   cannot be used twice.

A session is a random token in an HttpOnly, SameSite=Strict cookie, stored as
its SHA-256. It is bound to the device fingerprint it began on, ends after 15
idle minutes or 8 hours, and can be revoked from the Security zone. Dangerous
actions need a fresh code on top ("step-up"), which counts for 5 minutes.
"""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

import security

IDLE_MINUTES = 15
ABSOLUTE_HOURS = 8
STEP_UP_MINUTES = 5
TOTP_STEP = 30
TOTP_DIGITS = 6
TOTP_DRIFT = 1
MIN_PASSWORD_LENGTH = 12

# Failed sign-ins in the window before the door shuts for the rest of it.
LOCKOUT_WINDOW_MINUTES = 15
MAX_FAILURES_PER_USERNAME = 5
MAX_FAILURES_PER_IP = 20

FINGERPRINT_HEADER = 'X-Client-Cert-Fingerprint'
# The whole certificate, DER in base64, also from Caddy. Shown in the Devices
# zone, and believed only when it hashes to the fingerprint above.
CERTIFICATE_HEADER = 'X-Client-Cert-DER'
SESSION_COOKIE_SECURE = '__Host-nl_admin'
SESSION_COOKIE_LOCAL = 'nl_admin'


def device_check_enabled():
    raw = os.environ.get('NEURAL_LOG_ADMIN_DEVICE_CHECK')
    if raw is None:
        return security.IS_PRODUCTION
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def cookie_name():
    return SESSION_COOKIE_SECURE if security.IS_PRODUCTION else SESSION_COOKIE_LOCAL


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp(moment):
    return moment.strftime('%Y-%m-%d %H:%M:%S')


def parse(value):
    if not value:
        return None
    return datetime.strptime(str(value)[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)


def iso(value):
    moment = parse(value) if not isinstance(value, datetime) else value
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ') if moment else None


def _hash(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


# --- the device -----------------------------------------------------------------

def normalise_fingerprint(raw):
    """Lower-case hex with no separators, or '' for anything that is not SHA-256."""
    value = (raw or '').strip().lower().replace(':', '').replace(' ', '')
    if len(value) != 64 or any(ch not in '0123456789abcdef' for ch in value):
        return ''
    return value


def presented_fingerprint():
    return normalise_fingerprint(request.headers.get(FINGERPRINT_HEADER))


def presented_certificate():
    """What the device's certificate says, or None without one.

    Display only: nothing is decided on it. It counts only when its SHA-256 is
    the fingerprint Caddy passed, so it is the certificate the handshake used.
    """
    raw = request.headers.get(CERTIFICATE_HEADER) or ''
    fingerprint = presented_fingerprint()
    if not raw or not fingerprint or len(raw) > 16384:
        return None
    try:
        der = base64.b64decode(raw, validate=True)
    except ValueError:
        return None
    if not hmac.compare_digest(hashlib.sha256(der).hexdigest(), fingerprint):
        return None
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import ec, rsa
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        cert = x509.load_der_x509_certificate(der)

        def name_part(name, oid):
            values = name.get_attributes_for_oid(oid)
            return values[0].value if values else None

        key = cert.public_key()
        if isinstance(key, rsa.RSAPublicKey):
            key_text = f'RSA {key.key_size}'
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key_text = f'EC {key.curve.name}'
        else:
            key_text = type(key).__name__
        try:
            usage = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            client_auth = ExtendedKeyUsageOID.CLIENT_AUTH in usage
        except x509.ExtensionNotFound:
            client_auth = False
        not_after = cert.not_valid_after_utc
        return {
            'subject': name_part(cert.subject, NameOID.COMMON_NAME) or cert.subject.rfc4514_string(),
            'organisation': name_part(cert.subject, NameOID.ORGANIZATION_NAME),
            'issuer': name_part(cert.issuer, NameOID.COMMON_NAME) or cert.issuer.rfc4514_string(),
            'serial': format(cert.serial_number, 'x'),
            'not_before': cert.not_valid_before_utc.isoformat().replace('+00:00', 'Z'),
            'not_after': not_after.isoformat().replace('+00:00', 'Z'),
            'days_left': (not_after - now()).days,
            'key': key_text,
            'signature': cert.signature_hash_algorithm.name if cert.signature_hash_algorithm else None,
            'client_auth': client_auth,
        }
    except Exception:  # a certificate this cannot read is simply not shown
        return None


def device_matches(enrolled):
    """Whether this request comes from `enrolled`. Always true with the check off."""
    if not device_check_enabled():
        return True
    presented = presented_fingerprint()
    return bool(presented and enrolled and hmac.compare_digest(presented, enrolled))


# --- secrets at rest ------------------------------------------------------------

def _fernet():
    from cryptography.fernet import Fernet
    key = (os.environ.get('NEURAL_LOG_ADMIN_KEY') or '').strip()
    if not key:
        if security.IS_PRODUCTION:
            raise RuntimeError('NEURAL_LOG_ADMIN_KEY is not set; the admin center cannot read TOTP secrets.')
        # Development only: a fixed key, so a local admin survives restarts.
        key = base64.urlsafe_b64encode(hashlib.sha256(b'neural-log-dev-admin-key').digest()).decode()
    return Fernet(key.encode())


def seal(secret):
    return _fernet().encrypt(secret.encode()).decode()


def unseal(sealed):
    return _fernet().decrypt(sealed.encode()).decode()


# --- TOTP (RFC 6238) ------------------------------------------------------------

def new_totp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def totp_code(secret, counter):
    padded = secret.upper() + '=' * (-len(secret) % 8)
    key = base64.b32decode(padded)
    digest = hmac.new(key, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** TOTP_DIGITS)
    return f'{value:0{TOTP_DIGITS}d}'


def totp_uri(secret, username, issuer='Neural Log Admin'):
    from urllib.parse import quote
    return (f'otpauth://totp/{quote(issuer)}:{quote(username)}?secret={secret}'
            f'&issuer={quote(issuer)}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}')


def verify_totp(conn, admin, code, at=None):
    """Accept `code` for `admin` once. Records the time step, so replay fails.

    No commit; the caller's transaction carries the new counter.
    """
    code = (code or '').strip().replace(' ', '')
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return False
    try:
        secret = unseal(admin['totp_secret'])
    except Exception:  # noqa: BLE001 - a wrong key reads as a wrong code
        return False
    current = int((at if at is not None else time.time()) // TOTP_STEP)
    last = int(admin['totp_last_counter'] or 0)
    for counter in range(current - TOTP_DRIFT, current + TOTP_DRIFT + 1):
        if counter > last and hmac.compare_digest(totp_code(secret, counter), code):
            conn.execute('UPDATE admins SET totp_last_counter = ? WHERE id = ?', (counter, admin['id']))
            return True
    return False


# --- passwords ------------------------------------------------------------------

def password_problem(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        return f'Use at least {MIN_PASSWORD_LENGTH} characters.'
    return None


def hash_password(password):
    return generate_password_hash(password)


def password_ok(admin, password):
    if admin is None:
        security.burn_password_check(password or '')
        return False
    return check_password_hash(admin['password_hash'], password or '')


# --- throttle -------------------------------------------------------------------

def _window_start():
    return stamp(now() - timedelta(minutes=LOCKOUT_WINDOW_MINUTES))


def retry_after(conn, username, ip):
    """Seconds until another attempt is allowed, or 0."""
    since = _window_start()
    by_name = conn.execute('SELECT COUNT(*), MIN(created_at) FROM admin_login_attempts '
                           'WHERE username = ? AND created_at > ?', (username, since)).fetchone()
    by_ip = conn.execute('SELECT COUNT(*), MIN(created_at) FROM admin_login_attempts '
                         'WHERE ip = ? AND created_at > ?', (ip, since)).fetchone()
    waits = []
    for (count, first), limit in ((by_name, MAX_FAILURES_PER_USERNAME), (by_ip, MAX_FAILURES_PER_IP)):
        if count >= limit and first:
            opens = parse(first) + timedelta(minutes=LOCKOUT_WINDOW_MINUTES)
            waits.append(max(1, int((opens - now()).total_seconds())))
    return max(waits) if waits else 0


def record_failure(conn, username, ip, reason):
    conn.execute('INSERT INTO admin_login_attempts (username, ip, reason, created_at) VALUES (?, ?, ?, ?)',
                 ((username or '')[:64], ip, reason, stamp(now())))


# --- sessions -------------------------------------------------------------------

def start_session(conn, admin):
    """A new session for `admin` on this device. Returns (token, row). No commit."""
    token = secrets.token_urlsafe(32)
    moment = now()
    cursor = conn.execute(
        'INSERT INTO admin_sessions (token_hash, admin_id, device_fingerprint, ip, user_agent, '
        'created_at, last_seen_at, expires_at, stepped_up_until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (_hash(token), admin['id'], presented_fingerprint() or None, security.client_ip(),
         (request.headers.get('User-Agent') or '')[:300], stamp(moment), stamp(moment),
         stamp(moment + timedelta(hours=ABSOLUTE_HOURS)),
         # Signing in just took a code, so it counts as a step-up too.
         stamp(moment + timedelta(minutes=STEP_UP_MINUTES))))
    conn.execute('UPDATE admins SET last_login_at = ? WHERE id = ?', (stamp(moment), admin['id']))
    return token, conn.execute('SELECT * FROM admin_sessions WHERE id = ?', (cursor.lastrowid,)).fetchone()


def _live(row, moment):
    if row is None or row['revoked_at']:
        return False
    if parse(row['expires_at']) <= moment:
        return False
    return parse(row['last_seen_at']) + timedelta(minutes=IDLE_MINUTES) > moment


def load_session(conn):
    """(session, admin) for this request's cookie, or (None, None). Touches last_seen_at."""
    token = request.cookies.get(cookie_name())
    if not token or len(token) > 200:
        return None, None
    row = conn.execute('SELECT * FROM admin_sessions WHERE token_hash = ?', (_hash(token),)).fetchone()
    moment = now()
    if not _live(row, moment):
        return None, None
    admin = conn.execute('SELECT * FROM admins WHERE id = ?', (row['admin_id'],)).fetchone()
    if admin is None or admin['disabled_at']:
        return None, None
    # Bound to the device it began on, and that device must still be the
    # admin's enrolled one (re-enrolling elsewhere ends the old device's sessions).
    if device_check_enabled():
        presented = presented_fingerprint()
        if not presented or presented != (row['device_fingerprint'] or '') \
                or presented != (admin['device_fingerprint'] or ''):
            return None, None
    conn.execute('UPDATE admin_sessions SET last_seen_at = ? WHERE id = ?', (stamp(moment), row['id']))
    conn.commit()
    return conn.execute('SELECT * FROM admin_sessions WHERE id = ?', (row['id'],)).fetchone(), admin


def set_cookie(response, token):
    response.set_cookie(cookie_name(), token, httponly=True, secure=security.IS_PRODUCTION,
                        samesite='Strict', path='/', max_age=ABSOLUTE_HOURS * 3600)
    return response


def clear_cookie(response):
    response.delete_cookie(cookie_name(), path='/', secure=security.IS_PRODUCTION,
                           samesite='Strict', httponly=True)
    return response


def session_payload(row, admin):
    last_seen = parse(row['last_seen_at'])
    fingerprint = row['device_fingerprint'] or admin['device_fingerprint'] or ''
    return {
        'signed_in': True,
        'admin': {'id': admin['id'], 'username': admin['username'], 'email': admin['email']},
        'expires_at': iso(row['expires_at']),
        'idle_expires_at': iso(last_seen + timedelta(minutes=IDLE_MINUTES)),
        'stepped_up_until': iso(row['stepped_up_until']),
        'device': {'label': admin['device_label'] or 'Enrolled device',
                   'fingerprint_tail': fingerprint[-8:] if fingerprint else None},
    }


def stepped_up(row):
    until = parse(row['stepped_up_until']) if row is not None else None
    return bool(until and until > now())


# --- decorators -----------------------------------------------------------------

def signed_out():
    return jsonify({'success': False, 'error': 'signed_out', 'message': 'Sign in to continue.'}), 401


def admin_required(view):
    """A live session on the enrolled device. Sets g.admin and g.admin_session."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if getattr(g, 'admin', None) is None:
            return signed_out()
        return view(*args, **kwargs)
    return wrapper


def confirm_required(view):
    """admin_required, plus a TOTP code entered in the last few minutes."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if getattr(g, 'admin', None) is None:
            return signed_out()
        if not stepped_up(g.admin_session):
            return needs_confirmation()
        return view(*args, **kwargs)
    return wrapper


def needs_confirmation():
    return jsonify({'success': False, 'error': 'confirm_required',
                    'message': 'Enter a code from your authenticator to confirm.'}), 428


def actor_id():
    return g.admin['id']


def actor_name():
    return g.admin['username']
