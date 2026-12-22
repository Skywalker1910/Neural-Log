"""The admin's side of email: what is queued and sent, product news, and the do-not-send list.

mailer.py sends everything; this is the domain side of what an admin sees and
the one kind of email a person writes by hand, product news (news@). The
routes are in the admin center (admin/zones/mail.py).

## Product news

An update is a subject and a body in the small Markdown that email_markdown.py
allows (paragraphs, lists, **bold**, http(s) links; everything else is shown as
typed). The composer works in three steps, so nothing goes to everyone by
accident:

1. **Preview** renders the draft through the real `news` template, for a
   sandboxed iframe, with its plain-text twin.
2. **Send a test** queues the draft to the admin's own confirmed address only.
   It is not a campaign and is not counted anywhere.
3. **Send** names the number of people the admin was shown (`confirm_count`).
   If that is no longer the number of recipients - someone confirmed an address
   or switched news off meanwhile - it is refused with the new number, so the
   admin always confirms a fresh count. The same subject and body sent again
   within ten minutes is refused as a double click.

Recipients are active, non-synthetic accounts with a confirmed address that is
not on the do-not-send list and product news switched on - exactly the ones
mailer.enqueue would accept, so the count shown is the count queued. Each
email carries its own one-click unsubscribe link and List-Unsubscribe headers
(mailer does that for every optional kind).

## Routes

    GET    /api/admin/email/outbox                backend, counts by status, recent messages (no bodies)
    POST   /api/admin/email/news/preview          {subject, body} -> {subject, html, text}
    POST   /api/admin/email/news/test             {subject, body} -> queued to the admin's own address
    GET    /api/admin/email/news/recipients       {count}
    POST   /api/admin/email/news/send             {subject, body, confirm_count}
    GET    /api/admin/email/campaigns             past updates with queued/sent/failed/suppressed counts
    GET    /api/admin/email/suppressions          the do-not-send list
    POST   /api/admin/email/suppressions          {address} -> added with reason 'admin'
    DELETE /api/admin/email/suppressions?address= removed
"""
import re

from flask import jsonify

import email_markdown
import mailer

SUBJECT_MAX = 120
BODY_MAX = 20_000
DOUBLE_SEND_MINUTES = 10
_CONTROL = re.compile(r'[\x00-\x1f\x7f]')
_STATUSES = ('queued', 'sent', 'failed', 'suppressed')


def _bad(message, status=400, **extra):
    return jsonify({'success': False, 'message': message, **extra}), status


def _draft(data):
    """(subject, body, error) from a request body."""
    if not isinstance(data, dict):
        return None, None, 'Send a JSON object.'
    subject, body = data.get('subject'), data.get('body')
    if not isinstance(subject, str) or not isinstance(body, str):
        return None, None, 'A subject and a body are both needed.'
    subject = ' '.join(subject.split())
    body = body.replace('\r\n', '\n').strip()
    if not subject:
        return None, None, 'Write a subject.'
    if len(subject) > SUBJECT_MAX:
        return None, None, f'Keep the subject to {SUBJECT_MAX} characters.'
    if _CONTROL.search(subject):
        return None, None, 'The subject cannot hold control characters.'
    if not body:
        return None, None, 'Write the update itself.'
    if len(body) > BODY_MAX:
        return None, None, f'Keep the update to {BODY_MAX:,} characters.'
    return subject, body, None


def _preheader(body):
    text = ' '.join(re.sub(r'[*\[\]()#]|https?://\S+|^\s*[-*\u2022]\s+', ' ', body, flags=re.M).split())
    return text[:110] + ('...' if len(text) > 110 else '')


def news_context(subject, body, heading=None):
    return {
        'subject': subject,
        'heading': heading or subject,
        'preheader': _preheader(body),
        'body_html': email_markdown.to_html(body),
        'body_text': email_markdown.to_text(body),
        'sections': email_markdown.sections(body),
    }


def recipients(conn):
    """[(user_id, address)] who would receive product news right now."""
    rows = conn.execute(
        'SELECT u.id, u.email FROM users u '
        'LEFT JOIN email_preferences p ON p.user_id = u.id '
        'WHERE COALESCE(u.is_active, 0) != 0 AND COALESCE(u.is_synthetic, 0) = 0 '
        "AND u.email IS NOT NULL AND TRIM(u.email) != '' AND u.email_verified_at IS NOT NULL "
        'AND COALESCE(p.product_news, 1) = 1 '
        'AND LOWER(TRIM(u.email)) NOT IN (SELECT address FROM email_suppressions) '
        'ORDER BY u.id').fetchall()
    return [(row['id'], row['email']) for row in rows if mailer.looks_like_email(row['email'])]


def campaigns(conn, limit=50):
    rows = [dict(row) for row in conn.execute(
        'SELECT c.id, c.subject, c.body, c.created_at, c.sent_at, c.recipients, c.created_by_name AS created_by '
        'FROM email_campaigns c ORDER BY c.id DESC LIMIT ?',
        (limit,))]
    if not rows:
        return []
    ids = [row['id'] for row in rows]
    counts = {}
    for row in conn.execute(
            'SELECT campaign_id, status, COUNT(*) AS n FROM email_outbox '
            f'WHERE campaign_id IN ({", ".join("?" for _ in ids)}) GROUP BY campaign_id, status', ids):
        counts.setdefault(row['campaign_id'], {})[row['status']] = row['n']
    for row in rows:
        row['counts'] = {status: counts.get(row['id'], {}).get(status, 0) for status in _STATUSES}
    return rows
