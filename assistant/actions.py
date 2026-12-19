"""What the assistant changed: kept so it can be undone, found again and measured.

The assistant applies what it hears without a Save button, so a person needs
three things afterwards. They need to see the change where it lives, so every
action knows its page (`target`). They need to take it back in one tap
(`undo`). And whoever runs the app needs to know where the assistant gets
things wrong, which is what the correction count is for (`note_change`).

## The effect

Appliers describe what they did as an *effect*:

    {"created": {"food_entries": [41, 42]},
     "before":  {"lifestyle_days": [{...the row as it was...}]}}

`created` rows are deleted by undo. `before` rows are put back as they were:
updated where the row still exists, re-inserted where it was deleted. That one
shape covers every applier, including deletions (whose effect is all `before`)
and edits (one `before` row each), so undo is one function rather than one per
action type.

Table names in an effect come from the appliers, never from a request, and
are still checked against UNDOABLE_TABLES before any SQL is built from them.

## What counts as a correction

Any later change to a row an action created or overwrote: an edit on its page,
a delete, or a correction asked of the assistant. It is a deliberately simple
signal. A person who adds their mood to a day the assistant logged water on
also counts, because lifestyle is one row per day; that inflates lifestyle a
little, and is documented rather than special-cased.
"""
import json

import locks


#: Tables undo may write to, with the column that scopes a row to its owner.
#: exercise_sets has no user_id; it is reached only through its session.
UNDOABLE_TABLES = {
    'food_entries': 'user_id',
    'sleep_entries': 'user_id',
    'lifestyle_days': 'user_id',
    'learning_sessions': 'user_id',
    'workout_sessions': 'user_id',
    'exercise_sets': None,
    'tasks': 'user_id',
    'goals': 'user_id',
    # Archived on undo, not deleted - see undo().
    'recipes': 'user_id',
    # A saved study plan: the area and topics it created, the plan, its items.
    'learning_areas': 'user_id',
    'learning_topics': 'user_id',
    'study_plans': 'user_id',
    'study_plan_items': 'user_id',
    # A goal Pulse set, with its milestones and first tasks.
    'goal_milestones': 'user_id',
    # A habit added to the check-in; a routine and its exercises.
    'habits': 'user_id',
    'routines': 'user_id',
    'routine_exercises': None,
    # Targets. One row per person, keyed by user_id rather than id - see _KEYS.
    'user_profile': 'user_id',
    # Something Pulse was told to remember, or to forget - see assistant/memory.py.
    'ai_memories': 'user_id',
    # An inventory item, and a food of their own Pulse created for it. The food
    # is archived on undo, not deleted - see undo().
    'pantry_items': 'user_id',
    'foods': 'user_id',
}

#: The column that identifies a row, where it is not `id`.
_KEYS = {'user_profile': 'user_id'}

#: Parents first, so re-inserting a deleted workout puts the session back
#: before its sets. Deletion runs in the reverse order.
_TABLE_ORDER = ['workout_sessions', 'exercise_sets', 'food_entries', 'sleep_entries',
                'lifestyle_days', 'learning_areas', 'learning_topics', 'learning_sessions',
                'goals', 'goal_milestones', 'tasks', 'recipes', 'study_plans', 'study_plan_items',
                'habits', 'routines', 'routine_exercises', 'user_profile', 'ai_memories', 'foods', 'pantry_items']

#: The rows people look at, which is what "via assistant" marks and what
#: corrections are counted against. exercise_sets is excluded: a set belongs
#: to its session, and the session is what was logged.
TRACKED_TABLES = frozenset(UNDOABLE_TABLES) - {
    # Parts of something else that was logged: a set belongs to its session,
    # and an item, topic or area created by a plan belongs to the plan.
    'exercise_sets', 'study_plan_items', 'learning_topics', 'learning_areas',
    'goal_milestones', 'routine_exercises',
    # Not a row anyone looks at as an entry: targets are a setting.
    'user_profile',
    # A food is reached through the inventory item that holds it.
    'foods',
}


class UndoRefused(Exception):
    """The action cannot be taken back: already undone, locked or not undoable."""


# --- where an action lives ---------------------------------------------------

def target(action):
    """The page an action's change can be seen on, as {path, label}.

    Paths carry the date where the page understands one, so landing there
    shows the right day rather than today.
    """
    kind = action.get('type') or ''
    day = action.get('date')
    entity = action.get('entity') or ''

    if kind in ('meal', 'photo_meal', 'edit_food_entry') or entity == 'food_entry':
        return {'path': f'/nutrition?date={day}' if day else '/nutrition', 'label': 'Nutrition'}
    if kind in ('sleep', 'lifestyle') or entity in ('sleep',):
        return {'path': f'/lifestyle?date={day}' if day else '/lifestyle', 'label': 'Lifestyle'}
    if kind in ('study', 'edit_study_session') or entity == 'study_session':
        return {'path': '/learning', 'label': 'Learning'}
    if kind == 'workout' or entity == 'workout':
        return {'path': '/training', 'label': 'Training'}
    if kind == 'checkin':
        return {'path': f'/today?date={day}' if day else '/today', 'label': 'Today'}
    if kind in ('tasks_done', 'goal_progress'):
        return {'path': '/goals', 'label': 'Goals'}
    if kind == 'recipe':
        return {'path': '/nutrition/book', 'label': 'Recipe book'}
    if kind == 'inventory_item':
        return {'path': '/nutrition?view=inventory', 'label': 'Inventory'}
    if kind == 'dish':
        return {'path': '/nutrition?view=dishes', 'label': 'Dishes'}
    if kind == 'study_plan':
        return {'path': '/learning/plans', 'label': 'Study plans'}
    if kind in ('goal', 'tasks'):
        return {'path': '/goals', 'label': 'Goals'}
    if kind == 'habit':
        return {'path': '/today', 'label': 'Check-in'}
    if kind == 'routine':
        return {'path': '/training', 'label': 'Training'}
    if kind == 'targets':
        return {'path': '/settings', 'label': 'Settings'}
    if kind in ('remember', 'forget'):
        return {'path': '/settings/memory', 'label': 'Pulse memory'}
    return None


def highlight_param(effect):
    """`table:id,table:id` for the rows a page should flash on arrival."""
    if not effect:
        return ''
    parts = [f'{table}:{entity_id}'
             for table, ids in (effect.get('created') or {}).items()
             if table in TRACKED_TABLES for entity_id in ids]
    parts += [f'{table}:{row["id"]}'
              for table, rows in (effect.get('before') or {}).items()
              if table in TRACKED_TABLES for row in rows
              # A row restored by undo of a delete is not on the page yet.
              if table not in (effect.get('deleted') or [])]
    return ','.join(parts)


# --- recording -----------------------------------------------------------------

def _entities(effect):
    seen = set()
    for table, ids in (effect.get('created') or {}).items():
        for entity_id in ids:
            seen.add((table, int(entity_id)))
    for table, rows in (effect.get('before') or {}).items():
        for row in rows:
            seen.add((table, int(row[_KEYS.get(table, 'id')])))
    return sorted(pair for pair in seen if pair[0] in TRACKED_TABLES)


def record(conn, user_id, action, result, effect, proposal_id=None, conversation_id=None):
    """Log one applied action and link the rows it touched. Returns its id."""
    cursor = conn.cursor()
    cursor.execute(
        'INSERT INTO ai_actions (user_id, proposal_id, conversation_id, action_type, '
        'summary, payload, effect, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (user_id, proposal_id, conversation_id, action.get('type') or 'unknown',
         action.get('summary'), json.dumps(action),
         json.dumps(effect) if effect else None, result),
    )
    action_id = cursor.lastrowid
    for table, entity_id in _entities(effect or {}):
        conn.execute(
            'INSERT OR IGNORE INTO ai_action_entities (action_id, entity_table, entity_id) '
            'VALUES (?, ?, ?)',
            (action_id, table, entity_id),
        )
    conn.commit()
    return action_id


def note_change(conn, user_id, table, entity_id, source='manual', exclude_action=None):
    """Count a later change to a row an assistant action wrote.

    Called from the workspace endpoints on edit and delete, and from the
    assistant's own edit and delete actions. Cheap when the row was never the
    assistant's: one indexed lookup that finds nothing.
    """
    if table not in TRACKED_TABLES or entity_id is None:
        return 0
    query = (
        "UPDATE ai_actions SET corrections = corrections + 1, last_correction_source = ?, "
        'corrected_at = CURRENT_TIMESTAMP '
        "WHERE user_id = ? AND status = 'applied' AND id IN ("
        '  SELECT action_id FROM ai_action_entities WHERE entity_table = ? AND entity_id = ?)'
    )
    params = [source, user_id, table, int(entity_id)]
    if exclude_action:
        query += ' AND id != ?'
        params.append(exclude_action)
    changed = conn.execute(query, params).rowcount
    if changed:
        conn.commit()
    return changed


def assistant_ids(conn, user_id, table, ids):
    """Which of these rows an assistant action created or last wrote."""
    ids = [int(value) for value in ids if value is not None]
    if not ids or table not in TRACKED_TABLES:
        return set()
    marks = ','.join('?' for _ in ids)
    rows = conn.execute(
        'SELECT DISTINCT e.entity_id FROM ai_action_entities e '
        'JOIN ai_actions a ON a.id = e.action_id '
        f"WHERE a.user_id = ? AND a.status = 'applied' AND e.entity_table = ? "
        f'AND e.entity_id IN ({marks})',
        (user_id, table, *ids),
    ).fetchall()
    return {row['entity_id'] for row in rows}


# --- reading back ----------------------------------------------------------------

def describe(row):
    """An ai_actions row in the shape the panel and the model both read."""
    payload = json.loads(row['payload'] or '{}')
    effect = json.loads(row['effect']) if row['effect'] else None
    link = target(payload)
    if link and effect:
        highlight = highlight_param(effect)
        if highlight:
            joiner = '&' if '?' in link['path'] else '?'
            link = {**link, 'path': f"{link['path']}{joiner}highlight={highlight}"}
    return {
        'id': row['id'],
        'type': row['action_type'],
        'summary': row['summary'],
        'date': payload.get('date'),
        'status': row['status'],
        'undoable': effect is not None and row['status'] == 'applied',
        'target': link,
        'entities': [{'table': table, 'id': entity_id} for table, entity_id in _entities(effect or {})],
        'created_at': row['created_at'],
        # Which connected app made it (migration 035); None for Pulse itself.
        'via': row['via'] if 'via' in row.keys() else None,
    }


def recent(conn, user_id, limit=10):
    rows = conn.execute(
        'SELECT * FROM ai_actions WHERE user_id = ? ORDER BY id DESC LIMIT ?',
        (user_id, limit),
    ).fetchall()
    return [describe(row) for row in rows]


def get(conn, user_id, action_id):
    return conn.execute(
        'SELECT * FROM ai_actions WHERE id = ? AND user_id = ?', (action_id, user_id),
    ).fetchone()


# --- undo -------------------------------------------------------------------------

def _owned(conn, user_id, table, entity_id):
    column = UNDOABLE_TABLES[table]
    if column is None:
        return True
    key = _KEYS.get(table, 'id')
    return conn.execute(
        f'SELECT 1 FROM {table} WHERE {key} = ? AND {column} = ?', (entity_id, user_id),
    ).fetchone() is not None


def _restore(conn, user_id, table, row):
    """Put a row back as it was: update it if it is there, insert it if not."""
    column = UNDOABLE_TABLES[table]
    if column is not None and row.get(column) != user_id:
        raise UndoRefused('That change belongs to someone else.')
    key = _KEYS.get(table, 'id')
    columns = [name for name in row if name != key]
    exists = conn.execute(f'SELECT 1 FROM {table} WHERE {key} = ?', (row[key],)).fetchone()
    if exists:
        if column is not None and not _owned(conn, user_id, table, row[key]):
            raise UndoRefused('That change belongs to someone else.')
        assignments = ', '.join(f'{name} = ?' for name in columns)
        conn.execute(f'UPDATE {table} SET {assignments} WHERE {key} = ?',
                     (*[row[name] for name in columns], row[key]))
    else:
        names = ', '.join([key, *columns])
        marks = ', '.join('?' for _ in range(len(columns) + 1))
        conn.execute(f'INSERT INTO {table} ({names}) VALUES ({marks})',
                     (row[key], *[row[name] for name in columns]))


def undo(conn, user_id, action_id, today=None, recompute=None):
    """Take an applied action back. Returns the action, described afresh.

    Refused for a day that has locked since: undo is an edit like any other,
    and the seven-day lock applies to it the same way.
    """
    row = get(conn, user_id, action_id)
    if row is None:
        raise UndoRefused('No such action.')
    if row['status'] != 'applied':
        raise UndoRefused(f'That was already {row["status"]}.')
    if not row['effect']:
        raise UndoRefused('This one cannot be undone here. Change it on its page instead.')
    if row['corrections']:
        # Undo would put back the state from before the assistant, silently
        # throwing away whatever the person changed since.
        raise UndoRefused('That has been changed since. Edit it on its page instead.')

    payload = json.loads(row['payload'] or '{}')
    effect = json.loads(row['effect'])
    dates = {payload.get('date')} | set(effect.get('dates') or [])
    dates.discard(None)
    for day in dates:
        if locks.is_locked(day, today):
            raise UndoRefused(str(locks.EntryLocked(day)))

    for table in effect.get('created') or {}:
        if table not in UNDOABLE_TABLES:
            raise UndoRefused(f'Cannot undo a change to {table}.')
    for table in effect.get('before') or {}:
        if table not in UNDOABLE_TABLES:
            raise UndoRefused(f'Cannot undo a change to {table}.')

    try:
        created = effect.get('created') or {}
        for table in reversed(_TABLE_ORDER):
            for entity_id in created.get(table, []):
                if not _owned(conn, user_id, table, entity_id):
                    continue
                if table == 'foods':
                    # Their own food, archived like a removed one: a meal logged
                    # with it in the meantime keeps its numbers.
                    conn.execute('UPDATE foods SET archived = 1 WHERE id = ?', (entity_id,))
                    continue
                if table == 'recipes':
                    # Archived, the way the recipe page removes one: a meal
                    # logged with the dish in the meantime still points at it.
                    conn.execute('UPDATE foods SET archived = 1 WHERE id = '
                                 '(SELECT food_id FROM recipes WHERE id = ?)', (entity_id,))
                    conn.execute('UPDATE recipes SET archived = 1 WHERE id = ?', (entity_id,))
                    continue
                if table == 'learning_topics' and conn.execute(
                        'SELECT 1 FROM learning_sessions WHERE topic_id = ? LIMIT 1', (entity_id,)).fetchone():
                    # Studied since the plan made it: the sessions keep their topic.
                    continue
                if table == 'learning_areas' and conn.execute(
                        'SELECT 1 FROM learning_topics WHERE area_id = ? LIMIT 1', (entity_id,)).fetchone():
                    continue
                if table == 'habits' and conn.execute(
                        'SELECT 1 FROM habit_completions WHERE habit_id = ? LIMIT 1', (entity_id,)).fetchone():
                    # Answered since: archived like the survey page does, keeping the answers.
                    conn.execute('UPDATE habits SET archived = 1 WHERE id = ?', (entity_id,))
                    continue
                if table == 'routines' and conn.execute(
                        'SELECT 1 FROM workout_sessions WHERE routine_id = ? LIMIT 1', (entity_id,)).fetchone():
                    # Trained from since: archived, so the sessions keep their routine.
                    conn.execute('UPDATE routines SET archived = 1 WHERE id = ?', (entity_id,))
                    continue
                if table == 'routines':
                    conn.execute('DELETE FROM routine_exercises WHERE routine_id = ?', (entity_id,))
                if table == 'goals':
                    # Tasks added by hand since may point at it; they stay, unlinked.
                    conn.execute('UPDATE tasks SET goal_id = NULL WHERE goal_id = ?', (entity_id,))
                    conn.execute('DELETE FROM goal_habits WHERE goal_id = ?', (entity_id,))
                if table == 'workout_sessions':
                    conn.execute('DELETE FROM exercise_sets WHERE session_id = ?', (entity_id,))
                conn.execute(f'DELETE FROM {table} WHERE {_KEYS.get(table, "id")} = ?', (entity_id,))

        before = effect.get('before') or {}
        for table in _TABLE_ORDER:
            for saved in before.get(table, []):
                _restore(conn, user_id, table, saved)

        conn.execute(
            "UPDATE ai_actions SET status = 'undone', undone_at = CURRENT_TIMESTAMP WHERE id = ?",
            (action_id,),
        )
        conn.commit()
    except UndoRefused:
        conn.rollback()
        raise

    if recompute:
        if effect.get('recompute_all'):
            # Targets judge every day, so putting them back rescores history.
            recompute(conn, user_id, None)
        for day in sorted(dates):
            recompute(conn, user_id, day)
        conn.commit()
    return describe(get(conn, user_id, action_id))


# --- the measure ------------------------------------------------------------------

def report(conn, days=30):
    """Per action type: how often it was applied, undone and corrected."""
    rows = conn.execute(
        'SELECT action_type, COUNT(*) AS applied, '
        "SUM(CASE WHEN status = 'undone' THEN 1 ELSE 0 END) AS undone, "
        'SUM(CASE WHEN corrections > 0 THEN 1 ELSE 0 END) AS corrected, '
        "SUM(CASE WHEN last_correction_source = 'manual' THEN 1 ELSE 0 END) AS corrected_by_hand, "
        'COUNT(DISTINCT user_id) AS people '
        'FROM ai_actions WHERE created_at >= datetime(\'now\', ?) '
        'GROUP BY action_type ORDER BY applied DESC',
        (f'-{int(days)} days',),
    ).fetchall()
    types = []
    for row in rows:
        applied = row['applied'] or 0
        wrong = (row['undone'] or 0) + (row['corrected'] or 0)
        types.append({
            'type': row['action_type'],
            'applied': applied,
            'undone': row['undone'] or 0,
            'corrected': row['corrected'] or 0,
            'corrected_by_hand': row['corrected_by_hand'] or 0,
            'people': row['people'] or 0,
            # Undone or corrected, over everything applied. Not a precise
            # error rate - a correction can be a change of mind - but the
            # types it ranks highest are the ones worth looking at first.
            'revision_rate': round(wrong / applied, 3) if applied else 0,
        })
    return {'days': int(days), 'types': types,
            'total': sum(item['applied'] for item in types)}
