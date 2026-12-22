"""The Sunday letter, by email.

The letter is written at 08:00 on Sunday in each account's own time zone
(weekly_reviews.py). When the scheduler finds an account's letter for its due
week - written just now, printed from the template, or already written because
the person opened the Feed first - it calls `queue_letter`, which puts one email
in the outbox for that account and week.

What the email holds is the person's choice (Settings, email_preferences):

- `notice` (the default): "your letter for the week of ... is ready" and a
  button to that edition in the Feed. Nothing about the week itself, because the letter is
  about someone's health and habits and an inbox is not always private.
- `full`: the letter too, set as the Feed's newspaper - headline, summary,
  byline, the week in numbers, what's working, room to grow, next steps and the
  coverage note. The words are the stored report exactly as written (never a
  second model call); its text is model-written, so it goes through
  email_markdown.py: everything is escaped, then only paragraphs, lists, bold
  and http(s) links are allowed. The numbers come from the snapshot the report
  was written from (`metrics`, `chart`).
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

#: The SPA route for the paper; `?edition=<week_end>` opens that week's edition
#: (frontend/src/pages/Feed.tsx), and app.safe_next carries it through sign-in.
LETTER_PATH = '/feed'

#: Where a next step may link: the workspaces the report schema allows
#: (assistant/weekly.py). Anything else gets no link.
WORKSPACES = ('training', 'nutrition', 'lifestyle', 'learning')

BYLINE_PULSE = 'By Pulse, your AI assistant'
BYLINE_TEMPLATE = 'From the editor\u2019s desk \u00b7 printed from your records, no AI'
DASH = '\u2014'


def dedupe_key(user_id, week_end):
    return f'weekly-letter:{int(user_id)}:{week_end}'


def _date(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def week_label(week_end):
    """'Dec 14 to 20', or 'Nov 30 to Dec 6' across a month."""
    end = _date(week_end)
    start = end - timedelta(days=6)
    if start.month == end.month:
        return f"{start.strftime('%b')} {start.day} to {end.day}"
    return f"{start.strftime('%b')} {start.day} to {end.strftime('%b')} {end.day}"


def week_of(week_end):
    start = _date(week_end) - timedelta(days=6)
    return f"{start.strftime('%B')} {start.day}"


def week_range(week_end):
    """'December 14 \u2013 20, 2026' for the dateline."""
    end = _date(week_end)
    start = end - timedelta(days=6)
    if start.year != end.year:
        return f"{start.strftime('%B')} {start.day}, {start.year} \u2013 {end.strftime('%B')} {end.day}, {end.year}"
    if start.month != end.month:
        return f"{start.strftime('%B')} {start.day} \u2013 {end.strftime('%B')} {end.day}, {end.year}"
    return f"{start.strftime('%B')} {start.day} \u2013 {end.day}, {end.year}"


def letter_url(week_end):
    return f'{mailer.app_url()}{LETTER_PATH}?edition={_date(week_end).isoformat()}'


def _text(value):
    return value.strip() if isinstance(value, str) else ''


# --- the week in numbers ---------------------------------------------------------------
#
# Figures come only from the snapshot the letter was written from (feed_api.
# _snapshot), so the numbers and the words describe the same week. Counts
# (workouts, sets, learning) are totals: a week with records and no workout is
# a real 0. Measurements (sleep, steps, water, protein) are averages over the
# days that have one, with how many days that was - never padded with zeros -
# and a week with none is a dash. No figure is called good or bad.

def _days(value):
    return [day for day in value if isinstance(day, dict)] if isinstance(value, list) else []


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _observed(day):
    return bool(_number(day.get('sessions')) or _number(day.get('study_minutes')) or any(
        _number(day.get(key)) is not None for key in ('calories', 'sleep_minutes', 'water_ml', 'steps', 'mood', 'protein_g')))


def _present(days, key):
    return [n for n in (_number(day.get(key)) for day in days) if n is not None]


def _total(days, key, only=None):
    return sum(_number(day.get(key)) or 0 for day in days if only is None or day.get(only))


def _hours(minutes):
    minutes = int(round(minutes))
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f'{rest} min'
    return f'{hours} h {rest:02d} min' if rest else f'{hours} h'


def _average(values):
    return sum(values) / len(values) if values else None


def _figures(days):
    """{key: (display, days_with_values)} for one week, or {} if nothing was recorded."""
    days = _days(days)
    if not any(_observed(day) for day in days):
        return {}
    sleep, steps = _present(days, 'sleep_minutes'), _present(days, 'steps')
    water, protein = _present(days, 'water_ml'), _present(days, 'protein_g')
    figures = {
        'workouts': (str(_total(days, 'sessions')), None),
        'sets': (str(_total(days, 'sets', only='sessions')), None),
        'learning': (_hours(_total(days, 'study_minutes')), None),
        'recorded': (f'{sum(1 for day in days if _observed(day))} of {len(days)}', None),
    }
    if sleep:
        figures['sleep'] = (_hours(_average(sleep)), len(sleep))
    if steps:
        figures['steps'] = (f'{round(_average(steps)):,}', len(steps))
    if water:
        figures['water'] = (f'{_average(water) / 1000:.1f} L', len(water))
    if protein:
        figures['protein'] = (f'{round(_average(protein))} g', len(protein))
    return figures


METRICS = (
    # key, label, note when averaged ({n} days with a value)
    ('workouts', 'Workouts', None),
    ('sets', 'Training sets', None),
    ('sleep', 'Sleep, average night', '{n} of 7 nights recorded'),
    ('learning', 'Learning time', None),
    ('steps', 'Steps, daily average', '{n} of 7 days recorded'),
    ('water', 'Water, daily average', '{n} of 7 days recorded'),
    ('protein', 'Protein, daily average', '{n} of 7 days recorded'),
    ('recorded', 'Days with records', None),
)


def metrics(snapshot):
    """(rows, compare) for the metric table. A row appears when either week has
    the measure; `compare` when last week has any records at all."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    now, before = _figures(snapshot.get('days')), _figures(snapshot.get('previous_days'))
    if not now:
        return [], False
    rows = []
    for key, label, note in METRICS:
        if key not in now and key not in before:
            continue
        if key in ('workouts', 'sets') and now[key][0] == '0' and before.get(key, ('0',))[0] == '0':
            continue
        if key == 'learning' and now[key][0] == '0 min' and before.get(key, ('0 min',))[0] == '0 min':
            continue
        value, count = now.get(key, (DASH, None))
        rows.append({'label': label, 'value': value,
                     'previous': before.get(key, (DASH, None))[0],
                     'note': note.format(n=count) if note and count is not None else ''})
    return rows, bool(before)


CHARTS = (
    # key, caption, how one day's value is shown above its bar
    ('sleep_minutes', 'Sleep each night, hours', lambda v: f'{v / 60:.1f}'),
    ('steps', 'Steps each day, thousands', lambda v: f'{v / 1000:.1f}'),
    ('study_minutes', 'Learning each day, minutes', lambda v: f'{round(v)}'),
)
CHART_HEIGHT = 72


def chart(snapshot):
    """One small bar chart for the first measure with at least four days on
    record, or None. Bars are table cells, so it needs no images or script."""
    days = _days((snapshot or {}).get('days') if isinstance(snapshot, dict) else None)
    if len(days) != 7:
        return None
    for key, caption, show in CHARTS:
        values = [_number(day.get(key)) for day in days]
        if key == 'study_minutes':
            values = [v if v else None for v in values]
        recorded = [v for v in values if v is not None]
        if len(recorded) < 4 or max(recorded) <= 0:
            continue
        top = max(recorded)
        bars = []
        for day, value in zip(days, values):
            try:
                label = _date(day.get('date')).strftime('%a')
            except (TypeError, ValueError):
                label = ''
            height = 0 if value is None else max(2, round(value / top * CHART_HEIGHT))
            bars.append({'day': label, 'height': height, 'space': CHART_HEIGHT - height,
                         'value': DASH if value is None else show(value)})
        return {'caption': caption, 'bars': bars, 'height': CHART_HEIGHT}
    return None


def _items(report, key):
    items = []
    for item in report.get(key) or []:
        if not isinstance(item, dict):
            continue
        title, body = _text(item.get('title')), _text(item.get('body'))
        if not (title or body):
            continue
        workspace = item.get('workspace') if item.get('workspace') in WORKSPACES else None
        items.append({'title': title,
                      'body_html': email_markdown.to_html(body, tone='paper'),
                      'body_text': email_markdown.to_text(body),
                      'workspace': workspace,
                      'url': f'{mailer.app_url()}/{workspace}' if workspace else None})
    return items


def letter_context(report, source=None, snapshot=None):
    """The letter's parts, ready for templates/email/weekly_letter.*

    Everything is the stored report, as written - this never asks a model
    anything - plus figures from the snapshot it was written from.
    """
    report = report if isinstance(report, dict) else {}
    summary, coverage = _text(report.get('summary')), _text(report.get('coverage_note'))
    rows, compare = metrics(snapshot)
    return {
        'title': _text(report.get('title')) or 'Your week, reported',
        'summary_html': email_markdown.to_html(summary, tone='paper'),
        'summary_text': email_markdown.to_text(summary),
        'strengths': _items(report, 'strengths'),
        'opportunities': _items(report, 'opportunities'),
        'next_steps': _items(report, 'next_steps'),
        'coverage_text': email_markdown.to_text(coverage),
        'template': source == 'template',
        'byline': BYLINE_TEMPLATE if source == 'template' else BYLINE_PULSE,
        'metrics': rows,
        'compare': compare,
        'chart': chart(snapshot),
    }


def edition_number(conn, user_id, week_end):
    """This edition's number in the person's paper, counted as the Feed counts:
    their written letters, oldest first."""
    row = conn.execute('SELECT COUNT(*) AS n FROM weekly_posts WHERE user_id = ? AND report IS NOT NULL '
                       'AND week_end <= ?', (user_id, str(week_end))).fetchone()
    return int(row['n']) if row and row['n'] else None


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
        'letter_url': letter_url(week_end),
        'letter': None,
    }
    # Only `full` carries anything about the week itself. `notice` is the
    # date and a link, nothing else.
    if mode == 'full' and post and post.get('report'):
        context['letter'] = letter_context(post['report'], post.get('source'), post.get('snapshot'))
        context['week_range'] = week_range(week_end)
        context['edition'] = edition_number(conn, user_id, week_end)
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
