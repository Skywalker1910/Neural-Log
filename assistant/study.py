"""Study plans, study logging and quizzes, in taps.

## Making a plan

"Make me a study plan for DSA" goes to the model, which calls
`start_study_plan` with whatever it heard. Anything missing is asked with a
card, one at a time - subject, level, what it is for, then a form for the
goal, hours a week and dates - and those taps are answered here without a
model turn, each carrying the choices so far in a `[[plan ...]]` tag.

When the form comes back, the model calls `get_plan_frame`, which fixes the
shape of the plan from the numbers alone: how many weeks, how many minutes
each week, the pace, and what each week is for. The model only fills in the
topics. A plan that asks for twelve hours in a six-hour week is refused by
`present_study_plan` rather than saved.

## Why the server chooses the pace

"Thorough or crash course?" is not a preference, it is arithmetic: forty
hours is not enough to learn algorithms properly from scratch, and pretending
otherwise produces a plan that is behind by week two. An exam is different
again - the date is fixed, so the back of the plan is revision that ramps up
into mock tests. Deciding this in code means the same inputs always get the
same kind of plan.

## Logging against a plan

"Log a study session" offers this week's unfinished plan items and recent
topics. A tap asks only for the minutes and focus, and the session is logged
against the topic - ticking the plan item off - without the model.
"""
import json
import math
import re
from datetime import date as _date, timedelta

LEVELS = (
    ('Beginner', 'beginner', 'Starting from scratch'),
    ('Know the basics', 'basics', 'Seen it, not confident'),
    ('Intermediate', 'intermediate', 'Comfortable, filling gaps'),
    ('Advanced', 'advanced', 'Polishing and depth'),
)
PURPOSES = (
    ('Learn it properly', 'learn', 'A plan that fits my timeline'),
    ('Prepare for an exam', 'exam', 'Cover it, then revise for a date'),
)
KINDS = ('learn', 'practice', 'revise', 'mock')

#: Total hours below which a subject cannot be covered properly at this level,
#: so the plan becomes a crash course of the highest-yield topics.
CRASH_BELOW_HOURS = {'beginner': 40, 'basics': 30, 'intermediate': 24, 'advanced': 15}

_PLAN_TAG = re.compile(r'\[\[plan((?:\s+\w+=[\w-]*)*)\s*\]\]')


def _slug(value):
    return re.sub(r'[^a-z0-9]+', '-', (value or '').lower()).strip('-')[:60]


def _unslug(value):
    return (value or '').replace('-', ' ')


def parse(message):
    match = _PLAN_TAG.search(message or '')
    if not match:
        return None
    return dict(re.findall(r'(\w+)=([\w-]*)', match.group(1)))


def tag(choices):
    return '[[plan ' + ' '.join(f'{k}={v}' for k, v in choices.items() if v) + ']]'


def _card(card_id, title, prompt, **extra):
    return {
        'id': card_id, 'source': 'server', 'mode': 'choice', 'topic': 'learning',
        'eyebrow': 'Study plan', 'title': title, 'prompt': prompt,
        'allow_other': False, 'submit_label': 'Continue', **extra,
    }


# --- the setup questions ---------------------------------------------------------

def _subjects(conn, user_id):
    """Areas and topics they already study, most recent first."""
    rows = conn.execute(
        'SELECT name, MAX(last) AS last FROM ('
        '  SELECT a.name, MAX(s.date) AS last FROM learning_areas a '
        '  LEFT JOIN learning_topics t ON t.area_id = a.id '
        '  LEFT JOIN learning_sessions s ON s.topic_id = t.id '
        '  WHERE a.user_id = ? AND a.archived = 0 GROUP BY a.id '
        '  UNION ALL '
        '  SELECT t.name, MAX(s.date) FROM learning_topics t '
        '  LEFT JOIN learning_sessions s ON s.topic_id = t.id '
        "  WHERE t.user_id = ? AND t.archived = 0 AND t.status = 'active' GROUP BY t.id"
        ') GROUP BY LOWER(name) ORDER BY last IS NULL, last DESC LIMIT 6',
        (user_id, user_id),
    ).fetchall()
    return [row['name'] for row in rows]


def next_question(conn, user_id, choices, today):
    """The card for the first thing not chosen yet, or None when the form is due."""
    if not choices.get('subject'):
        names = _subjects(conn, user_id)
        return _card('plan-subject', 'What do you want to study?',
                     'Pick one you already study, or type a new subject.',
                     options=[{'label': name, 'detail': None, 'group': 'You study',
                               'value': f'{name} {tag({**choices, "subject": _slug(name)})}'}
                              for name in names],
                     allow_other=True)
    if not choices.get('level'):
        return _card('plan-level', f'How well do you know {_unslug(choices["subject"])}?', '', options=[
            {'label': label, 'detail': detail, 'value': f'{label} {tag({**choices, "level": value})}'}
            for label, value, detail in LEVELS
        ])
    if not choices.get('purpose'):
        return _card('plan-purpose', 'What is the plan for?', '', options=[
            {'label': label, 'detail': detail, 'value': f'{label} {tag({**choices, "purpose": value})}'}
            for label, value, detail in PURPOSES
        ])
    if not choices.get('details'):
        exam = choices['purpose'] == 'exam'
        start = _date.fromisoformat(today)
        return {
            **_card('plan-details', 'Shape the plan', (
                'When is the exam, and how much time can you give it each week?' if exam
                else 'How much time can you give it, and over what dates?')),
            'mode': 'form', 'submit_label': 'Build my plan',
            'fields': [
                {'id': 'goal', 'label': 'Goal', 'type': 'text', 'required': True,
                 'placeholder': 'e.g. pass the final' if exam else 'e.g. solve medium interview problems',
                 'value': None, 'min': None, 'max': None, 'step': None, 'unit': None},
                {'id': 'hours', 'label': 'Hours a week', 'type': 'slider', 'required': True,
                 'value': '6', 'min': 1, 'max': 30, 'step': 1, 'unit': 'h', 'placeholder': None},
                {'id': 'start', 'label': 'Start date', 'type': 'date', 'required': True,
                 'value': today, 'placeholder': None, 'min': None, 'max': None, 'step': None, 'unit': None},
                {'id': 'end', 'label': 'Exam date' if exam else 'End date', 'type': 'date', 'required': True,
                 'value': (start + timedelta(weeks=6 if exam else 8)).isoformat(),
                 'placeholder': None, 'min': None, 'max': None, 'step': None, 'unit': None},
            ],
            'message_suffix': tag({**choices, 'details': '1'}),
        }
    return None


# --- the frame: the plan's shape, from the numbers alone ---------------------------

def frame(start, end, hours_per_week, purpose='learn', level='basics'):
    """Weeks, minutes, pace and what each week is for. Raises ValueError."""
    try:
        first, last = _date.fromisoformat(start), _date.fromisoformat(end)
    except (TypeError, ValueError) as error:
        raise ValueError('Dates must be YYYY-MM-DD.') from error
    if last < first:
        raise ValueError('The end date is before the start date.')
    hours = float(hours_per_week or 0)
    if not 0.5 <= hours <= 60:
        raise ValueError('Hours a week must be between 0.5 and 60.')
    weeks = min(52, max(1, math.ceil(((last - first).days + 1) / 7)))
    total = round(weeks * hours, 1)

    if purpose == 'exam':
        pace = 'exam'
    elif weeks <= 2 or total < CRASH_BELOW_HOURS.get(level, 30):
        pace = 'crash'
    else:
        pace = 'thorough'

    plan_weeks = []
    learn_weeks = max(1, round(weeks * 0.55)) if pace == 'exam' and weeks > 1 else weeks
    for number in range(1, weeks + 1):
        week_start = first + timedelta(weeks=number - 1)
        week_end = min(last, week_start + timedelta(days=6))
        if pace == 'exam':
            if number <= learn_weeks and number < weeks:
                purpose_text = 'Cover new material, weakest topics first, with practice questions.'
            elif number < weeks:
                round_number = number - learn_weeks
                purpose_text = (f'Revision round {round_number}: revisit every topic, harder questions, '
                                'and one timed mock section.')
            else:
                purpose_text = 'Exam week: full mock tests under exam conditions, then light review of mistakes.'
        elif pace == 'crash':
            purpose_text = ('Highest-yield topics only, learn then practise straight away.'
                            if number < weeks or weeks == 1 else
                            'Finish the essentials, then review everything once.')
        else:
            if number == weeks and weeks > 1:
                purpose_text = 'Consolidate: review the whole subject and do a capstone exercise.'
            elif number % 4 == 0:
                purpose_text = 'Review week: revisit the last three weeks and practise mixed problems.'
            else:
                purpose_text = 'New material in order, each topic followed by practice.'
        plan_weeks.append({
            'week': number, 'starts': week_start.isoformat(), 'ends': week_end.isoformat(),
            'minutes': round(hours * 60 * (((week_end - week_start).days + 1) / 7)),
            'purpose': purpose_text,
        })

    return {
        'weeks': weeks, 'hours_per_week': hours, 'total_hours': total, 'pace': pace,
        'start': start, 'end': end, 'week_plan': plan_weeks,
        'guidance': {
            'thorough': 'Cover the full syllabus in a sensible order. Every learn item is followed by practice.',
            'crash': ('Too few hours to cover everything: choose the 30% of topics that matter most and '
                      'say in the title that it is a crash course.'),
            'exam': ('Learn the material in the first weeks, then revision rounds that get harder, '
                     'ending in full mock tests.'),
        }[pace],
    }


# --- the plan as proposed, then saved ----------------------------------------------

def check_plan(plan_frame, weeks):
    """Match the model's weeks to the frame. Returns cleaned weeks or raises ValueError."""
    if len(weeks) != plan_frame['weeks']:
        raise ValueError(f'The plan needs exactly {plan_frame["weeks"]} weeks; {len(weeks)} were given.')
    clean = []
    for expected, week in zip(plan_frame['week_plan'], weeks):
        items = []
        for item in (week.get('items') or [])[:8]:
            title = (item.get('title') or '').strip()[:100]
            if not title:
                continue
            kind = item.get('kind') if item.get('kind') in KINDS else 'learn'
            minutes = int(item.get('minutes') or 0)
            if not 10 <= minutes <= 600:
                raise ValueError(f'"{title}": {minutes} minutes is not a plausible item.')
            items.append({'title': title, 'topic': (item.get('topic') or title).strip()[:80],
                          'detail': (item.get('detail') or '').strip()[:240] or None,
                          'kind': kind, 'minutes': minutes})
        if not items:
            raise ValueError(f'Week {expected["week"]} has no items.')
        planned = sum(item['minutes'] for item in items)
        if not 0.7 * expected['minutes'] <= planned <= 1.3 * expected['minutes']:
            raise ValueError(
                f'Week {expected["week"]} plans {planned} minutes; it should be close to '
                f'{expected["minutes"]}. Adjust the minutes.')
        clean.append({'week': expected['week'], 'starts': expected['starts'], 'ends': expected['ends'],
                      'focus': (week.get('focus') or '').strip()[:80] or f'Week {expected["week"]}',
                      'items': items})
    return clean


KIND_LABELS = {'learn': 'Learn', 'practice': 'Practise', 'revise': 'Revise', 'mock': 'Mock test'}
PACE_LABELS = {'thorough': 'Thorough', 'crash': 'Crash course', 'exam': 'Exam revision'}


def _short(day):
    parsed = _date.fromisoformat(day)
    return f'{parsed.strftime("%b")} {parsed.day}'


def plan_card(suggestion_id, plan, saved=False):
    hours = plan['hours_per_week']
    sections = [{
        'heading': f'Week {week["week"]} · {_short(week["starts"])} – {_short(week["ends"])} · {week["focus"]}',
        'items': [f'{KIND_LABELS[item["kind"]]} · {item["title"]} · {item["minutes"]} min'
                  + (f' — {item["detail"]}' if item['detail'] else '') for item in week['items']],
        'ordered': False,
    } for week in plan['weeks']]
    options = [] if saved else [
        {'label': 'Save this plan', 'detail': 'Adds it to Learning, with its topics',
         'value': f'Save the {plan["title"]} plan [[save_plan={suggestion_id}]]'},
    ]
    return {
        **_card(f'plan-{suggestion_id}', plan['title'], ' · '.join(part for part in (
            f'{len(plan["weeks"])} week' + ('s' if len(plan['weeks']) != 1 else ''),
            f'{hours:g} h a week', PACE_LABELS[plan['pace']], plan.get('goal'),
        ) if part)),
        'options': options, 'sections': sections, 'layout': 'list',
        'allow_other': not saved, 'other_placeholder': 'Change something, e.g. "more practice"',
    }


def save_suggestion(conn, user_id, kind, payload):
    cursor = conn.execute('INSERT INTO ai_suggestions (user_id, kind, payload) VALUES (?, ?, ?)',
                          (user_id, kind, json.dumps(payload)))
    conn.commit()
    return cursor.lastrowid


def load(conn, user_id, suggestion_id, kind):
    row = conn.execute('SELECT * FROM ai_suggestions WHERE id = ? AND user_id = ? AND kind = ?',
                       (suggestion_id, user_id, kind)).fetchone()
    return (row, json.loads(row['payload'])) if row else (None, None)


def write_plan(conn, user_id, plan):
    """Create the area, topics, plan and items. Returns the effect for undo."""
    created = {'learning_areas': [], 'learning_topics': [], 'study_plans': [], 'study_plan_items': []}
    area = conn.execute('SELECT id FROM learning_areas WHERE user_id = ? AND archived = 0 '
                        'AND LOWER(name) = LOWER(?)', (user_id, plan['subject'])).fetchone()
    if area:
        area_id = area['id']
    else:
        area_id = conn.execute('INSERT INTO learning_areas (user_id, name) VALUES (?, ?)',
                               (user_id, plan['subject'][:80])).lastrowid
        created['learning_areas'].append(area_id)

    topics = {}

    def topic_id(name):
        key = name.lower()
        if key in topics:
            return topics[key]
        row = conn.execute('SELECT id FROM learning_topics WHERE user_id = ? AND archived = 0 '
                           'AND area_id = ? AND LOWER(name) = ?', (user_id, area_id, key)).fetchone()
        if row:
            topics[key] = row['id']
        else:
            topics[key] = conn.execute('INSERT INTO learning_topics (user_id, area_id, name) VALUES (?, ?, ?)',
                                       (user_id, area_id, name)).lastrowid
            created['learning_topics'].append(topics[key])
        return topics[key]

    plan_id = conn.execute(
        'INSERT INTO study_plans (user_id, area_id, title, subject, goal, level, pace, start_date, '
        'end_date, hours_per_week) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (user_id, area_id, plan['title'], plan['subject'], plan.get('goal'), plan.get('level'),
         plan['pace'], plan['start'], plan['end'], plan['hours_per_week']),
    ).lastrowid
    created['study_plans'].append(plan_id)
    for week in plan['weeks']:
        for position, item in enumerate(week['items']):
            created['study_plan_items'].append(conn.execute(
                'INSERT INTO study_plan_items (plan_id, user_id, week, position, topic_id, title, detail, '
                'kind, minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (plan_id, user_id, week['week'], position, topic_id(item['topic']), item['title'],
                 item['detail'], item['kind'], item['minutes']),
            ).lastrowid)
    return plan_id, {'created': {table: ids for table, ids in created.items() if ids}}


# --- the current plan, for logging and for the model ------------------------------

def current_week(plan, today):
    start = _date.fromisoformat(plan['start_date'])
    return max(1, (_date.fromisoformat(today) - start).days // 7 + 1)


def this_weeks_items(conn, user_id, today):
    """Unfinished items of each active plan's current week."""
    plans = conn.execute(
        "SELECT * FROM study_plans WHERE user_id = ? AND status = 'active' "
        'AND start_date <= ? AND end_date >= ? ORDER BY id DESC', (user_id, today, today),
    ).fetchall()
    items = []
    for plan in plans:
        week = current_week(plan, today)
        for row in conn.execute(
            'SELECT i.*, t.name AS topic_name FROM study_plan_items i '
            'LEFT JOIN learning_topics t ON t.id = i.topic_id '
            'WHERE i.plan_id = ? AND i.week = ? AND i.done_at IS NULL ORDER BY i.position',
            (plan['id'], week),
        ):
            items.append({**dict(row), 'plan_title': plan['title'], 'week_number': week})
    return items


def study_picker(conn, user_id, today):
    """What did you study: this week's plan first, then recent topics."""
    options = []
    for item in this_weeks_items(conn, user_id, today)[:5]:
        options.append({'label': item['title'], 'group': "This week's plan",
                        'detail': f'{KIND_LABELS.get(item["kind"], "Learn")} · {item["minutes"]} min planned',
                        'value': f'{item["title"]} [[study item={item["id"]}]]'})
    recent = conn.execute(
        'SELECT t.id, t.name, MAX(s.date) AS last FROM learning_sessions s '
        'JOIN learning_topics t ON t.id = s.topic_id '
        'WHERE s.user_id = ? AND t.archived = 0 GROUP BY t.id ORDER BY last DESC LIMIT 5',
        (user_id,),
    ).fetchall()
    shown = {option['label'].lower() for option in options}
    for row in recent:
        if row['name'].lower() in shown:
            continue
        options.append({'label': row['name'], 'group': 'Recent topics', 'detail': None,
                        'value': f'{row["name"]} [[study topic={row["id"]}]]'})
    return {
        **_card(f'study-pick-{today}', 'What did you study?', 'Tap one, or type something new.',
                options=options, allow_other=True),
        'eyebrow': 'Learning',
    }


def _session_form(choice_tag, title, minutes):
    return {
        **_card(f'study-form-{_slug(title)}', title, 'How long, and how focused?'),
        'eyebrow': 'Learning', 'mode': 'form', 'submit_label': 'Log session',
        'fields': [
            {'id': 'minutes', 'label': 'Minutes', 'type': 'slider', 'required': True, 'value': str(minutes),
             'min': 10, 'max': 240, 'step': 5, 'unit': 'min', 'placeholder': None},
            {'id': 'focus', 'label': 'Focus', 'type': 'rating', 'required': False, 'value': None,
             'min': 1, 'max': 5, 'step': None, 'unit': None, 'placeholder': None},
        ],
        'message_suffix': choice_tag,
    }


def quiz_offer(topic_id, name):
    return {
        **_card(f'quiz-offer-{topic_id}', f'Quiz yourself on {name}?',
                'Three to five quick questions while it is fresh.'),
        'eyebrow': 'Learning',
        'options': [
            {'label': 'Quiz me', 'detail': None, 'value': f'Quiz me on {name} [[quiz topic={topic_id}]]'},
            {'label': 'Not now', 'detail': None, 'value': 'Not now [[quiz_skip=1]]'},
        ],
    }


# --- taps answered without the model -----------------------------------------------

def handle(conn, user_id, message, today):
    """{'reply', 'card', 'queued'} for a study tap that needs no model, else None."""
    choices = parse(message)
    if choices is not None:
        if choices.get('details'):
            return None  # the form is in: the model builds the plan
        card = next_question(conn, user_id, choices, today)
        return {'reply': '', 'card': card, 'queued': []} if card else None

    if '[[quiz_skip=1]]' in (message or ''):
        return {'reply': 'Okay.', 'card': None, 'queued': []}

    done = re.search(r'\[\[quiz_done=(\d+) score=(\d+)\]\]', message or '')
    if done:
        return finish_quiz(conn, user_id, int(done.group(1)), int(done.group(2)))

    saved = re.search(r'\[\[save_plan=(\d+)\]\]', message or '')
    if saved:
        row, plan = load(conn, user_id, int(saved.group(1)), 'study_plan')
        if row is None:
            return {'reply': 'I cannot find that plan any more. Ask me to make it again.', 'card': None,
                    'queued': []}
        if row['saved_id']:
            return {'reply': 'That plan is already saved. It is on the Learning page.', 'card': None,
                    'queued': []}
        return {'reply': f'Saving {plan["title"]}. It is on the Learning page, with this week first.',
                'card': None,
                'queued': [{'type': 'study_plan', 'suggestion_id': row['id'],
                            'summary': f'Saved the study plan {plan["title"]}'}]}

    study = re.search(r'\[\[study((?:\s+\w+=\d+)+)\]\]', message or '')
    if not study:
        return None
    fields = dict(re.findall(r'(\w+)=(\d+)', study.group(1)))
    item = topic = None
    if 'item' in fields:
        item = conn.execute(
            'SELECT i.*, t.name AS topic_name FROM study_plan_items i '
            'LEFT JOIN learning_topics t ON t.id = i.topic_id WHERE i.id = ? AND i.user_id = ?',
            (int(fields['item']), user_id)).fetchone()
        if item is None:
            return None
    if 'topic' in fields or (item and item['topic_id']):
        topic = conn.execute('SELECT id, name FROM learning_topics WHERE id = ? AND user_id = ?',
                             (int(fields.get('topic') or item['topic_id']), user_id)).fetchone()
    if item is None and topic is None:
        return None

    minutes = re.search(r'Minutes: (\d+)', message or '')
    if not minutes:
        # The pick: ask for minutes and focus.
        title = item['title'] if item else topic['name']
        choice = '[[study ' + ' '.join(
            part for part in (item and f'item={item["id"]}', topic and f'topic={topic["id"]}') if part) + ']]'
        return {'reply': '', 'card': _session_form(choice, title, item['minutes'] if item else 45), 'queued': []}

    focus = re.search(r'Focus: (\d) out of 5', message or '')
    name = topic['name'] if topic else item['title']
    action = {
        'type': 'study', 'date': today, 'topic': name,
        'topic_id': topic['id'] if topic else None,
        'plan_item_id': item['id'] if item else None,
        'duration_minutes': int(minutes.group(1)),
        'focus_rating': int(focus.group(1)) if focus else None,
        'summary': f'Study on {today}: {name}, {int(minutes.group(1))} min',
    }
    return {
        'reply': f'Logging {int(minutes.group(1))} minutes of {name}'
                 + (', and ticking it off this week\'s plan.' if item else '.'),
        'card': quiz_offer(topic['id'], topic['name']) if topic else None,
        'queued': [action],
    }


# --- quizzes -----------------------------------------------------------------------

def quiz_card(suggestion_id, quiz):
    return {
        'id': f'quiz-{suggestion_id}', 'source': 'server', 'kind': 'quiz', 'topic': 'learning',
        'eyebrow': 'Quiz', 'title': quiz['title'], 'prompt': f'{len(quiz["questions"])} questions',
        'submit_label': 'Finish', 'quiz_id': suggestion_id, 'questions': quiz['questions'],
    }


def finish_quiz(conn, user_id, suggestion_id, score):
    row, quiz = load(conn, user_id, suggestion_id, 'quiz')
    if row is None:
        return {'reply': 'I cannot find that quiz any more.', 'card': None, 'queued': []}
    total = len(quiz['questions'])
    score = max(0, min(score, total))
    quiz['score'] = score
    conn.execute('UPDATE ai_suggestions SET payload = ? WHERE id = ?', (json.dumps(quiz), row['id']))
    conn.commit()
    if score == total:
        verdict = 'Every one right. That topic is in good shape.'
    elif score >= total * 0.6:
        verdict = 'Solid. Worth one more pass over the ones you missed.'
    else:
        verdict = 'Worth revisiting before moving on - the explanations above are a good start.'
    return {'reply': f'{score} of {total}. {verdict}', 'card': None, 'queued': []}
