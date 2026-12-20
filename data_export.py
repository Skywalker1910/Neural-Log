""""Download my data": everything a person has logged, as one ZIP.

Five things in the archive, each for a different reader:

- report.html  - for the person. Opens offline in any browser, looks like the
                 app, and can be searched. Inline CSS and JS only: a report that
                 fetched a chart library from a CDN would stop working the day
                 the CDN moved, and would tell a third party who opened it.
- report.pdf   - for the hand-off: a summary that prints and files.
- data.json    - for a program: every row, grouped by table.
- csv/*.csv    - for a spreadsheet: one file per table.
- README.txt   - what all of the above is.

Which rows are "theirs" comes from account_data.py, the same list account
deletion uses, so the export and the purge cannot disagree about what exists.

The archive is built in a SpooledTemporaryFile: in memory while it is small,
spilled to the OS temp directory (/tmp in the container) if it grows. Never
under /app, which the container cannot write.
"""
import base64
import csv
import io
import json
import tempfile
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import account_data
import xp

PROJECT_ROOT = Path(__file__).resolve().parent
_LOGO_CANDIDATES = (
    PROJECT_ROOT / 'frontend' / 'public' / 'logo-192.png',
    PROJECT_ROOT / 'frontend' / 'dist' / 'logo-192.png',
)

# The report's sections: (id, title, accent, tables). The accents are the app's
# category colours from frontend/src/index.css. A table not named here lands in
# "Everything else", so a table added later is still exported and still shown.
AREAS = (
    ('account', 'Account and profile', '#a1a1a6', ('users', 'user_profile')),
    ('checkins', 'Check-ins', '#e0a93b',
     ('daily_log', 'activities', 'daily_scores', 'attribute_scores', 'milestones')),
    ('training', 'Training', '#f76b15',
     ('workout_sessions', 'exercise_sets', 'routines', 'routine_exercises', 'exercises',
      'body_measurements')),
    ('nutrition', 'Nutrition', '#3dbe72',
     ('food_entries', 'foods', 'recipes', 'recipe_ingredients', 'pantry_items', 'pantry_seeded')),
    ('lifestyle', 'Sleep and lifestyle', '#38bec9', ('sleep_entries', 'lifestyle_days')),
    ('learning', 'Learning', '#5b7cfa',
     ('learning_areas', 'learning_topics', 'learning_sessions', 'study_plans', 'study_plan_items')),
    ('goals', 'Goals', '#a96bf0', ('goals', 'goal_milestones', 'goal_habits')),
    ('habits', 'Tasks and habits', '#e0a93b',
     ('tasks', 'habits', 'habit_groups', 'habit_completions', 'habit_imports')),
    ('xp', 'Achievements and XP', '#e5484d', ('user_badges', 'daily_xp', 'xp_transactions')),
    ('pulse', 'Pulse conversations and memories', '#e5484d',
     ('ai_conversations', 'ai_messages', 'ai_memories', 'ai_memory_scans', 'ai_proposals',
      'ai_actions', 'ai_action_entities', 'ai_suggestions', 'pulse_notes', 'pulse_preferences',
      'push_subscriptions', 'ai_usage', 'ai_traces')),
    ('journal', 'Journal and weekly letters', '#a96bf0', ('weekly_posts',)),
    ('apps', 'Connected apps', '#5b7cfa', ('oauth_grants',)),
)

TABLE_LABELS = {
    'users': 'Account', 'user_profile': 'Profile and targets', 'daily_log': 'Daily check-ins',
    'activities': 'Activity log', 'daily_scores': 'Daily scores', 'attribute_scores': 'Attribute scores',
    'milestones': 'Milestones', 'workout_sessions': 'Workouts', 'exercise_sets': 'Sets',
    'routines': 'Routines', 'routine_exercises': 'Routine exercises', 'exercises': 'Your custom exercises',
    'body_measurements': 'Body measurements', 'food_entries': 'Meals logged', 'foods': 'Your custom foods',
    'recipes': 'Recipes', 'recipe_ingredients': 'Recipe ingredients', 'pantry_items': 'Pantry',
    'pantry_seeded': 'Pantry setup', 'sleep_entries': 'Sleep', 'lifestyle_days': 'Lifestyle days',
    'learning_areas': 'Learning areas', 'learning_topics': 'Topics', 'learning_sessions': 'Study sessions',
    'study_plans': 'Study plans', 'study_plan_items': 'Study plan items', 'goals': 'Goals',
    'goal_milestones': 'Goal milestones', 'goal_habits': 'Goal-habit links', 'tasks': 'Tasks',
    'habits': 'Habits and survey questions', 'habit_groups': 'Habit groups',
    'habit_completions': 'Habit completions', 'habit_imports': 'Habit imports',
    'user_badges': 'Achievements earned', 'daily_xp': 'Daily XP', 'xp_transactions': 'XP ledger',
    'ai_conversations': 'Pulse conversations', 'ai_messages': 'Pulse messages',
    'ai_memories': 'What Pulse remembers', 'ai_memory_scans': 'Memory scans',
    'ai_proposals': 'Pulse proposals', 'ai_actions': 'Pulse actions',
    'ai_action_entities': 'Rows Pulse actions touched', 'ai_suggestions': 'Pulse suggestions',
    'pulse_notes': 'Pulse notes', 'pulse_preferences': 'Pulse note settings',
    'push_subscriptions': 'Devices with notifications', 'ai_usage': 'Pulse usage',
    'ai_traces': 'Pulse request timings', 'weekly_posts': 'Weekly letters',
    'oauth_grants': 'Apps you connected',
}

FILE_GUIDE = (
    ('report.html', 'An interactive report. Open it in any web browser, offline. Search, filter, '
                    'charts and every table, styled like the app.'),
    ('report.pdf', 'This summary: an overview and counts per area, for printing or filing.'),
    ('data.json', 'Every row of yours, grouped by table, as JSON. For programs and re-imports.'),
    ('csv/<table>.csv', 'One spreadsheet-ready file per table, UTF-8 with a header row.'),
    ('README.txt', 'What each file is and how to use it.'),
)

_STAMP = '%Y-%m-%d %H:%M UTC'


# --- the data ------------------------------------------------------------------

def _jsonable(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode('ascii')
    return value


def _rows_as_dicts(table):
    columns = table['columns']
    return [dict(zip(columns, (_jsonable(v) for v in row))) for row in table['rows']]


def _column(tables, table, name):
    t = tables.get(table)
    if not t or name not in t['columns']:
        return []
    i = t['columns'].index(name)
    return [row[i] for row in t['rows']]


def _series(tables, table, x, y, where=None):
    """[(date, number)] from two columns of one table, sorted by date."""
    t = tables.get(table)
    if not t or x not in t['columns'] or y not in t['columns']:
        return []
    xi, yi = t['columns'].index(x), t['columns'].index(y)
    points = []
    for row in t['rows']:
        if where and not where(dict(zip(t['columns'], row))):
            continue
        if row[xi] is None or row[yi] is None:
            continue
        try:
            points.append((str(row[xi])[:10], float(row[yi])))
        except (TypeError, ValueError):
            continue
    return sorted(points)


def _summed(points):
    totals = {}
    for day, value in points:
        totals[day] = totals.get(day, 0) + value
    return sorted(totals.items())


def _daily_kcal(conn, user_id):
    """Calories per day, worked out from the person's meals. Derived, report only."""
    rows = conn.execute(
        'SELECT fe.date, SUM(fe.grams * f.kcal_per_100g / 100.0) AS kcal '
        'FROM food_entries fe JOIN foods f ON f.id = fe.food_id '
        'WHERE fe.user_id = ? AND f.kcal_per_100g IS NOT NULL GROUP BY fe.date ORDER BY fe.date',
        (user_id,)).fetchall()
    return [(str(r[0])[:10], round(r[1] or 0)) for r in rows if r[0]]


def _labels(conn, user_id):
    """Names for the catalogue ids the person's rows point at, report only.

    The catalogue rows themselves are not the person's and are not exported;
    the name of a food they ate is, in the sense that matters for reading.
    """
    def names(sql):
        try:
            return {str(r[0]): r[1] for r in conn.execute(sql, (user_id,))}
        except Exception:  # noqa: BLE001 - a label lookup must never fail an export
            return {}
    return {
        'food_id': names('SELECT DISTINCT f.id, f.name FROM foods f JOIN food_entries e '
                         'ON e.food_id = f.id WHERE e.user_id = ?'),
        'exercise_id': names('SELECT DISTINCT x.id, x.name FROM exercises x JOIN exercise_sets s '
                             'ON s.exercise_id = x.id JOIN workout_sessions w ON w.id = s.session_id '
                             'WHERE w.user_id = ?'),
    }


def build_summary(conn, user_id, tables, streaks=None):
    user = dict(zip(tables['users']['columns'], tables['users']['rows'][0])) if 'users' in tables else {}
    total = xp.total_xp(conn, user_id)
    level, into, needed = xp.compute_level(total)
    streaks = streaks or {}
    logged_days = len({str(d)[:10] for d in _column(tables, 'activities', 'date') if d})
    return {
        'username': user.get('username', ''),
        'email': user.get('email') or '',
        'member_since': str(user.get('created_at') or '')[:10],
        'deletion_requested_at': user.get('deletion_requested_at'),
        'purge_after': user.get('purge_after'),
        'level': level, 'total_xp': total, 'level_progress': into, 'level_span': needed,
        'current_streak': streaks.get('current_streak', 0),
        'longest_streak': streaks.get('longest_streak', 0),
        'logged_days': logged_days,
        'achievements': len(tables.get('user_badges', {}).get('rows', [])),
        'rows': sum(len(t['rows']) for t in tables.values()),
        'tables': len(tables),
    }


def _sections(tables):
    placed = set()
    sections = []
    for area_id, title, accent, names in AREAS:
        present = [n for n in names if n in tables]
        placed.update(names)
        sections.append({'id': area_id, 'title': title, 'accent': accent, 'tables': present})
    rest = [n for n in tables if n not in placed]
    sections.append({'id': 'other', 'title': 'Everything else', 'accent': '#a1a1a6', 'tables': rest})
    return sections


def _charts(conn, user_id, tables):
    """{section id: [chart spec]}: small series the report's own script draws."""
    def spec(title, kind, points, color, unit=''):
        return {'title': title, 'kind': kind, 'points': points, 'color': color, 'unit': unit}

    charts = {
        'checkins': [spec('Check-in completion', 'line',
                          _series(tables, 'daily_log', 'date', 'completion_pct'), '#e0a93b', '%')],
        'training': [
            spec('Body weight', 'line', _series(tables, 'body_measurements', 'date', 'value',
                                                lambda r: r.get('metric') == 'weight'), '#f76b15'),
            spec('Workout volume', 'bar', _summed(_series(tables, 'workout_sessions', 'date',
                                                          'total_volume')), '#f76b15'),
        ],
        'nutrition': [spec('Calories per day', 'bar', _daily_kcal(conn, user_id), '#3dbe72', 'kcal')],
        'lifestyle': [
            spec('Sleep', 'line', [(d, round(v / 60, 2)) for d, v in
                                   _series(tables, 'sleep_entries', 'date', 'duration_minutes')],
                 '#38bec9', 'h'),
            spec('Steps', 'bar', _series(tables, 'lifestyle_days', 'date', 'steps'), '#3dbe72'),
        ],
        'learning': [spec('Study minutes per day', 'bar',
                          _summed(_series(tables, 'learning_sessions', 'date', 'duration_minutes')),
                          '#5b7cfa', 'min')],
        'xp': [spec('XP per day', 'bar', _series(tables, 'daily_xp', 'date', 'total_xp'), '#e5484d', 'XP')],
    }
    return {k: [c for c in v if len(c['points']) >= 2] for k, v in charts.items()}


def _journal(tables):
    t = tables.get('lifestyle_days')
    if not t or 'journal' not in t['columns']:
        return []
    di, ji = t['columns'].index('date'), t['columns'].index('journal')
    entries = [(str(r[di]), r[ji]) for r in t['rows'] if r[ji] and str(r[ji]).strip()]
    return sorted(entries, reverse=True)


# --- the files -----------------------------------------------------------------

def _logo_bytes():
    for path in _LOGO_CANDIDATES:
        try:
            return path.read_bytes()
        except OSError:
            continue
    return None


def _safe_json_for_script(payload):
    """JSON that cannot close the <script> element it sits in."""
    text = json.dumps(payload, ensure_ascii=False, default=str, separators=(',', ':'))
    return (text.replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')
            .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))


def render_html(summary, tables, sections, charts, labels, journal, generated_at):
    logo = _logo_bytes()
    logo_uri = ('data:image/png;base64,' + base64.b64encode(logo).decode('ascii')) if logo else ''
    payload = {
        'summary': summary, 'generated_at': generated_at, 'sections': sections,
        'charts': charts, 'labels': labels, 'table_labels': TABLE_LABELS,
        'journal': journal,
        'tables': {name: {'columns': t['columns'],
                          'rows': [[_jsonable(v) for v in row] for row in t['rows']]}
                   for name, t in tables.items()},
    }
    return (_HTML_TEMPLATE
            .replace('__LOGO__', logo_uri)
            .replace('__DATA__', _safe_json_for_script(payload)))


def _write_csv(zf, name, table):
    with zf.open(f'csv/{name}.csv', 'w') as raw:
        text = io.TextIOWrapper(raw, encoding='utf-8-sig', newline='')
        writer = csv.writer(text)
        writer.writerow(table['columns'])
        for row in table['rows']:
            writer.writerow(['' if v is None else _jsonable(v) for v in row])
        text.flush()
        text.detach()


def _write_json(zf, summary, tables, generated_at):
    with zf.open('data.json', 'w') as raw:
        text = io.TextIOWrapper(raw, encoding='utf-8')
        text.write('{"format": "neural-log-export", "version": 1, ')
        text.write(f'"generated_at": {json.dumps(generated_at)}, ')
        text.write(f'"summary": {json.dumps(summary, default=str)}, "tables": {{')
        for i, (name, table) in enumerate(tables.items()):
            if i:
                text.write(', ')
            text.write(f'{json.dumps(name)}: ')
            json.dump(_rows_as_dicts(table), text, ensure_ascii=False, default=str)
        text.write('}}\n')
        text.flush()
        text.detach()


def render_readme(summary, tables, generated_at):
    lines = [
        'NEURAL LOG - YOUR DATA',
        '=' * 22,
        '',
        f"Account:    {summary['username']}",
        f'Generated:  {generated_at}',
        f"Contents:   {summary['rows']} rows from {summary['tables']} tables",
        '',
        'This archive is a complete copy of what Neural Log stores about your account.',
        'Nothing in it is shared with anyone else, and nothing in it is sent anywhere',
        'when you open it: the report works offline.',
        '',
        'FILES',
        '-----',
    ]
    for name, what in FILE_GUIDE:
        lines.append(f'{name}')
        lines.append(f'    {what}')
    lines += [
        '',
        'WHAT IS LEFT OUT, AND WHY',
        '-------------------------',
        'Your password is stored only as a one-way hash, and that hash is not included.',
        'Neither are sign-in session counters, the tokens connected apps use, or the',
        'addresses and keys of devices that receive notifications: they are credentials,',
        'not content. The shared food and exercise libraries are not included either;',
        'your own custom foods and exercises are, and the report shows the names of',
        'library items you logged.',
        '',
        'TABLES',
        '------',
    ]
    for name, table in tables.items():
        label = TABLE_LABELS.get(name, name)
        lines.append(f"{name + '.csv':<28} {len(table['rows']):>7} rows   {label}")
    lines += ['', 'Dates are YYYY-MM-DD; timestamps are UTC unless a column says otherwise.', '']
    return '\n'.join(lines)


def build_archive(conn, user_id, streaks=None, now=None):
    """The export ZIP as a rewound file object, and its download name."""
    now = now or datetime.now(timezone.utc)
    generated_at = now.strftime(_STAMP)
    tables = account_data.collect_user_data(conn, user_id)
    summary = build_summary(conn, user_id, tables, streaks)
    sections = _sections(tables)
    charts = _charts(conn, user_id, tables)
    labels = _labels(conn, user_id)
    journal = _journal(tables)

    out = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('README.txt', render_readme(summary, tables, generated_at))
        zf.writestr('report.html', render_html(summary, tables, sections, charts, labels,
                                               journal, generated_at))
        zf.writestr('report.pdf', render_pdf(summary, tables, sections, generated_at))
        _write_json(zf, summary, tables, generated_at)
        for name, table in tables.items():
            _write_csv(zf, name, table)
    out.seek(0)
    safe = ''.join(c if c.isalnum() or c in '-_' else '_' for c in summary['username']) or 'account'
    return out, f"neural-log-{safe}-{now.strftime('%Y-%m-%d')}.zip"


# --- the PDF -------------------------------------------------------------------

_PUNCTUATION = str.maketrans({
    '\u2018': "'", '\u2019': "'", '\u201a': "'", '\u201c': '"', '\u201d': '"', '\u201e': '"',
    '\u2013': '-', '\u2014': '-', '\u2212': '-', '\u2026': '...', '\u2022': '*', '\u00a0': ' ',
    '\u2192': '->', '\u2190': '<-', '\u00d7': 'x',
})


def pdf_text(value):
    """Text the PDF's built-in fonts can draw, for any input.

    The core fonts cover Latin-1 only. Accents are kept where Latin-1 has the
    letter and folded to the base letter where it does not (NFKD); anything
    with no Latin form at all (CJK, emoji) becomes '?'. The full text is in
    report.html and data.json - the PDF is the summary.
    """
    text = '' if value is None else str(value)
    text = text.translate(_PUNCTUATION)
    out = []
    for ch in text:
        try:
            ch.encode('latin-1')
            out.append(ch)
            continue
        except UnicodeEncodeError:
            pass
        folded = ''.join(c for c in unicodedata.normalize('NFKD', ch)
                         if not unicodedata.combining(c))
        try:
            folded.encode('latin-1')
            out.append(folded or '?')
        except UnicodeEncodeError:
            out.append('?')
    return ''.join(out)


def _date_range(tables, names):
    dates = []
    for name in names:
        for col in ('date', 'created_at'):
            values = [str(v)[:10] for v in _column(tables, name, col) if v]
            if values:
                dates.extend(values)
                break
    return (min(dates), max(dates)) if dates else None


def render_pdf(summary, tables, sections, generated_at):
    from fpdf import FPDF

    ink, muted, brand = (17, 17, 19), (110, 110, 115), (229, 72, 77)

    class Report(FPDF):
        def header(self):
            self.set_fill_color(0, 0, 0)
            self.rect(0, 0, self.w, 16, 'F')
            self.set_fill_color(*brand)
            self.rect(0, 16, self.w, 0.8, 'F')
            self.set_xy(12, 5)
            self.set_text_color(245, 245, 247)
            self.set_font('helvetica', 'B', 11)
            self.cell(0, 6, 'Neural Log')
            self.set_xy(-90, 5)
            self.set_font('helvetica', '', 8)
            self.set_text_color(161, 161, 166)
            self.cell(78, 6, pdf_text(f"Data export - {summary['username']}"), align='R')
            self.set_y(24)

        def footer(self):
            self.set_y(-12)
            self.set_font('helvetica', '', 7)
            self.set_text_color(*muted)
            self.cell(0, 5, pdf_text(f'Generated {generated_at}. Page {self.page_no()}'), align='C')

    pdf = Report(format='A4')
    pdf.set_auto_page_break(True, margin=16)
    pdf.set_margins(14, 24, 14)
    pdf.add_page()

    logo = _logo_bytes()
    if logo:
        try:
            pdf.image(io.BytesIO(logo), x=14, y=28, w=18)
        except Exception:  # noqa: BLE001 - a logo must never fail an export
            pass
    pdf.set_xy(36, 29)
    pdf.set_text_color(*ink)
    pdf.set_font('helvetica', 'B', 22)
    pdf.cell(0, 9, 'Your data, in full')
    pdf.set_xy(36, 39)
    pdf.set_font('helvetica', '', 10)
    pdf.set_text_color(*muted)
    pdf.cell(0, 5, pdf_text(f"{summary['username']} - member since {summary['member_since'] or 'unknown'}"))
    pdf.set_y(54)

    def heading(text):
        pdf.ln(2)
        pdf.set_font('helvetica', 'B', 13)
        pdf.set_text_color(*ink)
        pdf.cell(0, 8, pdf_text(text), new_x='LMARGIN', new_y='NEXT')
        pdf.set_fill_color(*brand)
        pdf.rect(pdf.l_margin, pdf.get_y(), 12, 0.7, 'F')
        pdf.ln(3)

    def para(text, size=9.5):
        pdf.set_font('helvetica', '', size)
        pdf.set_text_color(*ink)
        pdf.multi_cell(0, 5, pdf_text(text), new_x='LMARGIN', new_y='NEXT')
        pdf.ln(1)

    if summary.get('purge_after'):
        pdf.set_fill_color(253, 236, 237)
        pdf.set_text_color(*brand)
        pdf.set_font('helvetica', 'B', 9.5)
        pdf.multi_cell(0, 6, pdf_text(
            f"This account is scheduled for deletion on {str(summary['purge_after'])[:10]}. "
            'Until then it can be restored by signing in.'), fill=True, new_x='LMARGIN', new_y='NEXT')
        pdf.ln(3)

    heading('Overview')
    stats = (
        ('Level', summary['level']), ('Total XP', f"{summary['total_xp']:,}"),
        ('Current streak', f"{summary['current_streak']} days"),
        ('Longest streak', f"{summary['longest_streak']} days"),
        ('Days logged', summary['logged_days']), ('Achievements', summary['achievements']),
    )
    col_w = (pdf.w - pdf.l_margin - pdf.r_margin) / 3
    row_y = pdf.get_y()
    for i, (label, value) in enumerate(stats):
        x = pdf.l_margin + (i % 3) * col_w
        y = row_y
        pdf.set_fill_color(245, 245, 247)
        pdf.rect(x + 1, y, col_w - 2, 16, 'F')
        pdf.set_xy(x + 4, y + 2)
        pdf.set_font('helvetica', '', 7.5)
        pdf.set_text_color(*muted)
        pdf.cell(col_w - 8, 4, label.upper())
        pdf.set_xy(x + 4, y + 7)
        pdf.set_font('helvetica', 'B', 13)
        pdf.set_text_color(*ink)
        pdf.cell(col_w - 8, 6, pdf_text(value))
        if i % 3 == 2:
            row_y = y + 19
            pdf.set_y(row_y)
    pdf.ln(1)
    para(f"In all, {summary['rows']:,} rows across {summary['tables']} tables.")

    heading('What is in this archive')
    for name, what in FILE_GUIDE:
        pdf.set_font('helvetica', 'B', 9.5)
        pdf.set_text_color(*ink)
        pdf.cell(34, 5, name)
        pdf.set_font('helvetica', '', 9.5)
        pdf.multi_cell(0, 5, pdf_text(what), new_x='LMARGIN', new_y='NEXT')
        pdf.ln(1)
    para('Left out on purpose: your password hash, session counters, the tokens connected apps use, '
         'and notification device keys. They are credentials, not content.', size=8.5)

    heading('By area')
    for section in sections:
        if not section['tables']:
            continue
        if pdf.get_y() > pdf.h - 50:
            pdf.add_page()
        r, g, b = (int(section['accent'][i:i + 2], 16) for i in (1, 3, 5))
        pdf.set_fill_color(r, g, b)
        pdf.rect(pdf.l_margin, pdf.get_y() + 1.2, 2.2, 4.2, 'F')
        pdf.set_x(pdf.l_margin + 4)
        pdf.set_font('helvetica', 'B', 10.5)
        pdf.set_text_color(*ink)
        span = _date_range(tables, section['tables'])
        pdf.cell(0, 7, pdf_text(section['title'] + (f'   {span[0]} to {span[1]}' if span else '')),
                 new_x='LMARGIN', new_y='NEXT')
        for name in section['tables']:
            pdf.set_x(pdf.l_margin + 4)
            pdf.set_font('helvetica', '', 9)
            pdf.set_text_color(*ink)
            pdf.cell(100, 5, pdf_text(TABLE_LABELS.get(name, name)))
            pdf.set_text_color(*muted)
            n = len(tables[name]['rows'])
            pdf.cell(30, 5, f"{n:,} row{'' if n == 1 else 's'}", align='R')
            pdf.cell(0, 5, f'  csv/{name}.csv', new_x='LMARGIN', new_y='NEXT')
        pdf.ln(2)

    heading('Your data stays yours')
    para('Neural Log does not sell or share your data with outside parties. Connected apps such as '
         'Claude or ChatGPT see your log only after you sign in and approve them, and you can '
         'disconnect them in Settings at any time. Deleting your account keeps everything for 30 '
         'days so you can change your mind, then removes it for good.')

    return bytes(pdf.output())


# --- the report page -------------------------------------------------------------
# One template, filled with two values: the logo and the data. The data sits in
# a <script type="application/json"> and is escaped so no text in it can end
# that element. Everything is drawn by the script below - no libraries.

_HTML_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Neural Log - your data</title>
<style>
:root{--base:#000;--card:#1d1d1f;--raised:#2c2c2e;--overlay:#3a3a3c;--line:#2a2a2c;--line-strong:#48484a;
--ink:#f5f5f7;--muted:#a1a1a6;--subtle:#6e6e73;--brand:#e5484d;--brand-hover:#f0595e;
--ease:cubic-bezier(0.28,0.11,0.32,1);color-scheme:dark;
--font:-apple-system,BlinkMacSystemFont,'SF Pro Display','SF Pro Text','Inter Variable','Segoe UI Variable Display','Segoe UI',system-ui,sans-serif}
*,*::before,*::after{box-sizing:border-box}
body{margin:0;background:var(--base);color:var(--ink);font-family:var(--font);-webkit-font-smoothing:antialiased;line-height:1.45}
body::before{content:'';position:fixed;inset:0;pointer-events:none;background:radial-gradient(60rem 40rem at 50% -10%,rgb(229 72 77/.14),transparent 70%)}
.wrap{position:relative;max-width:72rem;margin:0 auto;padding:2rem 1.25rem 4rem}
header.top{display:flex;align-items:center;gap:1rem;margin-bottom:1.5rem}
header.top img{width:3.25rem;height:3.25rem;object-fit:contain}
h1{margin:0;font-size:2.25rem;line-height:1.1;font-weight:700;letter-spacing:-.028em}
.sub{margin:.25rem 0 0;color:var(--muted);font-size:.95rem}
.banner{margin:0 0 1.25rem;padding:.8rem 1rem;border-radius:14px;background:rgb(229 72 77/.14);border:1px solid rgb(229 72 77/.3);color:#ff8a8e;font-size:.9rem}
.toolbar{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;padding:.75rem 0;margin-bottom:1rem;background:rgb(0 0 0/.82);backdrop-filter:saturate(180%) blur(20px);-webkit-backdrop-filter:saturate(180%) blur(20px)}
input[type=search]{flex:1 1 18rem;height:2.6rem;padding:0 1rem;border-radius:980px;border:1px solid var(--line);background:var(--card);color:var(--ink);font:inherit;font-size:.9rem}
input[type=search]:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 4px rgb(229 72 77/.18)}
button{appearance:none;border:1px solid var(--line);background:var(--card);color:var(--ink);font:inherit;font-size:.8rem;font-weight:550;height:2.2rem;padding:0 .95rem;border-radius:980px;cursor:pointer;transition:background .2s var(--ease)}
button:hover{background:var(--raised)}
.nav{display:flex;flex-wrap:wrap;gap:.4rem;margin-bottom:1.25rem}
.nav a{font-size:.78rem;color:var(--muted);text-decoration:none;padding:.3rem .7rem;border-radius:980px;border:1px solid var(--line)}
.nav a:hover{color:var(--ink);border-color:var(--line-strong)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(10.5rem,1fr));gap:.75rem;margin-bottom:1.75rem}
.stat{background:var(--card);border-radius:18px;padding:1rem 1.1rem}
.stat .k{font-size:.7rem;letter-spacing:.06em;text-transform:uppercase;color:var(--subtle)}
.stat .v{margin-top:.3rem;font-size:1.9rem;font-weight:700;letter-spacing:-.025em;line-height:1.05}
.stat .n{margin-top:.2rem;font-size:.75rem;color:var(--muted)}
.bar{height:6px;border-radius:6px;background:var(--raised);margin-top:.6rem;overflow:hidden}
.bar span{display:block;height:100%;background:var(--brand)}
details.area{background:var(--card);border-radius:20px;margin-bottom:.9rem;overflow:hidden}
details.area>summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:.75rem;padding:1.05rem 1.25rem;font-size:1.15rem;font-weight:650;letter-spacing:-.015em}
details.area>summary::-webkit-details-marker{display:none}
details.area>summary .dot{width:.65rem;height:.65rem;border-radius:50%}
details.area>summary .count{margin-left:auto;font-size:.8rem;font-weight:500;color:var(--muted)}
details.area>summary .chev{transition:transform .25s var(--ease);color:var(--subtle)}
details.area[open]>summary .chev{transform:rotate(90deg)}
.area-body{padding:0 1.25rem 1.25rem}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(19rem,1fr));gap:.75rem;margin-bottom:1rem}
.chart{background:var(--raised);border-radius:14px;padding:.85rem .9rem .5rem}
.chart h4{margin:0 0 .4rem;font-size:.8rem;font-weight:600;color:var(--muted)}
.chart svg{display:block;width:100%;height:auto}
.chart svg line{stroke:var(--line)}
.chart svg text{fill:var(--subtle)}
.chart .tip{font-size:.72rem;color:var(--muted);min-height:1.1em}
details.tbl{border-top:1px solid var(--line)}
details.tbl>summary{cursor:pointer;padding:.7rem 0;font-size:.9rem;font-weight:600;display:flex;gap:.5rem;align-items:baseline}
details.tbl>summary span{font-weight:400;color:var(--muted);font-size:.78rem}
.tbl-tools{display:flex;gap:.5rem;align-items:center;margin-bottom:.5rem}
.tbl-tools input{flex:1;height:2.1rem;font-size:.8rem}
.tbl-tools .shown{font-size:.75rem;color:var(--subtle);white-space:nowrap}
.scroll{overflow:auto;max-height:28rem;border:1px solid var(--line);border-radius:12px}
table{border-collapse:collapse;width:100%;font-size:.78rem}
th,td{text-align:left;padding:.45rem .6rem;border-bottom:1px solid var(--line);vertical-align:top}
th{position:sticky;top:0;background:var(--raised);color:var(--muted);font-weight:600;white-space:nowrap;cursor:pointer;user-select:none}
th:hover{color:var(--ink)}
td{max-width:26rem}
td .clip{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;white-space:pre-wrap;word-break:break-word;cursor:pointer}
td .clip.open{display:block;-webkit-line-clamp:unset}
td.null{color:var(--subtle)}
td .short{white-space:nowrap}
td .lbl{display:block;color:var(--muted);font-size:.7rem}
mark{background:rgb(229 72 77/.35);color:inherit;border-radius:3px}
.more{margin:.6rem 0 0}
.journal{display:grid;gap:.6rem;margin-bottom:1rem}
.entry{background:var(--raised);border-radius:14px;padding:.8rem 1rem}
.entry .d{font-size:.72rem;color:var(--subtle);text-transform:uppercase;letter-spacing:.06em}
.entry p{margin:.3rem 0 0;white-space:pre-wrap;word-break:break-word;font-size:.88rem}
.empty{color:var(--subtle);font-size:.85rem;padding:.25rem 0 .5rem}
.hidden{display:none!important}
footer{margin-top:2rem;color:var(--subtle);font-size:.75rem;text-align:center}
@media print{
:root{--base:#fff;--card:#fff;--raised:#f5f5f7;--line:#d2d2d7;--line-strong:#a1a1a6;--ink:#111;--muted:#555;--subtle:#777}
body::before,.toolbar,.nav,.tbl-tools,.more,button{display:none!important}
body{background:#fff;color:#111}
.wrap{max-width:none;padding:0}
details.area{border:1px solid var(--line);break-inside:avoid-page}
.scroll{max-height:none;overflow:visible;border:0}
th{position:static}
td .clip{display:block;-webkit-line-clamp:unset}
.stat{border:1px solid var(--line)}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
</head>
<body>
<div class="wrap">
<header class="top"><img id="logo" alt="" src="__LOGO__"><div><h1>Your data</h1><p class="sub" id="sub"></p></div></header>
<div id="banner" class="banner hidden" role="status"></div>
<div class="toolbar"><input type="search" id="q" placeholder="Search everything you have logged" aria-label="Search everything"><button type="button" id="expand">Expand all</button><button type="button" id="collapse">Collapse all</button><button type="button" id="print">Print</button></div>
<nav class="nav" id="nav" aria-label="Sections"></nav>
<section class="grid" id="overview" aria-label="Overview"></section>
<main id="areas"></main>
<footer id="foot"></footer>
</div>
<script type="application/json" id="data">__DATA__</script>
<script>
(function(){
'use strict';
var D=JSON.parse(document.getElementById('data').textContent);
var S=D.summary,PAGE=100;
var logo=document.getElementById('logo');if(!logo.getAttribute('src'))logo.remove();
function el(tag,attrs,kids){var n=document.createElement(tag);if(attrs)for(var k in attrs){if(k==='text')n.textContent=attrs[k];else if(k==='cls')n.className=attrs[k];else n.setAttribute(k,attrs[k]);}(kids||[]).forEach(function(c){if(c)n.appendChild(typeof c==='string'?document.createTextNode(c):c);});return n;}
function fmt(n){return typeof n==='number'?n.toLocaleString():String(n);}
function rowsLabel(n){return fmt(n)+(n===1?' row':' rows');}
document.getElementById('sub').textContent=S.username+(S.member_since?' \u00b7 member since '+S.member_since:'')+' \u00b7 generated '+D.generated_at;
if(S.purge_after){var b=document.getElementById('banner');b.textContent='This account is scheduled for deletion on '+String(S.purge_after).slice(0,10)+'. Sign in before then to restore it.';b.classList.remove('hidden');}
document.getElementById('foot').textContent='Neural Log \u00b7 '+fmt(S.rows)+' rows from '+S.tables+' tables \u00b7 This file works offline and sends nothing anywhere.';
var ov=document.getElementById('overview');
function stat(k,v,n,pct){var s=el('div',{cls:'stat'},[el('div',{cls:'k',text:k}),el('div',{cls:'v',text:v}),n?el('div',{cls:'n',text:n}):null]);if(pct!=null){var bar=el('div',{cls:'bar'},[el('span')]);bar.firstChild.style.width=Math.max(0,Math.min(100,pct))+'%';s.appendChild(bar);}ov.appendChild(s);}
stat('Level',String(S.level),fmt(S.level_progress)+' / '+fmt(S.level_span)+' XP to next',S.level_span?100*S.level_progress/S.level_span:0);
stat('Total XP',fmt(S.total_xp));
stat('Current streak',String(S.current_streak),'days');
stat('Longest streak',String(S.longest_streak),'days');
stat('Days logged',fmt(S.logged_days));
stat('Achievements',fmt(S.achievements));
var NS='http://www.w3.org/2000/svg';
function svg(tag,a){var n=document.createElementNS(NS,tag);for(var k in a)n.setAttribute(k,a[k]);return n;}
function chart(spec){
 var box=el('div',{cls:'chart'},[el('h4',{text:spec.title})]);var tip=el('div',{cls:'tip'});
 var pts=spec.points;if(pts.length>180){var step=Math.ceil(pts.length/180),agg=[];for(var i=0;i<pts.length;i+=step){var sl=pts.slice(i,i+step),sum=0;sl.forEach(function(p){sum+=p[1];});agg.push([sl[0][0],spec.kind==='bar'?sum/sl.length:sl[sl.length-1][1]]);}pts=agg;}
 var W=320,H=120,L=34,R=6,T=6,B=18,vals=pts.map(function(p){return p[1];});
 var lo=spec.kind==='bar'?0:Math.min.apply(null,vals),hi=Math.max.apply(null,vals);if(hi===lo){hi=lo+1;}
 if(spec.kind!=='bar'){var pad=(hi-lo)*.1;lo-=pad;hi+=pad;}
 var s=svg('svg',{viewBox:'0 0 '+W+' '+H,role:'img','aria-label':spec.title});
 function y(v){return T+(H-T-B)*(1-(v-lo)/(hi-lo));}
 function x(i){return L+(W-L-R)*(pts.length===1?.5:i/(pts.length-1));}
 [lo,(lo+hi)/2,hi].forEach(function(v){s.appendChild(svg('line',{x1:L,x2:W-R,y1:y(v),y2:y(v),stroke:'#2a2a2c','stroke-width':1}));var t=svg('text',{x:L-4,y:y(v)+3,'text-anchor':'end','font-size':8,fill:'#6e6e73'});t.textContent=Math.abs(hi)>=100?Math.round(v).toLocaleString():Math.round(v*10)/10;s.appendChild(t);});
 [[0,'start'],[pts.length-1,'end']].forEach(function(p){var t=svg('text',{x:x(p[0]),y:H-4,'text-anchor':p[1],'font-size':8,fill:'#6e6e73'});t.textContent=pts[p[0]][0];s.appendChild(t);});
 function show(p){tip.textContent=p[0]+': '+(Math.round(p[1]*10)/10).toLocaleString()+(spec.unit?' '+spec.unit:'');}
 if(spec.kind==='bar'){var bw=Math.max(1,(W-L-R)/pts.length-1);pts.forEach(function(p,i){var bx=L+(W-L-R)*i/pts.length;var r=svg('rect',{x:bx,y:y(p[1]),width:bw,height:Math.max(0,y(lo)-y(p[1])),fill:spec.color,rx:Math.min(2,bw/2)});var ti=svg('title',{});ti.textContent=p[0]+': '+p[1];r.appendChild(ti);r.addEventListener('mouseenter',function(){show(p);});s.appendChild(r);});}
 else{var d=pts.map(function(p,i){return(i?'L':'M')+x(i).toFixed(1)+' '+y(p[1]).toFixed(1);}).join(' ');s.appendChild(svg('path',{d:d,fill:'none',stroke:spec.color,'stroke-width':1.8,'stroke-linejoin':'round','stroke-linecap':'round'}));pts.forEach(function(p,i){var c=svg('circle',{cx:x(i),cy:y(p[1]),r:pts.length>60?1.2:2.4,fill:spec.color});var ti=svg('title',{});ti.textContent=p[0]+': '+p[1];c.appendChild(ti);c.addEventListener('mouseenter',function(){show(p);});s.appendChild(c);});}
 show(spec.points[spec.points.length-1]);box.appendChild(s);box.appendChild(tip);return box;}
var tables=[],areas=document.getElementById('areas'),nav=document.getElementById('nav');
function label(col,v){var m=D.labels[col];return m&&v!=null&&m[String(v)]?m[String(v)]:null;}
function cellText(v){return v==null?'':String(v);}
function highlight(node,text,q){node.textContent='';if(!q){node.textContent=text;return;}var lo=text.toLowerCase(),i=0,j;while((j=lo.indexOf(q,i))!==-1){node.appendChild(document.createTextNode(text.slice(i,j)));node.appendChild(el('mark',{text:text.slice(j,j+q.length)}));i=j+q.length;}node.appendChild(document.createTextNode(text.slice(i)));}
function makeTable(name,parentArea){
 var t=D.tables[name],cols=t.columns,rows=t.rows;
 var hay=rows.map(function(r){return r.map(cellText).join('\u0001').toLowerCase()+'\u0001'+cols.map(function(c,i){return label(c,r[i])||'';}).join(' ').toLowerCase();});
 var st={q:'',g:'',sort:-1,dir:1,limit:PAGE,match:rows.map(function(_,i){return i;})};
 var det=el('details',{cls:'tbl','data-table':name}),sum=el('summary',{},[D.table_labels[name]||name,el('span',{text:name+' \u00b7 '+rowsLabel(rows.length)})]);det.appendChild(sum);
 var filt=el('input',{type:'search',placeholder:'Filter this table','aria-label':'Filter '+(D.table_labels[name]||name)}),shown=el('span',{cls:'shown'});
 det.appendChild(el('div',{cls:'tbl-tools'},[filt,shown]));
 var table=el('table'),thead=el('thead'),tr=el('tr'),tbody=el('tbody');
 cols.forEach(function(c,ci){var th=el('th',{text:c,scope:'col',title:'Sort by '+c});th.addEventListener('click',function(){st.dir=st.sort===ci?-st.dir:1;st.sort=ci;apply();});tr.appendChild(th);});
 thead.appendChild(tr);table.appendChild(thead);table.appendChild(tbody);det.appendChild(el('div',{cls:'scroll'},[table]));
 var more=el('button',{type:'button',cls:'more',text:'Show more'});more.addEventListener('click',function(){st.limit+=PAGE*5;render();});det.appendChild(more);
 function apply(){var qs=[st.g,st.q].filter(Boolean);st.match=[];for(var i=0;i<rows.length;i++){var ok=true;for(var k=0;k<qs.length;k++)if(hay[i].indexOf(qs[k])===-1){ok=false;break;}if(ok)st.match.push(i);}
  if(st.sort>=0){var c=st.sort;st.match.sort(function(a,b){var x=rows[a][c],y=rows[b][c];if(x==null)return 1;if(y==null)return -1;if(typeof x==='number'&&typeof y==='number')return(x-y)*st.dir;return String(x).localeCompare(String(y))*st.dir;});}
  st.limit=PAGE;render();}
 function render(){tbody.textContent='';var q=st.q||st.g,n=Math.min(st.limit,st.match.length);
  for(var i=0;i<n;i++){var r=rows[st.match[i]],row=el('tr');r.forEach(function(v,ci){var td=el('td');if(v==null){td.className='null';td.textContent='\u2014';}else{var s=cellText(v),span=el('span',{cls:s.length>140?'clip':(s.length<=32?'short':'')});highlight(span,s,q);if(s.length>140)span.addEventListener('click',function(){span.classList.toggle('open');});td.appendChild(span);var lb=label(cols[ci],v);if(lb)td.appendChild(el('span',{cls:'lbl',text:lb}));}row.appendChild(td);});tbody.appendChild(row);}
  shown.textContent=fmt(n)+' of '+fmt(st.match.length)+(st.match.length!==rows.length?' matching':'')+' rows';more.classList.toggle('hidden',n>=st.match.length);}
 filt.addEventListener('input',function(){st.q=filt.value.trim().toLowerCase();apply();});
 var api={name:name,det:det,area:parentArea,setGlobal:function(g){st.g=g;apply();return st.match.length;},all:function(){st.limit=rows.length;render();}};
 tables.push(api);render();return det;}
D.sections.forEach(function(sec){
 var total=0;sec.tables.forEach(function(n){total+=D.tables[n].rows.length;});
 if(sec.id==='other'&&!sec.tables.length)return;
 var det=el('details',{cls:'area',id:'area-'+sec.id});var dot=el('span',{cls:'dot'});dot.style.background=sec.accent;
 det.appendChild(el('summary',{},[el('span',{cls:'chev',text:'\u203a'}),dot,sec.title,el('span',{cls:'count',text:sec.id==='journal'&&D.journal.length?fmt(D.journal.length)+(D.journal.length===1?' entry':' entries')+(total?' \u00b7 '+rowsLabel(total):''):(sec.tables.length?rowsLabel(total):'nothing logged')})]));
 var body=el('div',{cls:'area-body'});det.appendChild(body);
 var cs=D.charts[sec.id]||[];if(cs.length){var g=el('div',{cls:'charts'});cs.forEach(function(c){g.appendChild(chart(c));});body.appendChild(g);}
 if(sec.id==='journal'){var j=el('div',{cls:'journal'});if(D.journal.length){D.journal.forEach(function(e){j.appendChild(el('div',{cls:'entry','data-text':(e[0]+' '+e[1]).toLowerCase()},[el('div',{cls:'d',text:e[0]}),el('p',{text:e[1]})]));});}else{j.appendChild(el('p',{cls:'empty',text:'No journal entries.'}));}body.appendChild(j);}
 if(!sec.tables.length&&sec.id!=='journal')body.appendChild(el('p',{cls:'empty',text:'Nothing logged in this area.'}));
 sec.tables.forEach(function(n){body.appendChild(makeTable(n,det));});
 areas.appendChild(det);nav.appendChild(el('a',{href:'#area-'+sec.id,text:sec.title}));});
var first=areas.querySelector('details.area');if(first)first.open=true;
var q=document.getElementById('q'),timer=null;
q.addEventListener('input',function(){clearTimeout(timer);timer=setTimeout(function(){var g=q.value.trim().toLowerCase();var hits={};
 tables.forEach(function(t){var n=t.setGlobal(g);t.det.classList.toggle('hidden',!!g&&n===0);if(g&&n){t.det.open=true;hits[t.area.id]=true;}});
 document.querySelectorAll('.entry').forEach(function(e){var ok=!g||e.getAttribute('data-text').indexOf(g)!==-1;e.classList.toggle('hidden',!ok);if(g&&ok)hits['area-journal']=true;});
 document.querySelectorAll('details.area').forEach(function(a){if(g){a.open=!!hits[a.id];a.classList.toggle('hidden',!hits[a.id]);}else{a.classList.remove('hidden');}});},120);});
document.getElementById('expand').addEventListener('click',function(){document.querySelectorAll('details').forEach(function(d){d.open=true;});});
document.getElementById('collapse').addEventListener('click',function(){document.querySelectorAll('details').forEach(function(d){d.open=false;});});
document.getElementById('print').addEventListener('click',function(){window.print();});
window.addEventListener('beforeprint',function(){document.querySelectorAll('details').forEach(function(d){d.open=true;});tables.forEach(function(t){t.all();});});
})();
</script>
</body>
</html>
'''
