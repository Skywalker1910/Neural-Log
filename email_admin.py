"""The admin's side of email: what is queued and sent, product news, and the do-not-send list.

mailer.py sends everything; this is where an admin sees it and writes the one
kind of email a person writes by hand, product news (news@). Every route is
admin only.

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

from flask import jsonify, request, session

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
    text = ' '.join(re.sub(r'[*\[\]()]|https?://\S+|^\s*[-*\u2022]\s+', ' ', body, flags=re.M).split())
    return text[:110] + ('...' if len(text) > 110 else '')


def news_context(subject, body, heading=None):
    return {
        'subject': subject,
        'heading': heading or subject,
        'preheader': _preheader(body),
        'body_html': email_markdown.to_html(body),
        'body_text': email_markdown.to_text(body),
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
        'SELECT c.id, c.subject, c.body, c.created_at, c.sent_at, c.recipients, u.username AS created_by '
        'FROM email_campaigns c LEFT JOIN users u ON u.id = c.created_by ORDER BY c.id DESC LIMIT ?',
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


def init_email_admin(app, get_db_connection, admin_required):

    @app.route('/api/admin/email/outbox', methods=['GET'])
    @admin_required
    def admin_email_outbox():
        conn = get_db_connection()
        try:
            summary = mailer.outbox_summary(conn)
            summary['domain'] = mailer.domain()
            summary['senders'] = {name: mailer.sender_address(name) for name in mailer.SENDERS}
            return jsonify(summary)
        finally:
            conn.close()

    @app.route('/api/admin/email/news/preview', methods=['POST'])
    @admin_required
    def admin_email_news_preview():
        subject, body, error = _draft(request.get_json(silent=True))
        if error:
            return _bad(error)
        context = {
            **news_context(subject, body),
            'app_url': mailer.app_url(),
            'settings_url': f'{mailer.app_url()}/settings?zone=account',
            'privacy_url': f'{mailer.app_url()}/privacy',
            # Shown as it will be; the real link is signed per person at send.
            'unsubscribe_url': f'{mailer.app_url()}/email/unsubscribe',
            # The real email carries its logo inside (cid:); a browser preview
            # has no attachments, so it loads the same file from this site.
            'logo_src': mailer.LOGO_URL_PATH,
        }
        rendered_subject, html, text = mailer.render('news', context)
        return jsonify({'subject': rendered_subject, 'html': html, 'text': text,
                        'from': mailer.sender_address('news')})

    @app.route('/api/admin/email/news/test', methods=['POST'])
    @admin_required
    def admin_email_news_test():
        subject, body, error = _draft(request.get_json(silent=True))
        if error:
            return _bad(error)
        user_id = session['user_id']
        conn = get_db_connection()
        try:
            address = mailer.confirmed_address(conn, user_id)
            if not address:
                return _bad('Confirm your own email address in Settings first; tests go only there.', 409)
            if mailer.is_suppressed(conn, address):
                return _bad('Your own address is on the do-not-send list.', 409)
            if not mailer.preferences(conn, user_id)['product_news']:
                return _bad('Product news is switched off in your own email settings, '
                            'so a test cannot reach you. Switch it on to test.', 409)
            outbox_id = mailer.enqueue(conn, 'news', address,
                                       news_context(f'[Test] {subject}', body, heading=subject),
                                       user_id=user_id)
            if not outbox_id:
                return _bad('The test could not be queued.', 409)
            conn.commit()
            return jsonify({'success': True, 'id': outbox_id, 'to': address})
        finally:
            conn.close()

    @app.route('/api/admin/email/news/recipients', methods=['GET'])
    @admin_required
    def admin_email_news_recipients():
        conn = get_db_connection()
        try:
            return jsonify({'count': len(recipients(conn))})
        finally:
            conn.close()

    @app.route('/api/admin/email/news/send', methods=['POST'])
    @admin_required
    def admin_email_news_send():
        data = request.get_json(silent=True)
        subject, body, error = _draft(data)
        if error:
            return _bad(error)
        confirm = data.get('confirm_count')
        if not isinstance(confirm, int) or isinstance(confirm, bool):
            return _bad('confirm_count is the number of people you were shown.')
        conn = get_db_connection()
        try:
            people = recipients(conn)
            if not people:
                return _bad('Nobody can receive product news yet.', 409, count=0)
            if confirm != len(people):
                return _bad(f'The number of recipients is now {len(people)}, not {confirm}. '
                            'Check it and confirm again.', 409, count=len(people))
            recent = conn.execute(
                'SELECT id FROM email_campaigns WHERE subject = ? AND body = ? '
                "AND created_at > datetime('now', ?)",
                (subject, body, f'-{DOUBLE_SEND_MINUTES} minutes')).fetchone()
            if recent:
                return _bad('This update was sent a moment ago.', 409, campaign_id=recent['id'])
            campaign_id = conn.execute(
                'INSERT INTO email_campaigns (subject, body, created_by) VALUES (?, ?, ?)',
                (subject, body, session['user_id'])).lastrowid
            context = news_context(subject, body)
            queued = 0
            for user_id, address in people:
                if mailer.enqueue(conn, 'news', address, context, user_id=user_id,
                                  campaign_id=campaign_id,
                                  dedupe_key=f'news:{campaign_id}:{user_id}'):
                    queued += 1
            conn.execute("UPDATE email_campaigns SET recipients = ?, sent_at = datetime('now') WHERE id = ?",
                         (queued, campaign_id))
            conn.commit()
            return jsonify({'success': True, 'campaign_id': campaign_id, 'queued': queued})
        finally:
            conn.close()

    @app.route('/api/admin/email/campaigns', methods=['GET'])
    @admin_required
    def admin_email_campaigns():
        conn = get_db_connection()
        try:
            return jsonify({'campaigns': campaigns(conn)})
        finally:
            conn.close()

    @app.route('/api/admin/email/suppressions', methods=['GET'])
    @admin_required
    def admin_email_suppressions():
        conn = get_db_connection()
        try:
            rows = conn.execute('SELECT address, reason, created_at FROM email_suppressions '
                                'ORDER BY created_at DESC, address').fetchall()
            return jsonify({'suppressions': [dict(row) for row in rows]})
        finally:
            conn.close()

    @app.route('/api/admin/email/suppressions', methods=['POST'])
    @admin_required
    def admin_email_suppress():
        data = request.get_json(silent=True)
        address = data.get('address') if isinstance(data, dict) else None
        if not isinstance(address, str) or not mailer.looks_like_email(address):
            return _bad('That does not look like an email address.')
        conn = get_db_connection()
        try:
            mailer.suppress(conn, address, 'admin')
            conn.commit()
            return jsonify({'success': True, 'address': mailer.normalise_address(address)})
        finally:
            conn.close()

    @app.route('/api/admin/email/suppressions', methods=['DELETE'])
    @admin_required
    def admin_email_unsuppress():
        address = mailer.normalise_address(request.args.get('address'))
        if not address:
            return _bad('Name the address to remove.')
        conn = get_db_connection()
        try:
            removed = conn.execute('DELETE FROM email_suppressions WHERE address = ?', (address,)).rowcount
            conn.commit()
            if not removed:
                return _bad('That address is not on the list.', 404)
            return jsonify({'success': True})
        finally:
            conn.close()
