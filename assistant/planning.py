"""Goals, tasks, habits, routines and targets: the planning half of Pulse.

The same pattern as meals, recipes and study plans. Whatever has a fixed next
step is a card the server builds and answers itself, carried in a hidden
[[...]] tag: the goal's category and details, the open tasks to tick off, a new
habit's form, the routine's split, and the targets form prefilled with the
numbers in force today. The model is only asked for what needs judgement -
milestones and first steps for a goal, and the exercises in a routine.

Everything saved here is an applied action with undo, like everything else
Pulse does.
"""
import re
from datetime import date as _date, timedelta

from . import study

# --- goals ---------------------------------------------------------------------------

#: (value, label, detail). The values are goals_api.CATEGORIES.
GOAL_CATEGORIES = [
    ('fitness', 'Fitness', 'Strength, running, body weight'),
    ('learning', 'Learning', 'A skill, a subject, a qualification'),
    ('lifestyle', 'Lifestyle', 'Sleep, habits, health'),
    ('career', 'Career', 'Work, projects, a new role'),
    ('finance', 'Finance', 'Saving, paying something off'),
    ('other', 'Something else', None),
]
_CATEGORY_VALUES = {value for value, _, _ in GOAL_CATEGORIES}

_GOAL_TAG = re.compile(r'\[\[goal((?:\s+\w+=[\w-]*)*)\s*\]\]')


def parse_goal(message):
    match = _GOAL_TAG.search(message or '')
    if not match:
        return None
    return dict(re.findall(r'(\w+)=([\w-]*)', match.group(1)))


def goal_tag(choices):
    return '[[goal ' + ' '.join(f'{k}={v}' for k, v in choices.items() if v) + ']]'


def _card(card_id, topic, eyebrow, title, prompt, **extra):
    return {
        'id': card_id, 'source': 'server', 'mode': 'choice', 'topic': topic,
        'eyebrow': eyebrow, 'title': title, 'prompt': prompt,
        'allow_other': False, 'submit_label': 'Continue', **extra,
    }


def _field(field_id, label, kind, value=None, required=False, placeholder=None,
           minimum=None, maximum=None, step=None, unit=None, options=None):
    field = {'id': field_id, 'label': label, 'type': kind, 'required': required, 'value': value,
             'placeholder': placeholder, 'min': minimum, 'max': maximum, 'step': step, 'unit': unit}
    if options:
        field['options'] = options
    return field


def goal_question(choices, today, wish=None):
    """The next card in setting a goal, or None once the form is filled in."""
    if not choices.get('category'):
        return _card('goal-category', 'goals', 'New goal', 'What is the goal about?', '', options=[
            {'label': label, 'detail': detail, 'value': f'{label} {goal_tag({**choices, "category": value})}'}
            for value, label, detail in GOAL_CATEGORIES
        ])
    if not choices.get('details'):
        by = (_date.fromisoformat(today) + timedelta(weeks=12)).isoformat()
        return {
            **_card('goal-details', 'goals', 'New goal', 'Describe the goal',
                    'Give it a number if it has one, so progress can be tracked.'),
            'mode': 'form', 'submit_label': 'Plan it',
            'fields': [
                _field('title', 'Goal', 'text', value=wish, required=True,
                       placeholder='e.g. run a half marathon'),
                _field('metric', 'Measured in', 'text', placeholder='e.g. km, kg, books (optional)'),
                _field('target', 'Target', 'number', placeholder='e.g. 21'),
                _field('current', 'Where you are now', 'number', placeholder='e.g. 5'),
                _field('by', 'By', 'date', value=by, required=True),
            ],
            'message_suffix': goal_tag({**choices, 'details': '1'}),
        }
    return None


def clean_goal(title, category, description, metric, target, current, by, milestones, tasks, today):
    """A goal the model proposed, checked. Raises ValueError with what is wrong."""
    title = (title or '').strip()[:120]
    if not title:
        raise ValueError('A goal needs a title.')
    if category not in _CATEGORY_VALUES:
        category = 'other'
    if by:
        try:
            if _date.fromisoformat(by) <= _date.fromisoformat(today):
                raise ValueError('The goal date has to be in the future.')
        except (TypeError, ValueError) as error:
            raise ValueError(str(error) if 'future' in str(error) else f'"{by}" is not a date.') from error
    metric = (metric or '').strip()[:40] or None
    if metric and target is None:
        raise ValueError('A measured goal needs a target number.')
    clean_milestones = []
    for entry in milestones or []:
        name = (entry.get('title') or '').strip()[:120]
        if not name:
            continue
        on = entry.get('target_date')
        if on:
            try:
                _date.fromisoformat(on)
            except ValueError:
                on = None
        clean_milestones.append({'title': name, 'target_date': on})
    clean_tasks = []
    for entry in tasks or []:
        name = (entry.get('title') or '').strip()[:160]
        if not name:
            continue
        due = entry.get('due_date')
        if due:
            try:
                _date.fromisoformat(due)
            except ValueError:
                due = None
        clean_tasks.append({'title': name, 'due_date': due})
    if not 2 <= len(clean_milestones) <= 8:
        raise ValueError('Give 2 to 8 milestones, in order.')
    if len(clean_tasks) > 6:
        raise ValueError('At most 6 first steps: the ones to do this week or two.')
    return {
        'title': title, 'category': category, 'description': (description or '').strip()[:400] or None,
        'metric': metric, 'target': float(target) if metric else None,
        'current': float(current or 0) if metric else 0, 'by': by,
        'milestones': clean_milestones, 'tasks': clean_tasks,
    }


def _short(day):
    """'Mar 4': strftime's %-d is not portable to Windows, so strip the zero by hand."""
    moment = _date.fromisoformat(day)
    return f'{moment.strftime("%b")} {moment.day}'


def goal_card(suggestion_id, goal, saved=False):
    sections = [{
        'heading': 'Milestones',
        'items': [entry['title'] + (f' · by {_short(entry["target_date"])}' if entry['target_date'] else '')
                  for entry in goal['milestones']],
        'ordered': True,
    }]
    if goal['tasks']:
        sections.append({
            'heading': 'First steps, added to your tasks',
            'items': [entry['title'] + (f' · {_short(entry["due_date"])}' if entry['due_date'] else '')
                      for entry in goal['tasks']],
            'ordered': False,
        })
    measured = (f'{goal["current"]:g} → {goal["target"]:g} {goal["metric"]}' if goal['metric'] else None)
    options = [] if saved else [
        {'label': 'Save this goal', 'detail': 'Adds it to Goals, with its milestones and tasks',
         'value': f'Save the goal {goal["title"]} [[save_goal={suggestion_id}]]'},
    ]
    return {
        **_card(f'goal-{suggestion_id}', 'goals', 'New goal', goal['title'], ' · '.join(part for part in (
            measured, f'by {_short(goal["by"])}' if goal['by'] else None, goal['description']) if part)),
        'options': options, 'sections': sections, 'layout': 'list',
        'allow_other': not saved, 'other_placeholder': 'Change something, e.g. "fewer milestones"',
    }


def write_goal(conn, user_id, goal, today):
    """Create the goal, its milestones and its first tasks. Returns (goal_id, effect)."""
    goal_id = conn.execute(
        'INSERT INTO goals (user_id, title, description, category, accent, status, target_date, '
        'metric_name, target_value, current_value, started_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (user_id, goal['title'], goal['description'], goal['category'], 'goals', 'active', goal['by'],
         goal['metric'], goal['target'], goal['current'] or 0, today),
    ).lastrowid
    milestones = [conn.execute(
        'INSERT INTO goal_milestones (goal_id, user_id, title, target_date, position) VALUES (?, ?, ?, ?, ?)',
        (goal_id, user_id, entry['title'], entry['target_date'], position)).lastrowid
        for position, entry in enumerate(goal['milestones'])]
    tasks = _insert_tasks(conn, user_id, [{**entry, 'goal_id': goal_id, 'priority': 2} for entry in goal['tasks']])
    return goal_id, {'created': {'goals': [goal_id], 'goal_milestones': milestones, 'tasks': tasks}}


# --- tasks ---------------------------------------------------------------------------

def _insert_tasks(conn, user_id, tasks):
    position = conn.execute('SELECT COALESCE(MAX(position), -1) + 1 AS p FROM tasks WHERE user_id = ?',
                            (user_id,)).fetchone()['p']
    return [conn.execute(
        'INSERT INTO tasks (user_id, goal_id, title, due_date, priority, position) VALUES (?, ?, ?, ?, ?, ?)',
        (user_id, entry.get('goal_id'), entry['title'], entry.get('due_date'),
         int(entry.get('priority') or 2), position + offset)).lastrowid
        for offset, entry in enumerate(tasks)]


def open_tasks(conn, user_id, limit=12):
    return conn.execute(
        'SELECT t.id, t.title, t.due_date, g.title AS goal FROM tasks t LEFT JOIN goals g ON g.id = t.goal_id '
        'WHERE t.user_id = ? AND t.completed_on IS NULL AND t.archived = 0 '
        'ORDER BY t.due_date IS NULL, t.due_date, t.priority, t.position LIMIT ?',
        (user_id, limit)).fetchall()


def tasks_card(conn, user_id, today):
    """Open tasks to tick off, several at once. None when there are none."""
    rows = open_tasks(conn, user_id)
    if not rows:
        return None

    def detail(row):
        parts = []
        if row['due_date']:
            parts.append('Overdue' if row['due_date'] < today else
                         'Due today' if row['due_date'] == today else f'Due {_short(row["due_date"])}')
        if row['goal']:
            parts.append(row['goal'])
        return ' · '.join(parts) or None

    return {
        **_card('tasks-done', 'goals', 'Tasks', 'What did you get done?', 'Tick everything you finished.'),
        'mode': 'multi', 'submit_label': 'Mark done', 'layout': 'list',
        'options': [{'label': row['title'], 'detail': detail(row),
                     'value': f'{row["title"]} [[task_done={row["id"]}]]'} for row in rows],
    }


# --- habits --------------------------------------------------------------------------

#: How a habit question is answered. The values are survey_api.SURVEY_TYPES.
HABIT_KINDS = {'yes or no': 'yes-no', 'a rating out of 5': 'rating', 'a note': 'text'}


def habit_form(name=None):
    return {
        **_card('habit-new', 'lifestyle', 'New habit', 'Add a habit to your check-in',
                'It joins the questions you answer each evening.'),
        'mode': 'form', 'submit_label': 'Add habit',
        'fields': [
            _field('name', 'Habit', 'text', value=name, required=True,
                   placeholder='e.g. Did you meditate for 10 minutes?'),
            _field('kind', 'Answered with', 'select', value='yes or no', required=True,
                   options=['Yes or no', 'A rating out of 5', 'A note']),
        ],
        'message_suffix': '[[habit new=1]]',
    }


def clean_habit(name, kind):
    name = (name or '').strip()
    if not name:
        raise ValueError('A habit needs a name.')
    if len(name) > 200:
        raise ValueError('That habit is too long.')
    if kind not in HABIT_KINDS.values():
        raise ValueError('A habit is answered yes-no, rating or text.')
    if not name.endswith('?'):
        # Every check-in item is a question; "Meditate 10 minutes" becomes one.
        name = name[0].upper() + name[1:]
    return {'name': name, 'kind': kind}


def write_habit(conn, user_id, habit):
    last = conn.execute('SELECT MAX(position) AS p FROM habits WHERE archived = 0 AND is_core = 0 '
                        'AND user_id = ?', (user_id,)).fetchone()
    from uuid import uuid4
    habit_id = conn.execute(
        'INSERT INTO habits (user_id, group_id, is_core, slug, name, type, icon, weight, options, position, '
        'archived) VALUES (?, NULL, 0, ?, ?, ?, ?, ?, NULL, ?, 0)',
        (user_id, str(uuid4()), habit['name'], habit['kind'], 'default',
         # A rating is never scored, so it carries no weight (see survey_api._clean).
         0 if habit['kind'] == 'rating' else 1, ((last['p'] if last else None) or 0) + 1),
    ).lastrowid
    return habit_id, {'created': {'habits': [habit_id]}}


# --- routines ------------------------------------------------------------------------

#: (value, label, detail): the split a routine is for.
SPLITS = [
    ('push', 'Push', 'Chest, shoulders, triceps'),
    ('pull', 'Pull', 'Back, biceps'),
    ('legs', 'Legs', 'Quads, hamstrings, glutes, calves'),
    ('upper', 'Upper body', None),
    ('lower', 'Lower body', None),
    ('full-body', 'Full body', None),
]
SPLIT_TYPES = {'push': 'push-pull-legs', 'pull': 'push-pull-legs', 'legs': 'push-pull-legs',
               'upper': 'upper-lower', 'lower': 'upper-lower', 'full-body': 'full-body'}


def routine_picker():
    return _card('routine-split', 'training', 'New routine', 'What is the routine for?',
                 'Pick a split, or describe it.', allow_other=True, options=[
                     {'label': label, 'detail': detail,
                      'value': f'Build me a {label.lower()} routine [[routine split={value}]]'}
                     for value, label, detail in SPLITS
                 ])


def write_routine(conn, user_id, routine):
    routine_id = conn.execute('INSERT INTO routines (user_id, name, split_type, notes) VALUES (?, ?, ?, ?)',
                              (user_id, routine['name'], routine['split_type'], routine['notes'])).lastrowid
    rows = [conn.execute(
        'INSERT INTO routine_exercises (routine_id, exercise_id, position, target_sets, target_reps) '
        'VALUES (?, ?, ?, ?, ?)',
        (routine_id, entry['exercise_id'], position, entry['sets'], entry['reps'])).lastrowid
        for position, entry in enumerate(routine['exercises'])]
    return routine_id, {'created': {'routines': [routine_id], 'routine_exercises': rows}}


# --- targets -------------------------------------------------------------------------

#: (column, form label, unit, form field id). Sleep and study are asked in
#: hours, which is how people think of them, and stored in minutes.
TARGET_FIELDS = [
    ('calorie_target', 'Calories', 'kcal', 'calories'),
    ('protein_target_g', 'Protein', 'g', 'protein'),
    ('water_target_ml', 'Water', 'ml', 'water'),
    ('step_target', 'Steps', None, 'steps'),
    ('sleep_target_minutes', 'Sleep', 'h', 'sleep'),
    ('weekly_study_minutes', 'Study a week', 'h', 'study'),
]
#: Plausible ranges, in stored units. Anything outside is a typo, not a target.
TARGET_RANGES = {
    'calorie_target': (1000, 6000), 'protein_target_g': (20, 400), 'water_target_ml': (500, 8000),
    'step_target': (1000, 50000), 'sleep_target_minutes': (240, 720), 'weekly_study_minutes': (30, 4200),
}
_IN_HOURS = {'sleep_target_minutes', 'weekly_study_minutes'}


def current_targets(conn, user_id, today):
    """The targets in force today, in stored units, from the same resolver Nutrition uses."""
    from scoring import nutrition as nut
    row = conn.execute('SELECT * FROM user_profile WHERE user_id = ?', (user_id,)).fetchone()
    profile = dict(row) if row else {}
    weight = conn.execute("SELECT value FROM body_measurements WHERE user_id = ? AND metric = 'weight' "
                          'ORDER BY date DESC LIMIT 1', (user_id,)).fetchone()
    resolved = nut.resolve_targets(profile, weight['value'] if weight else None, _date.fromisoformat(today))
    return {
        'calorie_target': resolved['calories'], 'protein_target_g': resolved['protein_g'],
        'water_target_ml': resolved['water_ml'], 'step_target': resolved['steps'],
        'sleep_target_minutes': resolved['sleep_minutes'], 'weekly_study_minutes': resolved['weekly_study_minutes'],
    }


def _shown(column, value):
    if value is None:
        return None
    if column in _IN_HOURS:
        return f'{value / 60:g}'
    return str(int(round(value)))


def targets_card(conn, user_id, today):
    now = current_targets(conn, user_id, today)
    return {
        **_card('targets', 'goals', 'Targets', 'Your daily targets',
                'Change any you like. These are what your days are judged against.'),
        'mode': 'form', 'submit_label': 'Save targets',
        'fields': [
            _field(field_id, label, 'number', value=_shown(column, now[column]), unit=unit,
                   step=0.5 if column in _IN_HOURS else None)
            for column, label, unit, field_id in TARGET_FIELDS
        ],
        'message_suffix': '[[targets set=1]]',
    }


def clean_targets(values):
    """{column: stored value} for the targets given, checked. Raises ValueError."""
    clean = {}
    for column, value in values.items():
        if value is None or column not in TARGET_RANGES:
            continue
        number = float(value)
        low, high = TARGET_RANGES[column]
        if not low <= number <= high:
            label = next(entry[1] for entry in TARGET_FIELDS if entry[0] == column)
            shown = f'{low / 60:g}-{high / 60:g} hours' if column in _IN_HOURS else f'{low}-{high}'
            raise ValueError(f'{label} should be between {shown}.')
        clean[column] = int(round(number))
    if not clean:
        raise ValueError('No targets given.')
    return clean


def _targets_from_form(message):
    """Parse "Calories: 2200 kcal; Sleep: 7.5 h; ..." into stored units."""
    values = {}
    for column, label, _, _ in TARGET_FIELDS:
        found = re.search(rf'(?:^|; ){re.escape(label)}: ([\d.]+)', message)
        if found:
            number = float(found.group(1))
            values[column] = number * 60 if column in _IN_HOURS else number
    return values


def describe_targets(clean):
    parts = []
    for column, label, unit, _ in TARGET_FIELDS:
        if column in clean:
            value = clean[column]
            shown = f'{value / 60:g} h' if column in _IN_HOURS else f'{value:,}' + (f' {unit}' if unit else '')
            parts.append(f'{label.lower()} {shown}')
    return ', '.join(parts)


def targets_action(conn, user_id, today, values):
    """The queued action for the targets that differ from today's. None when nothing changed."""
    clean = clean_targets(values)
    now = current_targets(conn, user_id, today)
    changed = {column: value for column, value in clean.items() if now.get(column) != value}
    if not changed:
        return None
    return {'type': 'targets', 'targets': changed, 'summary': f'Targets: {describe_targets(changed)}'}


def write_targets(conn, user_id, targets):
    """Set the targets, keeping the profile row as it was for undo."""
    row = conn.execute('SELECT * FROM user_profile WHERE user_id = ?', (user_id,)).fetchone()
    columns = sorted(targets)
    if row is None:
        conn.execute(f'INSERT INTO user_profile (user_id, {", ".join(columns)}) '
                     f'VALUES (?{", ?" * len(columns)})', (user_id, *[targets[c] for c in columns]))
        return {'created': {'user_profile': [user_id]}, 'recompute_all': True}
    conn.execute(f'UPDATE user_profile SET {", ".join(f"{c} = ?" for c in columns)}, '
                 'updated_at = CURRENT_TIMESTAMP WHERE user_id = ?', (*[targets[c] for c in columns], user_id))
    return {'before': {'user_profile': [dict(row)]}, 'recompute_all': True}


# --- taps answered without the model --------------------------------------------------

def _done(reply, card=None, queued=None):
    return {'reply': reply, 'card': card, 'queued': queued or []}


def handle(conn, user_id, message, today):
    """{'reply', 'card', 'queued'} for a planning tap that needs no model, else None."""
    message = message or ''

    choices = parse_goal(message)
    if choices is not None:
        if choices.get('details'):
            return None  # the form is in: the model writes the milestones
        card = goal_question(choices, today)
        return _done('', card) if card else None

    saved = re.search(r'\[\[save_goal=(\d+)\]\]', message)
    if saved:
        row, goal = study.load(conn, user_id, int(saved.group(1)), 'goal')
        if row is None:
            return _done('I cannot find that goal any more. Ask me to set it again.')
        if row['saved_id']:
            return _done('That goal is already saved. It is on the Goals page.')
        return _done(f'Saving {goal["title"]}. It is on the Goals page with its milestones'
                     + (', and its first steps are in your tasks.' if goal['tasks'] else '.'),
                     queued=[{'type': 'goal', 'suggestion_id': row['id'], 'summary': f'New goal: {goal["title"]}'}])

    done_ids = [int(value) for value in re.findall(r'\[\[task_done=(\d+)\]\]', message)]
    if done_ids:
        marks = ','.join('?' for _ in done_ids)
        rows = conn.execute(f'SELECT id, title FROM tasks WHERE user_id = ? AND completed_on IS NULL '
                            f'AND id IN ({marks})', (user_id, *done_ids)).fetchall()
        if not rows:
            return _done('Those are already done.')
        titles = ', '.join(row['title'] for row in rows)
        return _done(f'Nice. Ticked off: {titles}.', queued=[{
            'type': 'tasks_done', 'date': today, 'summary': f'Mark done: {titles}',
            'tasks': [{'task_id': row['id'], 'title': row['title']} for row in rows]}])

    if '[[habit new=1]]' in message:
        name = re.search(r'(?:^|; )Habit: (.+?)(?:; Answered with: |\s*\[\[)', message)
        kind = re.search(r'Answered with: (.+?)\s*(?:;|\[\[)', message)
        try:
            habit = clean_habit(name.group(1) if name else '',
                                HABIT_KINDS.get((kind.group(1) if kind else 'yes or no').strip().lower(), 'yes-no'))
        except ValueError as error:
            return _done(f'{error} Try again.', habit_form())
        return _done(f'Added "{habit["name"]}" to your evening check-in.',
                     queued=[{'type': 'habit', **habit, 'summary': f'New habit: {habit["name"]}'}])

    if '[[targets set=1]]' in message:
        try:
            action = targets_action(conn, user_id, today, _targets_from_form(message))
        except ValueError as error:
            return _done(f'{error} Nothing was changed.', targets_card(conn, user_id, today))
        if action is None:
            return _done('Those are the targets you already have, so nothing changed.')
        return _done(f'Updated: {describe_targets(action["targets"])}.', queued=[action])

    return None

