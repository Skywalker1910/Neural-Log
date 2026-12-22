"""Email: who it comes from, what it says, and getting it sent.

Every email Neural Log sends goes through `enqueue`, and only the background
thread here talks to the mail server. See migrations/040_email.sql for the
tables and why the outbox exists at all.

## Who sends what

Each kind of email belongs to one sender, so the From line tells a person what
they are looking at before they open it:

| Sender      | Shown as              | Sends                                              |
|-------------|-----------------------|----------------------------------------------------|
| hello@      | Neural Log            | invitations, confirm your email, welcome           |
| letter@     | Neural Log Letter     | the Sunday letter                                  |
| update@     | Neural Log Account    | deletion scheduled, the 7-day reminder, restored   |
| security@   | Neural Log Security   | password reset and changed, email changed, an app  |
|             |                       | connected                                          |
| news@       | Neural Log News       | product news an admin writes                       |

The domain is NEURAL_LOG_EMAIL_DOMAIN (default neurallog.adityamore.dev).
Replies go to NEURAL_LOG_EMAIL_REPLY_TO when it is set; nothing receives mail
at the sending addresses themselves.

## Who receives it

`enqueue` refuses, and returns None, rather than queue mail that should not go:

- an address on the do-not-send list (email_suppressions);
- a kind marked `confirmed_only` for a person whose address is not confirmed,
  or is not the address being written to - only links that prove the address
  (confirm, invitation, request replies) go to an unconfirmed one;
- an optional kind (the letter, news) the person switched off, or any mail to
  an account that is not active, except the notices about that very fact.

## Sending

NEURAL_LOG_EMAIL_BACKEND chooses the transport:

- `smtp`    Amazon SES's SMTP endpoint (or any SMTP server): NEURAL_LOG_SMTP_HOST,
            _PORT (587, STARTTLS; 465 for TLS), _USER, _PASSWORD. The default
            whenever NEURAL_LOG_SMTP_HOST is set.
- `file`    writes each message as an .eml file to NEURAL_LOG_EMAIL_DIR
            (default .tmp/outbox). The default in development, so a local run
            never emails anybody.
- `memory`  keeps messages in `SENT`, for tests.
- `off`     sends nothing; mail waits in the outbox. The default in production
            until SMTP is configured, so turning it on later sends what queued.

The thread polls every few seconds, takes a lease so one worker sends, paces
itself to NEURAL_LOG_EMAIL_RATE messages a second (SES starts at 1, then 14),
and retries a failed send with backoff. A permanent refusal (an SMTP 5xx) fails
the message at once.
"""
import contextvars
import hashlib
import json
import logging
import os
import random
import re
import secrets
import smtplib
import ssl
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request
from itsdangerous import BadSignature, URLSafeSerializer
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

import security

log = logging.getLogger(__name__)

email_bp = Blueprint('email', __name__)

ROOT = Path(__file__).resolve().parent
TEMPLATE_DIR = ROOT / 'templates'
DEFAULT_DOMAIN = 'neurallog.adityamore.dev'
_STAMP = '%Y-%m-%d %H:%M:%S'

# --- senders and kinds ----------------------------------------------------------------

SENDERS = {
    'hello': 'Neural Log',
    'letter': 'Neural Log Letter',
    'update': 'Neural Log Account',
    'security': 'Neural Log Security',
    'news': 'Neural Log News',
}

#: How each sender's emails are labelled inside, in the app's own terms: the
#: label heads the card the way a Card's title does in the app, and the accent
#: is the matching zone colour (DESIGN-SYSTEM.md). Account and security mail is
#: brand red, as the Account and security zone is in Settings.
SENDER_STYLE = {
    'hello': ('Welcome', '#e5484d'),
    'security': ('Account security', '#e5484d'),
    'update': ('Your account', '#e5484d'),
    'letter': ('Your week', '#5b7cfa'),
    'news': ("What's new", '#a96bf0'),
}

#: Images travel inside each message (multipart/related, Content-ID), not as
#: links: most mail apps block remote images until asked, a brand mark that only
#: appears after "Show images" is not much of one, and a remote image is a
#: tracking pixel whether anyone means it to be or not.
#:
#: EMAIL_ASSETS is the whole list: a template names one with `asset('name')`,
#: which refuses any other name, and build_message attaches only names from
#: here, read from static/email/, never a path or address from a context. The
#: icons are the app's own Lucide icons drawn as PNGs by
#: frontend/scripts/email-assets.mjs (which keeps the same list).
EMAIL_ASSET_DIR = ROOT / 'static' / 'email'
EMAIL_ASSET_URL = '/static/email'
EMAIL_ASSETS = (
    'logo',
    # features, in their sidebar colours
    'icon-calendar-check-discipline', 'icon-dumbbell-fitness', 'icon-utensils-crossed-lifestyle',
    'icon-heart-pulse-recovery', 'icon-graduation-cap-learning', 'icon-target-goals',
    'icon-chart-line-learning', 'icon-sparkles-brand', 'icon-newspaper-brand',
    # what an email is about
    'icon-inbox-brand', 'icon-user-plus-brand', 'icon-ticket-brand', 'icon-mail-check-brand',
    'icon-mail-muted', 'icon-key-round-brand', 'icon-lock-keyhole-brand', 'icon-at-sign-brand',
    'icon-plug-muted', 'icon-shield-check-success', 'icon-shield-alert-warning',
    'icon-circle-check-success', 'icon-clock-warning', 'icon-hourglass-warning',
    'icon-trash-warning', 'icon-rotate-ccw-success', 'icon-download-muted',
    # product news
    'icon-sparkles-goals', 'icon-zap-goals', 'icon-bug-goals',
    # the one third-party mark email uses (see templates/email/app_connected.html)
    'brand-claude',
)
_ASSET_DOMAIN = 'neurallog'
_CID_REF = re.compile(r'cid:([a-z0-9-]+)@' + _ASSET_DOMAIN)

LOGO_PATH = EMAIL_ASSET_DIR / 'logo.png'
LOGO_CID = f'logo@{_ASSET_DOMAIN}'   # unchanged, so mail queued before still finds it
LOGO_SRC = f'cid:{LOGO_CID}'
#: Where a browser preview (the admin console) loads the same file from.
LOGO_URL_PATH = f'{EMAIL_ASSET_URL}/logo.png'


def asset_path(name):
    return EMAIL_ASSET_DIR / f'{name}.png'


def assets_in(html):
    """The allowlisted images an email's HTML refers to, each once, in order."""
    seen = []
    for name in _CID_REF.findall(html or ''):
        if name in EMAIL_ASSETS and name not in seen:
            seen.append(name)
    return seen


#: Optional categories a person can switch off, and what the switch is called.
LETTER, NEWS = 'letter', 'news'
CATEGORIES = (LETTER, NEWS)


@dataclass(frozen=True)
class Kind:
    sender: str
    subject: str                 # a Jinja expression over the context
    category: str | None = None  # LETTER / NEWS: optional, has an unsubscribe link
    confirmed_only: bool = True  # needs a confirmed address on an account
    inactive_ok: bool = False    # may go to an account that is not active
    has_link_secret: bool = False  # the body holds a live link or code: blanked once sent


KINDS = {
    # hello@ - getting in and getting started
    'invitation': Kind('hello', "You're invited to Neural Log", confirmed_only=False,
                       has_link_secret=True),
    'request_received': Kind('hello', 'We got your request for Neural Log', confirmed_only=False),
    'request_declined': Kind('hello', 'About your Neural Log request', confirmed_only=False),
    'confirm_email': Kind('hello', 'Confirm your email for Neural Log', confirmed_only=False,
                          has_link_secret=True),
    'welcome': Kind('hello', 'Welcome to Neural Log, {{ username }}'),
    'admin_new_request': Kind('hello', 'New request for a Neural Log account',
                               # To an admin (admins.email), never an account.
                               confirmed_only=False),
    # security@ - the account's keys
    'password_reset': Kind('security', 'Reset your Neural Log password', has_link_secret=True),
    'password_changed': Kind('security', 'Your Neural Log password was changed'),
    'email_changed': Kind('security', 'Your Neural Log email was changed', confirmed_only=False),
    'app_connected': Kind('security', '{{ app_name }} can now use your Neural Log'),
    # update@ - the account's state
    'deletion_scheduled': Kind('update', 'Your Neural Log account will be deleted on {{ purge_date }}',
                               inactive_ok=True),
    'deletion_reminder': Kind('update', 'One week left to keep your Neural Log account',
                              inactive_ok=True),
    'account_restored': Kind('update', 'Your Neural Log account is back'),
    # letter@ and news@ - optional
    'weekly_letter': Kind('letter', 'Your week in Neural Log: {{ week_label }}', category=LETTER),
    'news': Kind('news', '{{ subject }}', category=NEWS),
    # The admin center's "Send a test": the news template, to the admin's own
    # address (admins.email). No account behind it, so no unsubscribe link.
    'news_test': Kind('news', '{{ subject }}', confirmed_only=False),
}

WEEKLY_LETTER_MODES = ('off', 'notice', 'full')
DEFAULT_PREFERENCES = {'weekly_letter': 'notice', 'product_news': True}

# --- configuration --------------------------------------------------------------------

_secret = None
_get_db = None


def domain():
    return (os.environ.get('NEURAL_LOG_EMAIL_DOMAIN') or DEFAULT_DOMAIN).strip()


def sender_address(sender):
    return formataddr((SENDERS[sender], f'{sender}@{domain()}'))


def reply_to():
    return (os.environ.get('NEURAL_LOG_EMAIL_REPLY_TO') or '').strip()


def app_url():
    """This site's origin, for links in email. PUBLIC_URL, as for connected apps."""
    configured = (os.environ.get('PUBLIC_URL') or '').strip().rstrip('/')
    return configured or 'http://localhost:5000'


def backend():
    chosen = (os.environ.get('NEURAL_LOG_EMAIL_BACKEND') or '').strip().lower()
    if chosen:
        return chosen
    if os.environ.get('NEURAL_LOG_SMTP_HOST'):
        return 'smtp'
    return 'off' if security.IS_PRODUCTION else 'file'


def rate_per_second():
    try:
        return max(0.1, float(os.environ.get('NEURAL_LOG_EMAIL_RATE') or 1))
    except ValueError:
        return 1.0


def normalise_address(address):
    return (address or '').strip().lower()


def looks_like_email(address):
    """A deliberately loose check: one @, something either side, a dot in the domain.

    The confirmation link is the real test of an address; this only keeps
    obvious typing mistakes and header tricks out of the outbox.
    """
    address = (address or '').strip()
    if not address or len(address) > 254 or any(c in address for c in ' \r\n\t,;<>"'):
        return False
    local, at, host = address.rpartition('@')
    return bool(at and local and '.' in host and not host.startswith('.') and not host.endswith('.'))


# --- templates ------------------------------------------------------------------------

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(enabled_extensions=('html',), default_for_string=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


#: How `asset()` writes an image's address while a template renders: 'cid'
#: for a message, 'url' for a browser preview (the admin console, the catalogue).
_asset_mode = contextvars.ContextVar('email_asset_mode', default='cid')
_asset_base = contextvars.ContextVar('email_asset_base', default='')


def asset(name):
    """An allowlisted image's src: cid:<name>@neurallog in mail, a URL in a preview."""
    if name not in EMAIL_ASSETS:
        raise ValueError(f'{name!r} is not an email asset (mailer.EMAIL_ASSETS)')
    if _asset_mode.get() == 'url':
        return f'{_asset_base.get()}{EMAIL_ASSET_URL}/{name}.png'
    return f'cid:{name}@{_ASSET_DOMAIN}'


_env.globals['asset'] = asset


def render(kind, context, preview=False, asset_base=''):
    """(subject, html, text) for one email. Templates live in templates/email/<kind>.*

    `preview=True` points images at /static/email/ (prefixed by `asset_base`)
    instead of the message's own parts, for showing the email in a browser.
    """
    spec = KINDS[kind]
    subject = _env.from_string(spec.subject).render(**context).strip()
    label, accent = SENDER_STYLE[spec.sender]
    mode = _asset_mode.set('url' if preview else 'cid')
    base = _asset_base.set(asset_base)
    try:
        full = {'subject': subject, 'sender_name': SENDERS[spec.sender], 'kind': kind,
                'eyebrow': label, 'accent': accent, 'sender': spec.sender, **context}
        full['logo_src'] = asset('logo')
        html = _env.get_template(f'email/{kind}.html').render(**full)
        text = _env.get_template(f'email/{kind}.txt').render(**full)
    finally:
        _asset_mode.reset(mode)
        _asset_base.reset(base)
    return subject, html, text


# --- signed links ---------------------------------------------------------------------

def _serializer(salt):
    if not _secret:
        raise RuntimeError('mailer.init_email has not run')
    return URLSafeSerializer(_secret, salt=salt)


def unsubscribe_token(user_id, category):
    return _serializer('email-unsubscribe').dumps({'u': int(user_id), 'c': category})


def read_unsubscribe_token(token):
    try:
        data = _serializer('email-unsubscribe').loads(token)
    except BadSignature:
        return None
    if not isinstance(data, dict) or data.get('c') not in CATEGORIES:
        return None
    return int(data['u']), data['c']


def unsubscribe_url(user_id, category):
    return f'{app_url()}/email/unsubscribe?t={unsubscribe_token(user_id, category)}'


# --- one-time tokens (confirm an address, reset a password) ---------------------------

def _hash(raw):
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _stamp(moment):
    return moment.strftime(_STAMP)


def issue_token(conn, user_id, purpose, email, ttl):
    """A new single-use token for `purpose`. Earlier unused ones for it are spent.

    Returns the raw token, which goes in the emailed link and nowhere else.
    """
    conn.execute('UPDATE email_tokens SET used_at = ? WHERE user_id = ? AND purpose = ? '
                 'AND used_at IS NULL', (_stamp(now_utc()), user_id, purpose))
    raw = secrets.token_urlsafe(32)
    conn.execute('INSERT INTO email_tokens (user_id, purpose, token_hash, email, expires_at) '
                 'VALUES (?, ?, ?, ?, ?)',
                 (user_id, purpose, _hash(raw), normalise_address(email), _stamp(now_utc() + ttl)))
    return raw


def peek_token(conn, raw, purpose):
    """The token's row if it is live (right purpose, unexpired, unused), else None."""
    if not raw or not isinstance(raw, str) or len(raw) > 200:
        return None
    row = conn.execute('SELECT * FROM email_tokens WHERE token_hash = ? AND purpose = ?',
                       (_hash(raw), purpose)).fetchone()
    if not row or row['used_at'] or row['expires_at'] <= _stamp(now_utc()):
        return None
    return row


def find_token(conn, raw, purpose):
    """The token's row whatever its state (spent or expired), or None if unknown.

    For saying something kinder than "invalid" about a link that already did
    its job - never for acting on it.
    """
    if not raw or not isinstance(raw, str) or len(raw) > 200:
        return None
    return conn.execute('SELECT * FROM email_tokens WHERE token_hash = ? AND purpose = ?',
                        (_hash(raw), purpose)).fetchone()


def consume_token(conn, raw, purpose):
    """Spend a live token and return its row; None if it is not live.

    The UPDATE is conditional on used_at still being empty, so two requests
    racing with one link cannot both win.
    """
    row = peek_token(conn, raw, purpose)
    if not row:
        return None
    spent = conn.execute('UPDATE email_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL',
                         (_stamp(now_utc()), row['id'])).rowcount
    return row if spent else None


# --- preferences ----------------------------------------------------------------------

def preferences(conn, user_id):
    row = conn.execute('SELECT weekly_letter, product_news FROM email_preferences WHERE user_id = ?',
                       (user_id,)).fetchone()
    if not row:
        return dict(DEFAULT_PREFERENCES)
    mode = row['weekly_letter'] if row['weekly_letter'] in WEEKLY_LETTER_MODES else 'notice'
    return {'weekly_letter': mode, 'product_news': bool(row['product_news'])}


def set_preferences(conn, user_id, weekly_letter=None, product_news=None):
    current = preferences(conn, user_id)
    if weekly_letter is not None:
        if weekly_letter not in WEEKLY_LETTER_MODES:
            raise ValueError('weekly_letter must be off, notice or full')
        current['weekly_letter'] = weekly_letter
    if product_news is not None:
        current['product_news'] = bool(product_news)
    conn.execute(
        'INSERT INTO email_preferences (user_id, weekly_letter, product_news, updated_at) '
        'VALUES (?, ?, ?, CURRENT_TIMESTAMP) ON CONFLICT(user_id) DO UPDATE SET '
        'weekly_letter = excluded.weekly_letter, product_news = excluded.product_news, '
        'updated_at = CURRENT_TIMESTAMP',
        (user_id, current['weekly_letter'], int(current['product_news'])))
    return current


def wants(conn, user_id, category):
    prefs = preferences(conn, user_id)
    if category == LETTER:
        return prefs['weekly_letter'] != 'off'
    if category == NEWS:
        return prefs['product_news']
    return True


def is_suppressed(conn, address):
    return conn.execute('SELECT 1 FROM email_suppressions WHERE address = ?',
                        (normalise_address(address),)).fetchone() is not None


def suppress(conn, address, reason):
    conn.execute('INSERT INTO email_suppressions (address, reason) VALUES (?, ?) '
                 'ON CONFLICT(address) DO UPDATE SET reason = excluded.reason',
                 (normalise_address(address), reason))


def confirmed_address(conn, user_id):
    """The account's address if it is confirmed and the account may receive mail."""
    row = conn.execute('SELECT email, email_verified_at FROM users WHERE id = ?', (user_id,)).fetchone()
    if not row or not row['email'] or not row['email_verified_at']:
        return None
    return row['email']


# --- queueing -------------------------------------------------------------------------

def enqueue(conn, kind, to, context=None, user_id=None, campaign_id=None, dedupe_key=None):
    """Render one email and put it in the outbox. Returns its id, or None if refused.

    Runs in the caller's transaction and never commits: the email exists exactly
    when the change that caused it does. See the module docstring for refusals.
    """
    spec = KINDS[kind]
    to = normalise_address(to)
    if not looks_like_email(to) or is_suppressed(conn, to):
        return None
    context = dict(context or {})
    headers = {}
    if user_id is not None:
        user = conn.execute('SELECT username, email, email_verified_at, is_active FROM users '
                            'WHERE id = ?', (user_id,)).fetchone()
        if not user:
            return None
        if not user['is_active'] and not spec.inactive_ok:
            return None
        if spec.confirmed_only and (not user['email_verified_at']
                                    or normalise_address(user['email']) != to):
            return None
        if spec.category and not wants(conn, user_id, spec.category):
            return None
        context.setdefault('username', user['username'])
        if spec.category:
            link = unsubscribe_url(user_id, spec.category)
            context['unsubscribe_url'] = link
            headers['List-Unsubscribe'] = f'<{link}>'
            headers['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'
    elif spec.category or spec.confirmed_only:
        raise ValueError(f'{kind} email needs a user_id')
    context.setdefault('app_url', app_url())
    context.setdefault('settings_url', f'{app_url()}/settings?zone=account')
    context.setdefault('privacy_url', f'{app_url()}/privacy')
    context.setdefault('unsubscribe_url', None)
    subject, html, text = render(kind, context)
    cursor = conn.execute(
        'INSERT OR IGNORE INTO email_outbox (kind, sender, to_address, user_id, campaign_id, '
        'subject, html_body, text_body, headers_json, dedupe_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (kind, spec.sender, to, user_id, campaign_id, subject, html, text,
         json.dumps(headers), dedupe_key))
    if not cursor.rowcount:
        return None
    return cursor.lastrowid


def enqueue_for_user(conn, kind, user_id, context=None, **kwargs):
    """enqueue to the account's confirmed address; None when it has none."""
    address = confirmed_address(conn, user_id)
    if not address:
        return None
    return enqueue(conn, kind, address, context, user_id=user_id, **kwargs)


# --- transports -----------------------------------------------------------------------

SENT = []  # the memory backend's mailbox, for tests


class PermanentFailure(Exception):
    """The server refused the message for good: retrying will not help."""


def build_message(row):
    msg = EmailMessage()
    msg['From'] = sender_address(row['sender'])
    msg['To'] = row['to_address']
    msg['Subject'] = row['subject']
    msg['Message-ID'] = make_msgid(domain=domain())
    if reply_to():
        msg['Reply-To'] = reply_to()
    for name, value in json.loads(row['headers_json'] or '{}').items():
        msg[name] = value
    msg.set_content(row['text_body'])
    msg.add_alternative(row['html_body'], subtype='html')
    # Each allowlisted image the HTML refers to, once, under the Content-ID it
    # was written with - including mail queued before there was more than the logo.
    html_part = msg.get_payload()[1]
    for name in assets_in(row['html_body']):
        path = asset_path(name)
        if path.exists():
            html_part.add_related(path.read_bytes(), 'image', 'png', cid=f'<{name}@{_ASSET_DOMAIN}>',
                                  filename='neural-log.png' if name == 'logo' else f'{name}.png',
                                  disposition='inline')
    return msg


def _send_smtp(msg):
    host = os.environ.get('NEURAL_LOG_SMTP_HOST', '')
    port = int(os.environ.get('NEURAL_LOG_SMTP_PORT') or 587)
    user = os.environ.get('NEURAL_LOG_SMTP_USER', '')
    password = os.environ.get('NEURAL_LOG_SMTP_PASSWORD', '')
    context = ssl.create_default_context()
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
            server.starttls(context=context)
        with server:
            if user:
                server.login(user, password)
            server.send_message(msg)
    except smtplib.SMTPRecipientsRefused as exc:
        raise PermanentFailure(str(exc)) from exc
    except smtplib.SMTPResponseException as exc:
        if 500 <= exc.smtp_code < 600:
            raise PermanentFailure(f'{exc.smtp_code} {exc.smtp_error!r}') from exc
        raise


def _send_file(msg):
    folder = Path(os.environ.get('NEURAL_LOG_EMAIL_DIR') or ROOT / '.tmp' / 'outbox')
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    (folder / f'{stamp}-{uuid.uuid4().hex[:6]}.eml').write_bytes(bytes(msg))


def deliver(msg):
    chosen = backend()
    if chosen == 'smtp':
        _send_smtp(msg)
    elif chosen == 'file':
        _send_file(msg)
    elif chosen == 'memory':
        SENT.append(msg)
    else:
        raise RuntimeError(f'email backend {chosen!r} does not send')


# --- the sender -----------------------------------------------------------------------

LEASE_NAME = 'email_outbox'
LEASE_SECONDS = 300
POLL_SECONDS = 10
BATCH = 50
MAX_ATTEMPTS = 6
_BACKOFF = (60, 300, 1800, 7200, 21600)


def retry_delay(attempts):
    return _BACKOFF[min(attempts, len(_BACKOFF)) - 1]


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


def run_due(get_db_connection, now=None, holder=None, sleep=time.sleep):
    """Send what is due. Returns how many went, or None if another worker holds the lease."""
    if backend() == 'off':
        return 0
    now = now or now_utc()
    holder = holder or f'{os.getpid()}-{uuid.uuid4().hex[:8]}'
    conn = get_db_connection()
    acquired = False
    try:
        due_sql = ("SELECT * FROM email_outbox WHERE status = 'queued' AND next_attempt_at <= ? "
                   'ORDER BY id LIMIT ?')
        if not conn.execute(due_sql, (_stamp(now), 1)).fetchone():
            return 0
        acquired = _acquire(conn, holder)
        if not acquired:
            return None
        gap = 1.0 / rate_per_second()
        sent = 0
        for row in conn.execute(due_sql, (_stamp(now), BATCH)).fetchall():
            if is_suppressed(conn, row['to_address']):
                conn.execute("UPDATE email_outbox SET status = 'suppressed' WHERE id = ?", (row['id'],))
                conn.commit()
                continue
            msg = build_message(row)
            attempts = row['attempts'] + 1
            try:
                deliver(msg)
            except PermanentFailure as exc:
                conn.execute("UPDATE email_outbox SET status = 'failed', attempts = ?, last_error = ? "
                             'WHERE id = ?', (attempts, str(exc)[:500], row['id']))
                log.warning('email %s (%s) refused: %s', row['id'], row['kind'], exc)
            except Exception as exc:  # noqa: BLE001 - a bad send must not stop the batch
                if attempts >= MAX_ATTEMPTS:
                    conn.execute("UPDATE email_outbox SET status = 'failed', attempts = ?, "
                                 'last_error = ? WHERE id = ?', (attempts, str(exc)[:500], row['id']))
                else:
                    conn.execute('UPDATE email_outbox SET attempts = ?, last_error = ?, '
                                 'next_attempt_at = ? WHERE id = ?',
                                 (attempts, str(exc)[:500],
                                  _stamp(now + timedelta(seconds=retry_delay(attempts))), row['id']))
                log.warning('email %s (%s) attempt %s failed: %s', row['id'], row['kind'], attempts, exc)
            else:
                conn.execute("UPDATE email_outbox SET status = 'sent', attempts = ?, sent_at = ?, "
                             'message_id = ?, last_error = NULL WHERE id = ?',
                             (attempts, _stamp(now_utc()), msg['Message-ID'], row['id']))
                sent += 1
            if KINDS.get(row['kind']) and KINDS[row['kind']].has_link_secret:
                _blank_if_settled(conn, row['id'])
            conn.commit()
            if gap and sleep:
                sleep(gap)
        return sent
    finally:
        try:
            if acquired:
                _release(conn, holder)
        finally:
            conn.close()


BLANKED = '[Removed after sending: this email carried a one-time link or code.]'


def _blank_if_settled(conn, outbox_id):
    """Once a message holding a live link has gone (or never will), drop its body.

    A database copy should not hold working reset links or invite codes. Only
    the subject and the delivery record stay.
    """
    conn.execute("UPDATE email_outbox SET html_body = ?, text_body = ? "
                 "WHERE id = ? AND status IN ('sent', 'failed', 'suppressed')",
                 (BLANKED, BLANKED, outbox_id))


_started = False
_start_lock = threading.Lock()


def start(get_db_connection):
    """Start the sender in this process. Idempotent; NEURAL_LOG_EMAIL_SENDER=0 turns it off.

    Called from Gunicorn's post_fork like the other jobs: one thread per
    worker, a lease so only one sends at a time.
    """
    global _started
    if os.environ.get('NEURAL_LOG_EMAIL_SENDER', '1') == '0':
        return
    with _start_lock:
        if _started:
            return
        _started = True
    holder = f'{os.getpid()}-{uuid.uuid4().hex[:8]}'
    log.info('email sender: backend %s', backend())

    def loop():
        stop = threading.Event()
        stop.wait(random.uniform(2, 8))
        while True:
            try:
                run_due(get_db_connection, holder=holder)
            except Exception:  # noqa: BLE001 - the thread must outlive one bad pass
                log.exception('email sender: pass failed')
            stop.wait(POLL_SECONDS)

    threading.Thread(target=loop, name='email-sender', daemon=True).start()


def outbox_summary(conn, limit=50):
    """For the admin page: counts by status and the most recent messages (no bodies)."""
    counts = {row['status']: row['n'] for row in conn.execute(
        'SELECT status, COUNT(*) AS n FROM email_outbox GROUP BY status')}
    recent = [dict(row) for row in conn.execute(
        'SELECT id, kind, sender, to_address, subject, status, attempts, last_error, created_at, '
        'sent_at FROM email_outbox ORDER BY id DESC LIMIT ?', (limit,))]
    return {'backend': backend(), 'counts': counts, 'recent': recent}


# --- routes ---------------------------------------------------------------------------

_login_required = None


def init_email(app, get_db_connection, login_required):
    global _secret, _get_db, _login_required
    _secret = app.secret_key
    _get_db = get_db_connection
    _login_required = login_required

    @app.route('/api/email/preferences', methods=['GET'])
    @login_required
    def email_preferences_get():
        from flask import session
        conn = get_db_connection()
        try:
            user = conn.execute('SELECT email, email_verified_at FROM users WHERE id = ?',
                                (session['user_id'],)).fetchone()
            return jsonify({
                'email': user['email'] or '',
                'confirmed': bool(user['email'] and user['email_verified_at']),
                **preferences(conn, session['user_id']),
            })
        finally:
            conn.close()

    @app.route('/api/email/preferences', methods=['PUT'])
    @login_required
    def email_preferences_put():
        from flask import session
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'success': False, 'message': 'Send a JSON object.'}), 400
        letter = data.get('weekly_letter')
        news = data.get('product_news')
        if news is not None and not isinstance(news, bool):
            return jsonify({'success': False, 'message': 'product_news is true or false.'}), 400
        conn = get_db_connection()
        try:
            try:
                prefs = set_preferences(conn, session['user_id'], letter, news)
            except ValueError as exc:
                return jsonify({'success': False, 'message': str(exc)}), 400
            conn.commit()
            return jsonify({'success': True, **prefs})
        finally:
            conn.close()

    app.register_blueprint(email_bp)


@email_bp.route('/email/unsubscribe', methods=['GET', 'POST'])
def unsubscribe():
    """One click from an email's footer or the mail app's own Unsubscribe button.

    GET shows a page with a button (link scanners fetch links, so a GET must not
    change anything); POST does it, which is what RFC 8058 one-click sends. The
    signed token is the authority, so this path needs no session and is exempt
    from CSRF (security.COOKIELESS_PATHS).
    """
    token = request.values.get('t', '')
    parsed = read_unsubscribe_token(token)
    if not parsed:
        return render_template('email_unsubscribe.html', state='invalid', category=None,
                               token=''), 400
    user_id, category = parsed
    # HEAD is a GET without the body (link checkers and mail scanners send it),
    # so it must not change anything either.
    if request.method in ('GET', 'HEAD'):
        return render_template('email_unsubscribe.html', state='ask', category=category, token=token)
    conn = _get_db()
    try:
        if category == LETTER:
            set_preferences(conn, user_id, weekly_letter='off')
        else:
            set_preferences(conn, user_id, product_news=False)
        conn.commit()
    finally:
        conn.close()
    return render_template('email_unsubscribe.html', state='done', category=category, token='')
