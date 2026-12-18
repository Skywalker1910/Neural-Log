"""After a change is applied, read it back and say what was actually stored.

The confirmation under a Pulse reply used to repeat the proposal: "Breakfast:
Oats 80 g". That is what was *meant*. What landed can differ - an applier merges
a lifestyle row with the steps already there, sleep minutes are worked out from
clock times, a food id can be swapped for the person's own copy, a row can fail
to appear at all - and the person deserves to see the version the app will
actually use from now on.

So after each action applies, `read_back` queries the rows the applier says it
touched (its `effect`, the same record Undo uses) and returns:

- `stored_summary`, a sentence built from those rows, which the panel shows in
  place of the proposal's summary;
- `mismatches`, each a field whose stored value differs from what was intended.
  Any mismatch becomes a warning on the confirmation. It is never hidden: a
  mismatch is either a bug or a rule the person did not know about, and both
  are worth seeing.

Read-only. It never corrects anything; correcting is a new proposal.
"""
from . import planning

#: Grams and minutes are compared with a little slack for float storage.
TOLERANCE = 0.05


def _created(effect, table):
    return list(((effect or {}).get('created') or {}).get(table) or [])


def _same(intended, stored):
    if intended is None:
        return True
    if isinstance(intended, (int, float)) and isinstance(stored, (int, float)):
        return abs(float(intended) - float(stored)) <= TOLERANCE
    return str(intended) == str(stored)


def _check(mismatches, field, intended, stored):
    if not _same(intended, stored):
        mismatches.append({'field': field, 'intended': intended, 'stored': stored})


def _number(value):
    if value is None:
        return 'none'
    return f'{float(value):g}'


def _meal(conn, user_id, action, effect):
    ids = _created(effect, 'food_entries')
    marks = ','.join('?' for _ in ids) or 'NULL'
    rows = conn.execute(
        'SELECT food_entries.id, food_entries.date, food_entries.meal, food_entries.food_id, '
        '       food_entries.grams, foods.name FROM food_entries '
        'JOIN foods ON foods.id = food_entries.food_id '
        f'WHERE food_entries.user_id = ? AND food_entries.id IN ({marks}) ORDER BY food_entries.position',
        (user_id, *ids),
    ).fetchall()
    mismatches = []
    items = action.get('items') or []
    if len(rows) != len(items):
        mismatches.append({'field': 'items', 'intended': len(items), 'stored': len(rows)})
    for item, row in zip(items, rows):
        name = item.get('name') or row['name']
        _check(mismatches, f'{name} grams', item.get('grams'), row['grams'])
        if item.get('food_id') is not None:
            _check(mismatches, f'{name} food', item.get('food_id'), row['food_id'])
    for row in rows:
        _check(mismatches, 'meal', action.get('meal'), row['meal'])
        _check(mismatches, 'date', action.get('date'), row['date'])
    meal = rows[0]['meal'] if rows else action.get('meal')
    day = rows[0]['date'] if rows else action.get('date')
    stored = ', '.join(f'{row["name"]} {_number(row["grams"])} g' for row in rows) or 'nothing'
    return f'{(meal or "meal").title()} on {day}: {stored}', mismatches


def _sleep(conn, user_id, action, effect):
    ids = _created(effect, 'sleep_entries')
    row = conn.execute('SELECT * FROM sleep_entries WHERE user_id = ? AND id = ?',
                       (user_id, ids[0] if ids else None)).fetchone()
    if row is None:
        return None, [{'field': 'sleep', 'intended': 'a night', 'stored': None}]
    mismatches = []
    for field in ('bedtime', 'wake_time', 'quality', 'duration_minutes', 'date'):
        _check(mismatches, field, action.get(field), row[field])
    minutes = row['duration_minutes'] or 0
    clock = f', {row["bedtime"]} to {row["wake_time"]}' if row['bedtime'] and row['wake_time'] else ''
    return f'Sleep on {row["date"]}: {minutes // 60} h {minutes % 60:02d} min{clock}', mismatches


def _lifestyle(conn, user_id, action, effect):
    row = conn.execute('SELECT * FROM lifestyle_days WHERE user_id = ? AND date = ?',
                       (user_id, action.get('date'))).fetchone()
    if row is None:
        return None, [{'field': 'lifestyle', 'intended': 'a row', 'stored': None}]
    mismatches = []
    for field in ('water_ml', 'steps', 'mood'):
        _check(mismatches, field, action.get(field), row[field])
    parts = [f'{label} {_number(row[field])}' for field, label in
             (('water_ml', 'water ml'), ('steps', 'steps'), ('mood', 'mood'))
             if row[field] is not None]
    return f'{row["date"]}: ' + (', '.join(parts) or 'nothing recorded'), mismatches


def _study(conn, user_id, action, effect):
    ids = _created(effect, 'learning_sessions')
    row = conn.execute('SELECT * FROM learning_sessions WHERE user_id = ? AND id = ?',
                       (user_id, ids[0] if ids else None)).fetchone()
    if row is None:
        return None, [{'field': 'session', 'intended': 'a session', 'stored': None}]
    mismatches = []
    _check(mismatches, 'duration_minutes', action.get('duration_minutes'), row['duration_minutes'])
    _check(mismatches, 'date', action.get('date'), row['date'])
    return f'Study on {row["date"]}: {row["duration_minutes"]} min', mismatches


def _workout(conn, user_id, action, effect):
    ids = _created(effect, 'workout_sessions')
    row = conn.execute('SELECT * FROM workout_sessions WHERE user_id = ? AND id = ?',
                       (user_id, ids[0] if ids else None)).fetchone()
    if row is None:
        return None, [{'field': 'workout', 'intended': 'a session', 'stored': None}]
    stored_sets = conn.execute('SELECT COUNT(*) AS n FROM exercise_sets WHERE session_id = ?',
                               (row['id'],)).fetchone()['n']
    intended_sets = sum(len(entry.get('sets') or []) for entry in action.get('exercises') or [])
    mismatches = []
    _check(mismatches, 'sets', intended_sets, stored_sets)
    _check(mismatches, 'date', action.get('date'), row['date'])
    volume = f', {round(row["total_volume"]):,} kg volume' if row['total_volume'] else ''
    return f'{row["name"] or "Session"} on {row["date"]}: {stored_sets} sets{volume}', mismatches


def _edit_food_entry(conn, user_id, action, effect):
    row = conn.execute(
        'SELECT food_entries.*, foods.name FROM food_entries JOIN foods ON foods.id = food_entries.food_id '
        'WHERE food_entries.user_id = ? AND food_entries.id = ?', (user_id, action.get('entry_id')),
    ).fetchone()
    if row is None:
        return None, [{'field': 'entry', 'intended': 'the edited row', 'stored': None}]
    mismatches = []
    for field in ('grams', 'meal', 'food_id'):
        _check(mismatches, field, action.get(field), row[field])
    return f'{row["name"]} {_number(row["grams"])} g, {row["meal"]} on {row["date"]}', mismatches


def _edit_study_session(conn, user_id, action, effect):
    row = conn.execute('SELECT * FROM learning_sessions WHERE user_id = ? AND id = ?',
                       (user_id, action.get('session_id'))).fetchone()
    if row is None:
        return None, [{'field': 'session', 'intended': 'the edited row', 'stored': None}]
    mismatches = []
    _check(mismatches, 'duration_minutes', action.get('duration_minutes'), row['duration_minutes'])
    return f'Study on {row["date"]}: {row["duration_minutes"]} min', mismatches


def _delete(conn, user_id, action, effect):
    for table in (effect or {}).get('deleted') or []:
        still = conn.execute(f'SELECT 1 FROM {table} WHERE id = ? AND user_id = ?',
                             (action.get('id'), user_id)).fetchone()
        if still:
            return None, [{'field': 'deleted', 'intended': True, 'stored': False}]
    return 'Removed.', []


def _goal_progress(conn, user_id, action, effect):
    row = conn.execute('SELECT title, current_value, metric_name FROM goals WHERE id = ? AND user_id = ?',
                       (action.get('goal_id'), user_id)).fetchone()
    if row is None:
        return None, [{'field': 'goal', 'intended': 'the goal', 'stored': None}]
    mismatches = []
    _check(mismatches, 'current_value', action.get('current_value'), row['current_value'])
    unit = f' {row["metric_name"]}' if row['metric_name'] else ''
    return f'{row["title"]} is at {_number(row["current_value"])}{unit}', mismatches


def _tasks_done(conn, user_id, action, effect):
    mismatches = []
    for entry in action.get('tasks') or []:
        row = conn.execute('SELECT completed_on FROM tasks WHERE id = ? AND user_id = ?',
                           (entry.get('task_id'), user_id)).fetchone()
        if row is None or row['completed_on'] is None:
            mismatches.append({'field': f'task {entry.get("task_id")}', 'intended': 'done', 'stored': 'open'})
    return f'{len(action.get("tasks") or []) - len(mismatches)} task(s) marked done', mismatches


def _targets(conn, user_id, action, effect, today):
    now = planning.current_targets(conn, user_id, today)
    mismatches = []
    for column, value in (action.get('targets') or {}).items():
        if column in now:
            _check(mismatches, column, value, now[column])
    shown = planning.describe_targets({column: now[column] for column in (action.get('targets') or {})
                                       if now.get(column) is not None})
    return f'Targets now: {shown}', mismatches


def _created_rows_exist(conn, effect):
    """For actions without a specific check: everything it says it created is there."""
    mismatches = []
    for table, ids in ((effect or {}).get('created') or {}).items():
        columns = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
        if 'id' not in columns:
            continue  # keyed some other way (user_profile by user_id); nothing generic to check
        for row_id in ids:
            if not conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (row_id,)).fetchone():
                mismatches.append({'field': f'{table} {row_id}', 'intended': 'created', 'stored': None})
    return None, mismatches


def _photo_meal(conn, user_id, action, effect):
    """A meal from a photo: one dish line, or its items (new foods have no id yet)."""
    items = action.get('items') or []
    if action.get('as_dish') and action.get('name'):
        shaped = [{'name': action['name'], 'grams': round(sum(float(i.get('grams') or 0) for i in items), 1)}]
    else:
        shaped = [{'name': i.get('name'), 'grams': i.get('grams'), 'food_id': i.get('food_id')} for i in items]
    return _meal(conn, user_id, {**action, 'items': shaped}, effect)


_READERS = {
    'photo_meal': _photo_meal,
    'meal': _meal, 'sleep': _sleep, 'lifestyle': _lifestyle, 'study': _study, 'workout': _workout,
    'edit_food_entry': _edit_food_entry, 'edit_study_session': _edit_study_session,
    'delete': _delete, 'goal_progress': _goal_progress, 'tasks_done': _tasks_done,
}


def read_back(conn, user_id, action, effect, today=None):
    """{'stored_summary', 'mismatches', 'warning'} for one applied action.

    `stored_summary` is None when there is nothing more specific to say than the
    proposal's own summary. `warning` is a sentence for the person, or None.
    A failure to read back is reported as a warning rather than raised: the
    change itself has already been applied and logged.
    """
    kind = action.get('type')
    try:
        if kind == 'targets':
            stored, mismatches = _targets(conn, user_id, action, effect, today)
        elif kind in _READERS:
            stored, mismatches = _READERS[kind](conn, user_id, action, effect)
        else:
            stored, mismatches = _created_rows_exist(conn, effect)
    except Exception as error:  # noqa: BLE001 - a read-back must never fail an applied change
        return {'stored_summary': None, 'mismatches': [],
                'warning': f'Saved, but it could not be read back to check ({error}).'}

    warning = None
    if mismatches:
        details = '; '.join(
            f'{item["field"]}: asked for {item["intended"]}, stored {item["stored"]}' for item in mismatches[:4]
        )
        warning = f'What was stored differs from what was asked for - {details}.'
    return {'stored_summary': stored, 'mismatches': mismatches, 'warning': warning}
