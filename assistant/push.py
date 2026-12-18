"""Web Push: telling a phone that Pulse left a note.

Opt-in, and optional twice over. Without VAPID keys in the environment push is
simply unavailable (the Settings section says so); without a subscription a
person gets their notes in the app only. Nothing here is on the request path:
the scheduler calls `deliver` from its background thread after writing a note.

## Why an interface

Sending is one function, `Sender.send(subscription, payload) -> status`, so the
tests use a fake that records what it was given and the real one can be swapped
without touching the scheduler. The real one is pywebpush, imported lazily: the
package (with `cryptography`) costs nothing in a worker that never sends, and
the app still starts on a machine where it is not installed.

## What a push says

Title, a short body and the path to open. Push services can see the size and
timing of a message but not its content (it is encrypted to the device's key),
and the content is no more than the note itself.

Expired subscriptions (the push service answers 404 or 410) are deleted, which
is the protocol's way of saying the person uninstalled the app or revoked
permission.
"""
import json
import logging
import os

log = logging.getLogger(__name__)

GONE = (404, 410)
TTL_SECONDS = 4 * 3600        # a brief that arrives at noon is not a morning brief


def _env(name):
    return (os.environ.get(name) or '').strip()


def public_key():
    """The application server key the browser subscribes with, or ''."""
    return _env('PULSE_VAPID_PUBLIC_KEY')


def configured():
    """Whether this instance can send push at all."""
    subject = _env('PULSE_VAPID_SUBJECT')
    return bool(public_key() and _env('PULSE_VAPID_PRIVATE_KEY')
                and subject.startswith(('mailto:', 'https://')))


class WebPushSender:
    """The real sender. Never constructed in tests."""

    def send(self, subscription, payload):
        from pywebpush import WebPushException, webpush

        try:
            response = webpush(
                subscription_info={'endpoint': subscription['endpoint'],
                                   'keys': {'p256dh': subscription['p256dh'], 'auth': subscription['auth']}},
                data=payload,
                vapid_private_key=_env('PULSE_VAPID_PRIVATE_KEY'),
                # A fresh dict each time: pywebpush adds `aud` and `exp` to it.
                vapid_claims={'sub': _env('PULSE_VAPID_SUBJECT')},
                ttl=TTL_SECONDS,
                timeout=10,
            )
            return getattr(response, 'status_code', 201)
        except WebPushException as error:
            response = getattr(error, 'response', None)
            return getattr(response, 'status_code', 0) or 0


_override = None


def set_sender(sender):
    """Tests install a fake here; None restores the default."""
    global _override
    _override = sender


def sender():
    """The sender to use, or None when push is not configured."""
    if _override is not None:
        return _override
    if not configured():
        return None
    try:
        import pywebpush  # noqa: F401
    except ImportError:
        log.warning('Pulse push: VAPID keys are set but pywebpush is not installed')
        return None
    return WebPushSender()


def deliver(conn, user_id, message, push_sender=None):
    """Push `message` ({title, body, url, tag}) to each of this person's devices.

    Returns how many accepted it. Failures are logged and swallowed: a push that
    does not arrive leaves the note in the app, which is where it lives anyway.
    """
    push_sender = push_sender or sender()
    if push_sender is None:
        return 0
    payload = json.dumps(message)
    delivered = 0
    for row in conn.execute('SELECT id, endpoint, p256dh, auth FROM push_subscriptions WHERE user_id = ?',
                            (user_id,)).fetchall():
        try:
            status = push_sender.send(dict(row), payload)
        except Exception:  # noqa: BLE001 - one device must not stop the rest
            log.exception('Pulse push: send failed')
            continue
        if status in GONE:
            conn.execute('DELETE FROM push_subscriptions WHERE id = ?', (row['id'],))
        elif 200 <= int(status or 0) < 300:
            delivered += 1
            conn.execute("UPDATE push_subscriptions SET last_success_at = datetime('now') WHERE id = ?",
                         (row['id'],))
        else:
            log.warning('Pulse push: push service answered %s', status)
    conn.commit()
    return delivered
