"""The Sunday letter, by email.

The letter is written at 08:00 on Sunday in each account's own time zone
(weekly_reviews.py). When the scheduler finds an account's letter for its due
week - written just now, printed from the template, or already written because
the person opened the Feed first - it calls `queue_letter`, which puts one email
in the outbox for that account and week.

What the email holds is the person's choice (Settings, email_preferences):

- `notice` (the default): "your letter for the week of ... is ready" and a
  button to the Feed. Nothing about the week itself, because the letter is
  about someone's health and habits and an inbox is not always private.
- `full`: the letter too - headline, summary, what went well, what needs
  attention, next steps - rendered with email_markdown.py, since its text is
  model-written: everything is escaped, then only paragraphs, lists, bold and
  http(s) links are allowed.
- `off`: nothing. mailer.enqueue refuses on its own; this does not check.

Rules that keep it quiet and safe:

- one email per account and week: the outbox's dedupe_key is
  `weekly-letter:{user_id}:{week_end}`, so a retry, a second worker or the
  manual `--retry` cannot send it twice;
- only to a confirmed address, never to a synthetic (test cohort) account -
  those carry @example.invalid addresses and are never confirmed, and they
  are skipped here by name as well;
- queueing can never cost the letter: the letter is committed before this
  runs, this works inside a savepoint, and any error is logged and dropped.
"""
import logging
from datetime import date, timedelta

import email_markdown
import mailer

log = logging.getLogger(__name__)

#: The SPA route that shows the latest letter (frontend/src/pages/Feed.tsx).
LETTER_PATH = '/feed'

SECTIONS = (
    ('strengths', 'What went well'),
    ('opportunities', 'Worth a look'),
    ('next_steps', 'Next steps'),
)


def dedupe_key(user_id, week_end):
    return f'weekly-letter:{int(user_id)}:{week_end}'


def week_label(week_end):
    """'Dec 14 to 20', or 'Nov 30 to Dec 6' across a month."""
    end = week_end if isinstance(week_end, date) else date.fromisoformat(str(week_end))
    start = end - timedelta(days=6)
    if start.month == end.month:
        return f"{start.strftime('%b')} {start.day} to {end.day}"
    return f"{start.strftime('%b')} {start.day} to {end.strftime('%b')} {end.day}"


def week_of(week_end):
    end = week_end if isinstance(week_end, date) else date.fromisoformat(str(week_end))
    start = end - timedelta(days=6)
    return f"{start.strftime('%B')} {start.day}"


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def letter_context(report, source=None):
    """The letter's parts, ready for templates/email/weekly_letter.*"""
    report = report if isinstance(report, dict) else {}
    sections = []
    for key, heading in SECTIONS:
        items = []
        for item in report.get(key) or []:
            if not isinstance(item, dict):
                continue
            title, body = _text(item.get('title')), _text(item.get('body'))
            if not (title or body):
                continue
            items.append({'title': title, 'body_html': email_markdown.to_html(body),
                          'body_text': email_markdown.to_text(body)})
        if items:
            sections.append({'heading': heading, 'items': items})
    summary, coverage = _text(report.get('summary')), _text(report.get('coverage_note'))
    return {
        'title': _text(report.get('title')) or 'Your week, reported',
        'summary_html': email_markdown.to_html(summary),
        'summary_text': email_markdown.to_text(summary),
        'sections': sections,
        'coverage_html': email_markdown.to_html(coverage) if coverage else '',
        'coverage_text': email_markdown.to_text(coverage),
        'template': source == 'template',
    }


def _queue(conn, user_id, week_end, post):
    row = conn.execute('SELECT COALESCE(is_synthetic, 0) AS synthetic FROM users WHERE id = ?',
                       (user_id,)).fetchone()
    if not row or row['synthetic']:
        return None
    mode = mailer.preferences(conn, user_id)['weekly_letter']
    if mode == 'off':
        return None
    context = {
        'week_label': week_label(week_end),
        'week_of': week_of(week_end),
        'letter_url': f'{mailer.app_url()}{LETTER_PATH}',
        'letter': None,
    }
    if mode == 'full' and post and post.get('report'):
        context['letter'] = letter_context(post['report'], post.get('source'))
    return mailer.enqueue_for_user(conn, 'weekly_letter', user_id, context,
                                   dedupe_key=dedupe_key(user_id, week_end))


def queue_letter(conn, user_id, week_end, post):
    """Queue this week's letter email for one account. Returns the outbox id or None.

    Never raises: whatever goes wrong is logged and undone (a savepoint), and
    the caller commits as usual. The letter itself was committed before this.
    """
    try:
        conn.execute('SAVEPOINT weekly_letter_email')
    except Exception:  # noqa: BLE001
        log.exception('weekly letter email: no savepoint for user %s', user_id)
        return None
    try:
        outbox_id = _queue(conn, user_id, week_end, post)
    except Exception:  # noqa: BLE001 - the letter matters more than its email
        log.exception('weekly letter email: could not queue for user %s, week %s', user_id, week_end)
        try:
            conn.execute('ROLLBACK TO SAVEPOINT weekly_letter_email')
            conn.execute('RELEASE SAVEPOINT weekly_letter_email')
        except Exception:  # noqa: BLE001
            log.exception('weekly letter email: rollback failed')
        return None
    conn.execute('RELEASE SAVEPOINT weekly_letter_email')
    return outbox_id
