"""Email: the outbox, product news, past campaigns and the do-not-send list.

The routes came from email_admin.py, which keeps the domain logic (the
recipient list, the draft rules, campaign counts) for anything else to use.
Two changes from the old page: a test goes to the admin's own address
(admins.email) as `news_test`, which has no unsubscribe link because there is
no account to unsubscribe; and sending to everyone needs a fresh code.
"""
from flask import jsonify, request

import email_admin as news
import mailer
from admin import auth
from admin.server import db


def register(app):

    @app.route('/api/admin/email/outbox')
    @auth.admin_required
    def admin_email_outbox():
        conn = db()
        try:
            summary = mailer.outbox_summary(conn)
        finally:
            conn.close()
        summary['domain'] = mailer.domain()
        summary['senders'] = {name: mailer.sender_address(name) for name in mailer.SENDERS}
        return jsonify(summary)

    @app.route('/api/admin/email/news/preview', methods=['POST'])
    @auth.admin_required
    def admin_email_news_preview():
        subject, body, error = news._draft(request.get_json(silent=True))
        if error:
            return news._bad(error)
        context = {
            **news.news_context(subject, body),
            'app_url': mailer.app_url(),
            'settings_url': f'{mailer.app_url()}/settings?zone=account',
            'privacy_url': f'{mailer.app_url()}/privacy',
            'unsubscribe_url': f'{mailer.app_url()}/email/unsubscribe',
        }
        # The same template, components and Markdown as the real send; only
        # the images load from this app's /static/email/ instead of the message.
        rendered_subject, html, text = mailer.render('news', context, preview=True)
        return jsonify({'subject': rendered_subject, 'html': html, 'text': text,
                        'from': mailer.sender_address('news')})

    @app.route('/api/admin/email/news/test', methods=['POST'])
    @auth.admin_required
    def admin_email_news_test():
        subject, body, error = news._draft(request.get_json(silent=True))
        if error:
            return news._bad(error)
        address = auth.g.admin['email']
        if not address or not mailer.looks_like_email(address):
            return news._bad('Your admin account has no email address. Set one with '
                             '`python -m admin.cli set-email`.', 409)
        conn = db()
        try:
            if mailer.is_suppressed(conn, address):
                return news._bad('Your address is on the do-not-send list.', 409)
            outbox_id = mailer.enqueue(conn, 'news_test', address,
                                       news.news_context(f'[Test] {subject}', body, heading=subject))
            if not outbox_id:
                return news._bad('The test could not be queued.', 409)
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'id': outbox_id, 'to': address})

    @app.route('/api/admin/email/news/recipients')
    @auth.admin_required
    def admin_email_news_recipients():
        conn = db()
        try:
            return jsonify({'count': len(news.recipients(conn))})
        finally:
            conn.close()

    @app.route('/api/admin/email/news/send', methods=['POST'])
    @auth.confirm_required
    def admin_email_news_send():
        data = request.get_json(silent=True)
        subject, body, error = news._draft(data)
        if error:
            return news._bad(error)
        confirm = data.get('confirm_count')
        if not isinstance(confirm, int) or isinstance(confirm, bool):
            return news._bad('confirm_count is the number of people you were shown.')
        conn = db()
        try:
            people = news.recipients(conn)
            if not people:
                return news._bad('Nobody can receive product news yet.', 409, count=0)
            if confirm != len(people):
                return news._bad(f'The number of recipients is now {len(people)}, not {confirm}. '
                                 'Check it and confirm again.', 409, count=len(people))
            recent = conn.execute(
                'SELECT id FROM email_campaigns WHERE subject = ? AND body = ? '
                "AND created_at > datetime('now', ?)",
                (subject, body, f'-{news.DOUBLE_SEND_MINUTES} minutes')).fetchone()
            if recent:
                return news._bad('This update was sent a moment ago.', 409, campaign_id=recent['id'])
            campaign_id = conn.execute(
                'INSERT INTO email_campaigns (subject, body, created_by, created_by_name) VALUES (?, ?, ?, ?)',
                (subject, body, auth.actor_id(), auth.actor_name())).lastrowid
            context = news.news_context(subject, body)
            queued = 0
            for user_id, address in people:
                if mailer.enqueue(conn, 'news', address, context, user_id=user_id, campaign_id=campaign_id,
                                  dedupe_key=f'news:{campaign_id}:{user_id}'):
                    queued += 1
            conn.execute("UPDATE email_campaigns SET recipients = ?, sent_at = datetime('now') WHERE id = ?",
                         (queued, campaign_id))
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'campaign_id': campaign_id, 'queued': queued})

    @app.route('/api/admin/email/campaigns')
    @auth.admin_required
    def admin_email_campaigns():
        conn = db()
        try:
            return jsonify({'campaigns': news.campaigns(conn)})
        finally:
            conn.close()

    @app.route('/api/admin/email/suppressions')
    @auth.admin_required
    def admin_email_suppressions():
        conn = db()
        try:
            rows = conn.execute('SELECT address, reason, created_at FROM email_suppressions '
                                'ORDER BY created_at DESC, address').fetchall()
        finally:
            conn.close()
        return jsonify({'suppressions': [dict(row) for row in rows]})

    @app.route('/api/admin/email/suppressions', methods=['POST'])
    @auth.admin_required
    def admin_email_suppress():
        data = request.get_json(silent=True)
        address = data.get('address') if isinstance(data, dict) else None
        if not isinstance(address, str) or not mailer.looks_like_email(address):
            return news._bad('That does not look like an email address.')
        conn = db()
        try:
            mailer.suppress(conn, address, 'admin')
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True, 'address': mailer.normalise_address(address)})

    @app.route('/api/admin/email/suppressions', methods=['DELETE'])
    @auth.admin_required
    def admin_email_unsuppress():
        address = mailer.normalise_address(request.args.get('address'))
        if not address:
            return news._bad('Name the address to remove.')
        conn = db()
        try:
            removed = conn.execute('DELETE FROM email_suppressions WHERE address = ?', (address,)).rowcount
            conn.commit()
        finally:
            conn.close()
        if not removed:
            return news._bad('That address is not on the list.', 404)
        return jsonify({'success': True})
