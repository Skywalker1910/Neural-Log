"""What the assistant can see, and what it can ask for.

Two kinds of tool, and the split is the whole safety model.

**Read tools run.** They query the database and hand the result back to the
model, because reading is free of consequence.

**Write tools do not write.** They validate their arguments, turn them into a
normalised action, and queue it. Nothing reaches the app until a person presses
Save. The model is told this in as many words, so it says "ready to log" rather
than "logged" - a model that believes it has already saved will happily move on
and leave the person thinking their day is recorded.

## Why not just wrap the HTTP endpoints

Because they are already here. Calling `/api/nutrition/<date>/entries` from
inside the same process means constructing a request, carrying the session
cookie, and parsing a response, to reach a function that is three imports away.
Worse, it puts the assistant's writes on the same path as the user's, so the
`before_request` CSRF guard has to be worked around - and working around CSRF is
not something a codebase should learn how to do.

The cost is that these handlers duplicate a little validation. That is the right
trade: the duplication is small and visible, and the alternative was a hole.

## Why so few tools

Fourteen, against sixty-odd endpoints. A model given sixty tools chooses worse
than one given fourteen, and most of those endpoints are read paths that collapse
into a single "what happened on this day" call. Tools are a prompt, not an API
surface - they should describe the jobs, not the routes.
"""
import json
from datetime import date as _date

import locks
import time_zones
from scoring.units import VOLUME_KG_SQL, to_kg

TOOLS = {}


class ToolError(Exception):
    """A tool was called with arguments it cannot use.

    Raised rather than returned, and caught by the runner, which hands the text
    back to the model as the tool's result. The model then usually fixes it
    itself - which is the point of saying what was wrong rather than just that
    something was.
    """


class ToolContext:
    """Everything a tool is allowed to touch.

    Carries the user id explicitly rather than reading the Flask session, so a
    tool cannot accidentally act as whoever is logged in when it happens to run -
    and so the whole registry is testable without a request.
    """

    def __init__(self, conn, user_id, today=None, username=None, record_checklist=None):
        self.conn = conn
        self.user_id = user_id
        # The person's own date: the server's is UTC, already tomorrow for
        # anyone in the Americas every evening.
        self.today = today or time_zones.local_today(conn, user_id).isoformat()
        self.username = username or f'user_{user_id}'
        # app.record_checklist_day, injected. Answering the check-in has to run
        # the same code the Today page runs - see _apply_checkin - and tools.py
        # cannot import app without a cycle.
        self.record_checklist = record_checklist
        self.queued = []
        # Set by each applier to what it changed - see assistant/actions.py.
        # None means the action cannot be undone.
        self.effect = None
        # A card the model chose to show instead of typing a question.
        self.card = None


def tool(name, description, parameters, writes=False):
    def register(handler):
        TOOLS[name] = {
            'name': name,
            'description': description,
            'parameters': parameters,
            'handler': handler,
            'writes': writes,
        }
        return handler
    return register


def schema_for_provider():
    """Tool definitions in the shape the Responses API wants.

    `strict` with `additionalProperties: false` throughout, which is what makes
    the arguments arrive schema-valid instead of merely plausible - the same
    choice the portfolio assistant makes, and worth more here because these
    arguments become database rows.
    """
    return [
        {
            'type': 'function',
            'name': spec['name'],
            'description': spec['description'],
            'strict': True,
            'parameters': spec['parameters'],
        }
        for spec in TOOLS.values()
    ]


def _date_or_today(ctx, value):
    day = (value or '').strip() or ctx.today
    try:
        _date.fromisoformat(day)
    except ValueError:
        raise ToolError(f'"{day}" is not a date. Use YYYY-MM-DD.')
    return day


class FutureLog(ToolError):
    """A log dated after the person's today."""


def ensure_not_future(day, today):
    """A log is a record of what happened, so it cannot be dated after today.

    Meals, workouts, sleep, lifestyle, study sessions and check-ins are logs;
    plans, goals, tasks and routines are not and may be dated ahead. `today` is
    the person's own date (time_zones.local_today), never the server's.
    """
    if str(day)[:10] > str(today)[:10]:
        raise FutureLog(
            f'{day} has not happened yet. Logs record what was done, so they go on '
            f'today ({today}) or an earlier day. Use today unless the person named '
            'a past date.'
        )


def _rows(ctx, table, where, params):
    """Full rows as dicts: the snapshot undo puts back."""
    return [dict(row) for row in ctx.conn.execute(
        f'SELECT * FROM {table} WHERE {where}', params).fetchall()]


def _obj(properties, required):
    return {
        'type': 'object',
        'properties': properties,
        'required': required,
        'additionalProperties': False,
    }


def _existing_responses(conn, user_id, date):
    """This day's checklist answers, as `{question name: response}`.

    Two things about the storage are easy to get wrong, so they are decided once
    here. The answers are not a column - they live inside `daily_log.payload_json`
    under `items`, which is the snapshot `day_detail` reads. And they are keyed by
    question *name*, not id, because that is the shape `record_checklist_day`
    expects and the shape the Today page posts.
    """
    row = conn.execute(
        'SELECT payload_json FROM daily_log WHERE user_id = ? AND date = ?',
        (user_id, date),
    ).fetchone()
    if not row:
        return {}

    try:
        payload = json.loads(row['payload_json'] or '{}')
    except (TypeError, ValueError):
        return {}

    return {
        item.get('name'): item.get('response')
        for item in payload.get('items', [])
        if item.get('name') and str(item.get('response') or '').strip()
    }


# --- reading ------------------------------------------------------------------

@tool(
    name='get_day',
    description=(
        'Everything already recorded for one day: survey answers, meals and '
        'macros against target, sleep, study, and which habits are due. Call '
        'this first, always. It is what tells you which questions not to ask.'
    ),
    parameters=_obj(
        {'date': {'type': ['string', 'null'], 'description': 'YYYY-MM-DD. Null means today.'}},
        ['date'],
    ),
)
def get_day(ctx, date=None):
    day = _date_or_today(ctx, date)
    conn, user_id = ctx.conn, ctx.user_id

    logged = conn.execute(
        'SELECT 1 FROM daily_log WHERE user_id = ? AND date = ?', (user_id, day)
    ).fetchone()

    meals = conn.execute(
        'SELECT food_entries.id, food_entries.meal, foods.name, food_entries.grams, '
        '       ROUND(foods.kcal_per_100g * food_entries.grams / 100.0) AS kcal '
        'FROM food_entries JOIN foods ON foods.id = food_entries.food_id '
        'WHERE food_entries.user_id = ? AND food_entries.date = ? '
        'ORDER BY food_entries.position',
        (user_id, day),
    ).fetchall()

    sleep = conn.execute(
        'SELECT bedtime, wake_time, duration_minutes, quality FROM sleep_entries '
        'WHERE user_id = ? AND date = ?',
        (user_id, day),
    ).fetchone()

    workouts = conn.execute(
        'SELECT id, name, total_sets, total_volume, duration_seconds FROM workout_sessions '
        'WHERE user_id = ? AND date = ?',
        (user_id, day),
    ).fetchall()

    study = conn.execute(
        'SELECT COALESCE(SUM(duration_minutes), 0) AS minutes, COUNT(*) AS sessions '
        'FROM learning_sessions WHERE user_id = ? AND date = ?',
        (user_id, day),
    ).fetchone()
    study_sessions = conn.execute(
        'SELECT learning_sessions.id, learning_sessions.duration_minutes, '
        '       COALESCE(learning_topics.name, learning_sessions.notes) AS topic '
        'FROM learning_sessions LEFT JOIN learning_topics '
        '  ON learning_topics.id = learning_sessions.topic_id '
        'WHERE learning_sessions.user_id = ? AND learning_sessions.date = ? '
        'ORDER BY learning_sessions.id',
        (user_id, day),
    ).fetchall()

    lifestyle = conn.execute(
        'SELECT water_ml, steps, mood FROM lifestyle_days WHERE user_id = ? AND date = ?',
        (user_id, day),
    ).fetchone()

    return {
        'date': day,
        'is_today': day == ctx.today,
        'checklist_submitted': bool(logged),
        'meals': [
            # entry_id is what propose_edit_food_entry and propose_delete take.
            {'entry_id': row['id'], 'meal': row['meal'], 'food': row['name'],
             'grams': row['grams'], 'kcal': row['kcal']}
            for row in meals
        ],
        'total_kcal': sum(row['kcal'] or 0 for row in meals),
        'sleep': dict(sleep) if sleep else None,
        'workouts': [dict(row) for row in workouts],
        'study_minutes': int(study['minutes'] or 0) if study else 0,
        'study_sessions': [dict(row) for row in study_sessions],
        'lifestyle': dict(lifestyle) if lifestyle else None,
        # Named so the model reads it as a to-do rather than a summary.
        'still_missing': [
            name for name, present in (
                ('food', bool(meals)),
                ('sleep', bool(sleep)),
                ('training', bool(workouts)),
                ('study', bool(study and study['sessions'])),
                ('daily check-in', bool(logged)),
            ) if not present
        ],
    }


@tool(
    name='search_foods',
    description=(
        'Find foods by name. Their inventory and saved dishes come first, then '
        'the catalogue; `origin` says which. Returns the id needed to log a '
        'meal, plus how the food is measured - grams, millilitres, whether it '
        'has a cup weight, and whether it is countable like an egg.'
    ),
    parameters=_obj(
        {'query': {'type': 'string', 'description': 'Part of a food name, e.g. "oat" or "chicken breast".'}},
        ['query'],
    ),
)
def search_foods(ctx, query):
    needle = (query or '').strip()
    if len(needle) < 2:
        raise ToolError('Give at least two characters to search for.')

    # What they keep and what they cook rank above the catalogue: "rice" for
    # someone with basmati in the cupboard means basmati, not rice cakes.
    rows = ctx.conn.execute(
        'SELECT foods.id, name, unit, kcal_per_100g, protein_per_100g, serving_name, '
        '       serving_grams, grams_per_cup, is_countable, source, '
        '       pantry_items.id IS NOT NULL AS in_inventory '
        'FROM foods LEFT JOIN pantry_items ON pantry_items.food_id = foods.id '
        '  AND pantry_items.user_id = ? AND pantry_items.hidden = 0 '
        'WHERE name LIKE ? AND (foods.user_id IS NULL OR foods.user_id = ?) '
        '  AND COALESCE(archived, 0) = 0 '
        "ORDER BY CASE WHEN source = 'recipe' OR pantry_items.id IS NOT NULL THEN 0 ELSE 1 END, "
        '  CASE WHEN name LIKE ? THEN 0 ELSE 1 END, LENGTH(name) '
        'LIMIT 12',
        (ctx.user_id, f'%{needle}%', ctx.user_id, f'{needle}%'),
    ).fetchall()

    return {
        'query': needle,
        'foods': [
            {
                'id': row['id'], 'name': row['name'],
                'origin': 'dish' if row['source'] == 'recipe'
                          else 'inventory' if row['in_inventory'] else 'library',
                'unit': row['unit'] or 'g',
                'kcal_per_100': row['kcal_per_100g'],
                'protein_per_100': row['protein_per_100g'],
                'serving': row['serving_name'],
                'serving_grams': row['serving_grams'],
                'grams_per_cup': row['grams_per_cup'],
                'countable': bool(row['is_countable']),
                'is_own_recipe': row['source'] == 'recipe',
            }
            for row in rows
        ],
    }


@tool(
    name='get_survey_questions',
    description=(
        'The daily check-in questions this person is asked, with their ids and '
        'answer types. Needed before answering the check-in.'
    ),
    parameters=_obj({}, []),
)
def get_survey_questions(ctx):
    import habits
    items = habits.load_survey(ctx.conn, ctx.user_id)
    return {
        'questions': [
            {
                'id': item.get('id'),
                'name': item.get('name'),
                'type': item.get('type'),
                'options': item.get('options') or None,
                'weight': item.get('weight'),
                'personal': not item.get('is_core', True),
            }
            for item in items
        ]
    }


# --- proposing ----------------------------------------------------------------
#
# Every handler below ends the same way: it validates, describes, and queues.
# None of them touch a table.

def _queue(ctx, action, summary):
    # Refused here, while the model can still tell the person why, rather than
    # queued and then failing at confirm. apply_action checks again because the
    # person can edit the date on the card, and a day can lock overnight.
    if action.get('date') and locks.is_locked(action['date'], ctx.today):
        raise ToolError(str(locks.EntryLocked(action['date'])))
    if action.get('type') in DATED_ACTIONS and action.get('date'):
        ensure_not_future(action['date'], ctx.today)
    ctx.queued.append({'type': action.pop('type'), 'summary': summary, **action})
    if action.get('confirm'):
        return {
            'queued': True,
            'summary': summary,
            'note': ('Not done yet. Deleting waits for the person to tap Confirm '
                     'on the card. Tell them it is ready to confirm.'),
        }
    return {
        'queued': True,
        'summary': summary,
        # Said plainly because the model will otherwise tell the person it is
        # done before the turn has finished, and something can still fail.
        'note': ('Not saved yet. The app applies it when this turn ends and shows '
                 'the person where it landed, so do not say it is saved.'),
    }


@tool(
    name='propose_meal',
    description=(
        'Queue a meal to be logged. Look up every food with search_foods first - '
        'never invent a food id. Amounts are in grams; convert from what the '
        'person said using the serving or cup weight the search returned, and '
        'say in your reply what you converted so they can correct you.'
    ),
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'meal': {'type': 'string', 'enum': ['breakfast', 'lunch', 'dinner', 'snack']},
            'items': {
                'type': 'array',
                'items': _obj(
                    {
                        'food_id': {'type': 'integer'},
                        'name': {'type': 'string', 'description': 'As it should read on the confirmation card.'},
                        'grams': {'type': 'number'},
                    },
                    ['food_id', 'name', 'grams'],
                ),
            },
        },
        ['date', 'meal', 'items'],
    ),
    writes=True,
)
def propose_meal(ctx, date=None, meal='snack', items=None):
    day = _date_or_today(ctx, date)
    items = items or []
    if not items:
        raise ToolError('A meal needs at least one item.')

    clean = []
    for item in items:
        grams = float(item.get('grams') or 0)
        if grams <= 0 or grams > 5000:
            raise ToolError(f'{item.get("name")}: {grams} g is not a plausible amount.')
        food = ctx.conn.execute(
            'SELECT id, name FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?) '
            '  AND COALESCE(archived, 0) = 0',
            (item.get('food_id'), ctx.user_id),
        ).fetchone()
        if not food:
            raise ToolError(
                f'No food with id {item.get("food_id")}. Use search_foods and take the id from it.'
            )
        clean.append({'food_id': food['id'], 'name': food['name'], 'grams': round(grams, 1)})

    summary = f'{meal.title()} on {day}: ' + ', '.join(
        f'{entry["name"]} {entry["grams"]:g} g' for entry in clean
    )
    return _queue(ctx, {'type': 'meal', 'date': day, 'meal': meal, 'items': clean}, summary)


@tool(
    name='propose_sleep',
    description=(
        'Queue last night\'s sleep. Give clock times when the person said them; '
        'the duration is worked out from those. The date is the morning they '
        'woke up on.'
    ),
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'bedtime': {'type': ['string', 'null'], 'description': 'HH:MM, 24-hour.'},
            'wake_time': {'type': ['string', 'null'], 'description': 'HH:MM, 24-hour.'},
            'duration_minutes': {'type': ['integer', 'null'], 'description': 'Only if no clock times are known.'},
            'quality': {'type': ['integer', 'null'], 'description': '1-5, if they said how they slept.'},
        },
        ['date', 'bedtime', 'wake_time', 'duration_minutes', 'quality'],
    ),
    writes=True,
)
def propose_sleep(ctx, date=None, bedtime=None, wake_time=None,
                  duration_minutes=None, quality=None):
    day = _date_or_today(ctx, date)
    if not duration_minutes and not (bedtime and wake_time):
        raise ToolError('Either a bedtime and wake time, or a duration in minutes.')
    if quality is not None and not 1 <= int(quality) <= 5:
        raise ToolError('Sleep quality is 1 to 5.')

    if bedtime and wake_time:
        told = f'{bedtime} to {wake_time}'
    else:
        told = f'{duration_minutes} minutes'

    return _queue(
        ctx,
        {'type': 'sleep', 'date': day, 'bedtime': bedtime, 'wake_time': wake_time,
         'duration_minutes': duration_minutes, 'quality': quality},
        f'Sleep on {day}: {told}' + (f', quality {quality}/5' if quality else ''),
    )


@tool(
    name='propose_lifestyle',
    description='Queue water, steps or mood for a day. Only include what was actually mentioned.',
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'water_ml': {'type': ['integer', 'null']},
            'steps': {'type': ['integer', 'null']},
            'mood': {'type': ['integer', 'null'], 'description': '1-5.'},
        },
        ['date', 'water_ml', 'steps', 'mood'],
    ),
    writes=True,
)
def propose_lifestyle(ctx, date=None, water_ml=None, steps=None, mood=None):
    day = _date_or_today(ctx, date)
    if water_ml is None and steps is None and mood is None:
        raise ToolError('Nothing to record - give water, steps or mood.')
    if mood is not None and not 1 <= int(mood) <= 5:
        raise ToolError('Mood is 1 to 5.')

    parts = []
    if water_ml is not None:
        parts.append(f'{water_ml} ml water')
    if steps is not None:
        parts.append(f'{steps:,} steps')
    if mood is not None:
        parts.append(f'mood {mood}/5')

    return _queue(
        ctx,
        {'type': 'lifestyle', 'date': day, 'water_ml': water_ml, 'steps': steps, 'mood': mood},
        f'{day}: ' + ', '.join(parts),
    )


@tool(
    name='propose_study',
    description=(
        'Queue a study session. Use get_day first to see whether one is already '
        'recorded, so the same hour is not logged twice.'
    ),
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'topic': {'type': 'string', 'description': 'What they studied, in their words.'},
            'duration_minutes': {'type': 'integer'},
        },
        ['date', 'topic', 'duration_minutes'],
    ),
    writes=True,
)
def propose_study(ctx, date=None, topic='', duration_minutes=0):
    day = _date_or_today(ctx, date)
    minutes = int(duration_minutes or 0)
    if not 1 <= minutes <= 24 * 60:
        raise ToolError(f'{minutes} minutes is not a plausible study session.')
    if not (topic or '').strip():
        raise ToolError('Say what was studied.')

    return _queue(
        ctx,
        {'type': 'study', 'date': day, 'topic': topic.strip(), 'duration_minutes': minutes},
        f'Study on {day}: {topic.strip()}, {minutes} min',
    )


# `propose_checkin` is deliberately absent.
#
# Answering the daily check-in has to go through the same path the Today page
# uses - `record_checklist_day()` in app.py, which writes the activity row, the
# daily_log row, and runs `score_checklist_day()`. A second implementation here
# would be exactly the drift that function exists to prevent, so the guided
# check-in calls it, through the `record_checklist` this context is handed.

# --- applying -----------------------------------------------------------------

def apply_action(ctx, action, recompute=None):
    """Execute one confirmed action. Called only from the proposal apply path.

    Returns a short description of what happened, which is stored on the
    proposal - a half-applied change-set has to be legible afterwards.
    """
    kind = action.get('type')
    handler = _APPLIERS.get(kind)
    if handler is None:
        raise ToolError(f'Unknown action type "{kind}".')
    # The action that reaches here may be the person's edited copy of what was
    # proposed (store._reconcile keeps its type, not its values), so nothing in
    # it is trusted because the model once produced it. A logged entry needs a
    # real date: blanking the date used to skip the lock check below.
    if kind in DATED_ACTIONS and not _is_iso_date(action.get('date')):
        raise ToolError('That change needs a date as YYYY-MM-DD.')
    if action.get('date'):
        locks.ensure_editable(action['date'])
    if kind in DATED_ACTIONS:
        ensure_not_future(action['date'], ctx.today)
    return handler(ctx, action, recompute)


#: Actions that write a log entry for the day in their `date`.
DATED_ACTIONS = frozenset({'meal', 'photo_meal', 'sleep', 'lifestyle', 'study', 'checkin', 'workout'})


def _is_iso_date(value):
    try:
        return _date.fromisoformat(str(value)).isoformat() == str(value)
    except (TypeError, ValueError):
        return False


def _own_food(ctx, food_id):
    """The food if it is in the library or this person's own, else ToolError."""
    food = ctx.conn.execute(
        'SELECT id FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
        (food_id, ctx.user_id),
    ).fetchone()
    if food is None:
        raise ToolError(f'No food with id {food_id}.')
    return food['id']


def _apply_meal(ctx, action, recompute):
    day, meal = action['date'], action.get('meal', 'snack')
    position = ctx.conn.execute(
        'SELECT COALESCE(MAX(position), 0) AS top FROM food_entries '
        'WHERE user_id = ? AND date = ? AND meal = ?',
        (ctx.user_id, day, meal),
    ).fetchone()['top']

    created = []
    for item in action['items']:
        position += 1
        cursor = ctx.conn.execute(
            'INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (ctx.user_id, day, meal, _own_food(ctx, item['food_id']), float(item['grams']), position),
        )
        created.append(cursor.lastrowid)
    ctx.conn.commit()
    ctx.effect = {'created': {'food_entries': created}}
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Logged {len(action["items"])} item(s) to {meal} on {day}.'


def _apply_sleep(ctx, action, recompute):
    day = action['date']
    duration = action.get('duration_minutes')
    if not duration and action.get('bedtime') and action.get('wake_time'):
        from nutrition_api import _duration_from_clock
        duration = _duration_from_clock(action['bedtime'], action['wake_time'])

    before = _rows(ctx, 'sleep_entries', 'user_id = ? AND date = ?', (ctx.user_id, day))
    ctx.conn.execute('DELETE FROM sleep_entries WHERE user_id = ? AND date = ?', (ctx.user_id, day))
    cursor = ctx.conn.execute(
        'INSERT INTO sleep_entries (user_id, date, bedtime, wake_time, '
        'duration_minutes, quality) VALUES (?, ?, ?, ?, ?, ?)',
        (ctx.user_id, day, action.get('bedtime'), action.get('wake_time'),
         duration, action.get('quality')),
    )
    ctx.conn.commit()
    # Replaced, not edited: undo deletes the new row and puts the old one back.
    ctx.effect = {'created': {'sleep_entries': [cursor.lastrowid]},
                  'before': {'sleep_entries': before} if before else {}}
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Logged {duration} minutes of sleep on {day}.'


def _apply_lifestyle(ctx, action, recompute):
    day = action['date']
    existing = ctx.conn.execute(
        'SELECT water_ml, steps, mood FROM lifestyle_days WHERE user_id = ? AND date = ?',
        (ctx.user_id, day),
    ).fetchone()

    # Merge rather than replace: a conversation about water should not blank out
    # the step count somebody entered by hand this morning.
    def pick(key):
        supplied = action.get(key)
        if supplied is not None:
            return supplied
        return existing[key] if existing else None

    values = (pick('water_ml'), pick('steps'), pick('mood'))
    before = _rows(ctx, 'lifestyle_days', 'user_id = ? AND date = ?', (ctx.user_id, day))
    if existing:
        ctx.conn.execute(
            'UPDATE lifestyle_days SET water_ml = ?, steps = ?, mood = ? '
            'WHERE user_id = ? AND date = ?',
            (*values, ctx.user_id, day),
        )
    else:
        ctx.conn.execute(
            'INSERT INTO lifestyle_days (user_id, date, water_ml, steps, mood) '
            'VALUES (?, ?, ?, ?, ?)',
            (ctx.user_id, day, *values),
        )
    ctx.conn.commit()
    if before:
        ctx.effect = {'before': {'lifestyle_days': before}}
    else:
        new_id = ctx.conn.execute(
            'SELECT id FROM lifestyle_days WHERE user_id = ? AND date = ?', (ctx.user_id, day),
        ).fetchone()['id']
        ctx.effect = {'created': {'lifestyle_days': [new_id]}}
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Updated lifestyle for {day}.'


def _apply_study(ctx, action, recompute):
    """A study session, filed under its topic when one is known.

    Card-logged sessions carry the topic id, the focus rating and, when the
    session was a study-plan item, that item - which is ticked off here, with
    its previous state kept so undo can untick it.
    """
    day = action['date']
    topic_id = action.get('topic_id')
    if topic_id and not ctx.conn.execute('SELECT 1 FROM learning_topics WHERE id = ? AND user_id = ?',
                                         (topic_id, ctx.user_id)).fetchone():
        topic_id = None
    if topic_id is None and action.get('topic'):
        # A typed topic that names one they already study is filed under it,
        # so it counts towards that topic's time and any plan using it.
        row = ctx.conn.execute(
            "SELECT id FROM learning_topics WHERE user_id = ? AND archived = 0 AND LOWER(name) = LOWER(?)",
            (ctx.user_id, action['topic'].strip())).fetchone()
        topic_id = row['id'] if row else None
    focus = action.get('focus_rating')
    focus = int(focus) if focus and 1 <= int(focus) <= 5 else None
    cursor = ctx.conn.execute(
        'INSERT INTO learning_sessions (user_id, date, topic_id, duration_minutes, focus_rating, notes) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (ctx.user_id, day, topic_id, int(action['duration_minutes']), focus,
         None if topic_id else action.get('topic')),
    )
    effect = {'created': {'learning_sessions': [cursor.lastrowid]}}
    item = None
    if action.get('plan_item_id'):
        item = ctx.conn.execute('SELECT * FROM study_plan_items WHERE id = ? AND user_id = ?',
                                (action['plan_item_id'], ctx.user_id)).fetchone()
        if item is not None and item['done_at'] is None:
            effect['before'] = {'study_plan_items': [dict(item)]}
            ctx.conn.execute('UPDATE study_plan_items SET done_at = CURRENT_TIMESTAMP WHERE id = ?',
                             (item['id'],))
    ctx.conn.commit()
    ctx.effect = effect
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Logged {action["duration_minutes"]} minutes of study on {day}.'


_APPLIERS = {
    'meal': _apply_meal,
    'sleep': _apply_sleep,
    'lifestyle': _apply_lifestyle,
    'study': _apply_study,
}


# --- the guided check-in -------------------------------------------------------

@tool(
    name='get_checkin_plan',
    description=(
        'What is worth asking about today, in order, with the reason each one '
        'ranks where it does. The order comes from the scoring engine: a topic '
        'near the top is one whose attribute is currently capped because nothing '
        'has evidenced it. Use this to run a check-in. Anything marked recorded '
        'must not be asked about.'
    ),
    parameters=_obj({'date': {'type': ['string', 'null']}}, ['date']),
)
def get_checkin_plan(ctx, date=None):
    import habits

    from . import checkin

    day = _date_or_today(ctx, date)
    items = habits.load_survey(ctx.conn, ctx.user_id)

    # Answers are stored by name; the plan and the model both work in ids.
    answered_names = set(_existing_responses(ctx.conn, ctx.user_id, day))
    answered = {
        item.get('id') for item in items if item.get('name') in answered_names
    }

    return checkin.plan(ctx.conn, ctx.user_id, day, survey_items=items, answered=answered)


@tool(
    name='propose_checkin',
    description=(
        'Queue answers to the daily check-in. Take the question ids from '
        'get_checkin_plan. Answer only what the person actually told you - an '
        'unanswered question is honest, and a guessed one silently becomes part '
        'of their score.'
    ),
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'answers': {
                'type': 'array',
                'items': _obj(
                    {
                        'question_id': {'type': 'string'},
                        'question': {'type': 'string',
                                     'description': 'The wording, for the card.'},
                        'value': {'type': 'string',
                                  'description': 'yes or no for yes-no questions, '
                                                 'otherwise the answer as text.'},
                    },
                    ['question_id', 'question', 'value'],
                ),
            },
        },
        ['date', 'answers'],
    ),
    writes=True,
)
def propose_checkin(ctx, date=None, answers=None):
    import habits

    day = _date_or_today(ctx, date)
    answers = answers or []
    if not answers:
        raise ToolError('No answers given.')

    known = {item.get('id') for item in habits.load_survey(ctx.conn, ctx.user_id)}
    unknown = [a.get('question_id') for a in answers if a.get('question_id') not in known]
    if unknown:
        raise ToolError(
            f'Not questions this person is asked: {", ".join(map(str, unknown))}. '
            'Call get_checkin_plan and use the ids from it.'
        )

    shown = ', '.join(f'{a["question"]}: {a["value"]}' for a in answers[:3])
    if len(answers) > 3:
        shown += f' (+{len(answers) - 3} more)'

    return _queue(
        ctx,
        {'type': 'checkin', 'date': day, 'answers': answers},
        f'Check-in for {day} - {shown}',
    )


# --- training ------------------------------------------------------------------

@tool(
    name='search_exercises',
    description=(
        'Find exercises by name or muscle. Returns the id needed to propose a '
        'workout, and whether the movement is strength, cardio or mobility - '
        'which decides whether its sets take a weight or a duration.'
    ),
    parameters=_obj(
        {'query': {'type': 'string',
                   'description': 'Part of an exercise name, or a muscle like "chest".'}},
        ['query'],
    ),
)
def search_exercises(ctx, query):
    needle = (query or '').strip()
    if len(needle) < 2:
        raise ToolError('Give at least two characters to search for.')

    rows = ctx.conn.execute(
        'SELECT id, name, primary_muscle, category, equipment FROM exercises '
        'WHERE (name LIKE ? OR primary_muscle LIKE ?) '
        '  AND (user_id IS NULL OR user_id = ?) AND COALESCE(archived, 0) = 0 '
        'ORDER BY CASE WHEN name LIKE ? THEN 0 ELSE 1 END, LENGTH(name) LIMIT 12',
        (f'%{needle}%', f'%{needle}%', ctx.user_id, f'{needle}%'),
    ).fetchall()

    return {
        'query': needle,
        'exercises': [
            {'id': row['id'], 'name': row['name'], 'muscle': row['primary_muscle'],
             'category': row['category'], 'equipment': row['equipment']}
            for row in rows
        ],
    }


@tool(
    name='propose_workout',
    description=(
        'Queue a training session. Look every movement up with search_exercises '
        'first. Every set carries its own reps, weight and unit - do not average '
        'them or assume the same load across exercises. Say the unit the person '
        'said: "three sets of ten at sixty" in a gym that talks in pounds is '
        'weight 60, weight_unit lb. Cardio and mobility take duration_minutes '
        'instead of a weight.'
    ),
    parameters=_obj(
        {
            'date': {'type': ['string', 'null']},
            'name': {'type': ['string', 'null'],
                     'description': 'What to call the session, e.g. "Upper body".'},
            'exercises': {
                'type': 'array',
                'items': _obj(
                    {
                        'exercise_id': {'type': 'integer'},
                        'name': {'type': 'string'},
                        'sets': {
                            'type': 'array',
                            'items': _obj(
                                {
                                    'reps': {'type': ['integer', 'null']},
                                    'weight': {'type': ['number', 'null']},
                                    'weight_unit': {'type': ['string', 'null'],
                                                    'enum': ['kg', 'lb', None]},
                                    'duration_minutes': {'type': ['number', 'null']},
                                },
                                ['reps', 'weight', 'weight_unit', 'duration_minutes'],
                            ),
                        },
                    },
                    ['exercise_id', 'name', 'sets'],
                ),
            },
        },
        ['date', 'name', 'exercises'],
    ),
    writes=True,
)
def propose_workout(ctx, date=None, name=None, exercises=None):
    day = _date_or_today(ctx, date)
    exercises = exercises or []
    if not exercises:
        raise ToolError('A session needs at least one exercise.')

    clean, total_sets = [], 0
    for entry in exercises:
        found = ctx.conn.execute(
            'SELECT id, name FROM exercises WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
            (entry.get('exercise_id'), ctx.user_id),
        ).fetchone()
        if not found:
            raise ToolError(
                f'No exercise with id {entry.get("exercise_id")}. Use search_exercises.'
            )

        sets = entry.get('sets') or []
        if not sets:
            raise ToolError(f'{found["name"]}: no sets given.')

        for one in sets:
            reps = one.get('reps')
            if reps is not None and not 0 < int(reps) <= 200:
                raise ToolError(f'{found["name"]}: {reps} reps is not plausible.')
            # Accepts the older `weight_kg` too, so a proposal queued before this
            # change still applies rather than 400ing on somebody's Save button.
            weight = one.get('weight', one.get('weight_kg'))
            unit = (one.get('weight_unit') or 'kg').lower()
            if unit not in ('kg', 'lb', 'lbs'):
                raise ToolError(f'{found["name"]}: "{unit}" is not kg or lb.')
            # Checked in kilograms whatever was typed, so the ceiling means the
            # same thing in both units - 600 lb would sail past a 600 kg test.
            if weight is not None and not 0 <= to_kg(float(weight), unit) <= 600:
                raise ToolError(f'{found["name"]}: {weight} {unit} is not plausible.')

        total_sets += len(sets)
        clean.append({'exercise_id': found['id'], 'name': found['name'], 'sets': sets})

    described = ', '.join(f'{entry["name"]} x{len(entry["sets"])}' for entry in clean)
    return _queue(
        ctx,
        {'type': 'workout', 'date': day, 'name': name or 'Session', 'exercises': clean},
        f'Training on {day} - {described} ({total_sets} sets)',
    )


def _apply_checkin(ctx, action, recompute):
    """Answers merged into what is already there, then scored by app.py.

    Two things this deliberately does not do.

    It does not replace the response set: sending only what the assistant heard
    would erase answers typed on the Today page an hour ago.

    And it does not score the day itself. `record_checklist_day` is injected, so
    a day answered by talking goes through exactly the code a day answered by
    tapping goes through - the activity row, the audit trail, the scoring, all of
    it. A second implementation here is the drift that function's docstring warns
    about, and it would show up weeks later as a streak wrong by a day.
    """
    if ctx.record_checklist is None:
        raise ToolError('The check-in writer is not wired up on this instance.')

    import habits

    day = action['date']
    responses = _existing_responses(ctx.conn, ctx.user_id, day)

    # The model works in ids because they are unambiguous; storage works in
    # names because that is what the scoring path takes. Translated here rather
    # than at either end, so neither has to know about the other's convention.
    names = {item.get('id'): item.get('name')
             for item in habits.load_survey(ctx.conn, ctx.user_id)}

    for answer in action['answers']:
        name = names.get(answer['question_id'])
        if name:
            responses[name] = answer['value']

    completion, _badges = ctx.record_checklist(
        ctx.conn, ctx.user_id, ctx.username, day, responses, source='assistant',
    )
    return f'Answered {len(action["answers"])} question(s) for {day} - {completion}% complete.'


def _apply_workout(ctx, action, recompute):
    day = action['date']
    cursor = ctx.conn.cursor()
    cursor.execute(
        'INSERT INTO workout_sessions (user_id, date, name) VALUES (?, ?, ?)',
        (ctx.user_id, day, action.get('name') or 'Session'),
    )
    session_id = cursor.lastrowid

    position = 0
    for entry in action['exercises']:
        if not ctx.conn.execute('SELECT 1 FROM exercises WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
                                (entry['exercise_id'], ctx.user_id)).fetchone():
            raise ToolError(f'No exercise with id {entry["exercise_id"]}.')
        for one in entry['sets']:
            position += 1
            duration = one.get('duration_minutes')
            ctx.conn.execute(
                'INSERT INTO exercise_sets (session_id, exercise_id, position, weight, '
                'weight_unit, reps, duration_seconds) VALUES (?, ?, ?, ?, ?, ?, ?)',
                (session_id, entry['exercise_id'], position,
                 one.get('weight', one.get('weight_kg')),
                 # Stored as entered, never converted on the way in. Someone who
                 # switches gyms must not have last year's log reinterpreted -
                 # which is what the column was added for. Conversion happens on
                 # read, in scoring/units.py.
                 (one.get('weight_unit') or 'kg').lower().replace('lbs', 'lb'),
                 one.get('reps'),
                 int(float(duration) * 60) if duration else None),
            )

    # The same totals the Training workspace keeps, by the same rule: warm-ups
    # excluded, volume as weight times reps.
    totals = ctx.conn.execute(
        'SELECT COUNT(*) AS n, ' + VOLUME_KG_SQL + ' AS volume '
        'FROM exercise_sets WHERE session_id = ? AND is_warmup = 0',
        (session_id,),
    ).fetchone()
    ctx.conn.execute(
        'UPDATE workout_sessions SET total_sets = ?, total_volume = ? WHERE id = ?',
        (totals['n'], totals['volume'], session_id),
    )
    ctx.conn.commit()
    # The sets go with their session: undo deletes exercise_sets by session_id.
    ctx.effect = {'created': {'workout_sessions': [session_id]}}
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Logged {totals["n"]} sets on {day}.'


_APPLIERS['checkin'] = _apply_checkin
_APPLIERS['workout'] = _apply_workout


# --- goals and tasks -----------------------------------------------------------
#
# Deliberately outside the weighted plan. Goals and tasks feed no attribute -
# `init_goals` takes no recompute function, because a goal is an intention rather
# than evidence - so ranking them alongside sleep and training would be inventing
# an analytical weight the engine does not give them.
#
# They are a closing follow-up instead, which is also how they were asked for:
# "followup with the user on their learning goals and any pending tasks".

@tool(
    name='get_open_work',
    description=(
        'Open goals and outstanding tasks. Use this at the end of a check-in to '
        'follow up on what someone said they would do. These do not affect any '
        'score - they are commitments, not evidence - so ask about them last and '
        'briefly.'
    ),
    parameters=_obj({}, []),
)
def get_open_work(ctx):
    today = ctx.today

    goals = ctx.conn.execute(
        'SELECT id, title, metric_name, target_value, current_value, target_date '
        "FROM goals WHERE user_id = ? AND status = 'active' AND COALESCE(archived, 0) = 0 "
        'ORDER BY target_date IS NULL, target_date LIMIT 8',
        (ctx.user_id,),
    ).fetchall()

    tasks = ctx.conn.execute(
        'SELECT tasks.id, tasks.title, tasks.due_date, tasks.priority, goals.title AS goal '
        'FROM tasks LEFT JOIN goals ON goals.id = tasks.goal_id '
        'WHERE tasks.user_id = ? AND tasks.completed_on IS NULL '
        '  AND COALESCE(tasks.archived, 0) = 0 '
        'ORDER BY tasks.due_date IS NULL, tasks.due_date, tasks.priority, tasks.position '
        'LIMIT 12',
        (ctx.user_id,),
    ).fetchall()

    return {
        'goals': [
            {
                'id': row['id'], 'title': row['title'],
                'metric': row['metric_name'],
                'progress': (
                    f'{row["current_value"] or 0:g} of {row["target_value"]:g}'
                    if row['target_value'] else None
                ),
                'target_date': row['target_date'],
            }
            for row in goals
        ],
        'tasks': [
            {
                'id': row['id'], 'title': row['title'],
                'due': row['due_date'],
                # Flagged rather than left for the model to work out from dates,
                # so "anything overdue?" is one field instead of arithmetic.
                'overdue': bool(row['due_date'] and row['due_date'] < today),
                'goal': row['goal'],
            }
            for row in tasks
        ],
    }


@tool(
    name='propose_tasks_done',
    description=(
        'Queue one or more tasks as finished. Take the ids from get_open_work - '
        'never guess one. Only mark what they actually said they did.'
    ),
    parameters=_obj(
        {
            'tasks': {
                'type': 'array',
                'items': _obj(
                    {
                        'task_id': {'type': 'integer'},
                        'title': {'type': 'string', 'description': 'For the confirmation card.'},
                    },
                    ['task_id', 'title'],
                ),
            },
        },
        ['tasks'],
    ),
    writes=True,
)
def propose_tasks_done(ctx, tasks=None):
    tasks = tasks or []
    if not tasks:
        raise ToolError('No tasks given.')

    clean = []
    for entry in tasks:
        row = ctx.conn.execute(
            'SELECT id, title FROM tasks WHERE id = ? AND user_id = ? '
            'AND completed_on IS NULL',
            (entry.get('task_id'), ctx.user_id),
        ).fetchone()
        if not row:
            raise ToolError(
                f'No open task with id {entry.get("task_id")}. Call get_open_work.'
            )
        clean.append({'task_id': row['id'], 'title': row['title']})

    listed = ', '.join(entry['title'] for entry in clean)
    return _queue(
        ctx,
        {'type': 'tasks_done', 'date': ctx.today, 'tasks': clean},
        f'Mark done: {listed}',
    )


@tool(
    name='propose_goal_progress',
    description=(
        'Queue an update to where a goal has got to. Only for goals with a '
        'metric, and only when they told you a number. The value is the new '
        'total, not the amount added.'
    ),
    parameters=_obj(
        {
            'goal_id': {'type': 'integer'},
            'title': {'type': 'string', 'description': 'For the confirmation card.'},
            'current_value': {'type': 'number', 'description': 'The new total.'},
        },
        ['goal_id', 'title', 'current_value'],
    ),
    writes=True,
)
def propose_goal_progress(ctx, goal_id=None, title='', current_value=None):
    row = ctx.conn.execute(
        'SELECT id, title, metric_name, target_value FROM goals '
        "WHERE id = ? AND user_id = ? AND status = 'active'",
        (goal_id, ctx.user_id),
    ).fetchone()
    if not row:
        raise ToolError(f'No active goal with id {goal_id}. Call get_open_work.')
    if not row['metric_name']:
        raise ToolError(
            f'"{row["title"]}" has no metric to update - it is not measured by a number.'
        )
    if current_value is None or float(current_value) < 0:
        raise ToolError('Give the new total as a number.')

    target = f' of {row["target_value"]:g}' if row['target_value'] else ''
    return _queue(
        ctx,
        {'type': 'goal_progress', 'date': ctx.today, 'goal_id': row['id'],
         'title': row['title'], 'current_value': float(current_value)},
        f'{row["title"]}: {float(current_value):g}{target} {row["metric_name"]}',
    )


def _apply_tasks_done(ctx, action, recompute):
    """No recompute call, and that is not an omission.

    Goals and tasks feed no attribute - `init_goals` is registered without one,
    because a goal is an intention rather than evidence. Rescoring here would
    move nothing and imply otherwise.
    """
    done = ctx.today
    ids = [entry['task_id'] for entry in action['tasks']]
    marks = ','.join('?' for _ in ids) or 'NULL'
    before = _rows(ctx, 'tasks', f'user_id = ? AND completed_on IS NULL AND id IN ({marks})',
                   (ctx.user_id, *ids))
    for entry in action['tasks']:
        ctx.conn.execute(
            'UPDATE tasks SET completed_on = ? WHERE id = ? AND user_id = ? '
            'AND completed_on IS NULL',
            (done, entry['task_id'], ctx.user_id),
        )
    ctx.conn.commit()
    ctx.effect = {'before': {'tasks': before}}
    return f'Marked {len(action["tasks"])} task(s) done.'


def _apply_goal_progress(ctx, action, recompute):
    before = _rows(ctx, 'goals', 'id = ? AND user_id = ?', (action['goal_id'], ctx.user_id))
    ctx.conn.execute(
        'UPDATE goals SET current_value = ? WHERE id = ? AND user_id = ?',
        (float(action['current_value']), action['goal_id'], ctx.user_id),
    )
    ctx.conn.commit()
    ctx.effect = {'before': {'goals': before}}
    return f'{action["title"]} is now at {float(action["current_value"]):g}.'


_APPLIERS['tasks_done'] = _apply_tasks_done
_APPLIERS['goal_progress'] = _apply_goal_progress


# --- corrections and deletions --------------------------------------------------
#
# Everything the assistant writes can be changed afterwards by asking it, which
# is the other half of applying without a Save button: "make the oats 60 g"
# has to be a sentence, not a trip to the Nutrition page.
#
# Edits apply like any other action. Deletions do not: a delete is queued with
# `confirm`, and the chat endpoint holds it for one tap. A wrong edit is visible
# on the page the person is taken to; a wrong delete leaves nothing to see.

@tool(
    name='get_recent_actions',
    description=(
        'What you (the assistant) changed for this person recently, newest first, '
        'with the row ids each change created. Use it to resolve "that", "the '
        'oats you just added" or "undo the last one" before editing or deleting.'
    ),
    parameters=_obj(
        {'limit': {'type': ['integer', 'null'], 'description': 'Default 8, at most 20.'}},
        ['limit'],
    ),
)
def get_recent_actions(ctx, limit=None):
    from . import actions
    count = max(1, min(int(limit or 8), 20))
    return {'actions': [
        {key: item[key] for key in ('id', 'type', 'summary', 'date', 'status', 'entities')}
        for item in actions.recent(ctx.conn, ctx.user_id, count)
    ]}


@tool(
    name='propose_edit_food_entry',
    description=(
        'Correct one logged food: its amount, which meal it was, or swap the food. '
        'Take entry_id from get_day (meals[].entry_id) or get_recent_actions. '
        'Pass null for anything that stays the same.'
    ),
    parameters=_obj(
        {
            'entry_id': {'type': 'integer'},
            'grams': {'type': ['number', 'null']},
            'meal': {'type': ['string', 'null'], 'enum': ['breakfast', 'lunch', 'dinner', 'snack', None]},
            'food_id': {'type': ['integer', 'null'], 'description': 'From search_foods, only to swap the food.'},
        },
        ['entry_id', 'grams', 'meal', 'food_id'],
    ),
    writes=True,
)
def propose_edit_food_entry(ctx, entry_id=None, grams=None, meal=None, food_id=None):
    row = ctx.conn.execute(
        'SELECT food_entries.*, foods.name FROM food_entries JOIN foods ON foods.id = food_entries.food_id '
        'WHERE food_entries.id = ? AND food_entries.user_id = ?',
        (entry_id, ctx.user_id),
    ).fetchone()
    if row is None:
        raise ToolError(f'No logged food with id {entry_id}. Call get_day for the ids.')
    if grams is None and meal is None and food_id is None:
        raise ToolError('Nothing to change.')
    if grams is not None and not 0 < float(grams) <= 5000:
        raise ToolError(f'{grams} g is not a plausible amount.')

    name = row['name']
    if food_id is not None:
        food = ctx.conn.execute(
            'SELECT id, name FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?) '
            'AND COALESCE(archived, 0) = 0', (food_id, ctx.user_id),
        ).fetchone()
        if food is None:
            raise ToolError(f'No food with id {food_id}. Use search_foods.')
        name = food['name']

    changes = []
    if food_id is not None:
        changes.append(f'{row["name"]} → {name}')
    if grams is not None:
        changes.append(f'{row["grams"]:g} g → {float(grams):g} g')
    if meal is not None and meal != row['meal']:
        changes.append(f'{row["meal"]} → {meal}')
    return _queue(
        ctx,
        {'type': 'edit_food_entry', 'date': row['date'], 'entry_id': row['id'],
         'grams': None if grams is None else round(float(grams), 1),
         'meal': meal, 'food_id': food_id},
        f'{name} on {row["date"]}: ' + (', '.join(changes) or 'unchanged'),
    )


@tool(
    name='propose_edit_study_session',
    description=(
        'Correct one study session: its length or what it was about. Take '
        'session_id from get_day (study_sessions[].id) or get_recent_actions.'
    ),
    parameters=_obj(
        {
            'session_id': {'type': 'integer'},
            'duration_minutes': {'type': ['integer', 'null']},
            'topic': {'type': ['string', 'null']},
        },
        ['session_id', 'duration_minutes', 'topic'],
    ),
    writes=True,
)
def propose_edit_study_session(ctx, session_id=None, duration_minutes=None, topic=None):
    row = ctx.conn.execute(
        'SELECT * FROM learning_sessions WHERE id = ? AND user_id = ?', (session_id, ctx.user_id),
    ).fetchone()
    if row is None:
        raise ToolError(f'No study session with id {session_id}.')
    if duration_minutes is None and not (topic or '').strip():
        raise ToolError('Nothing to change.')
    if duration_minutes is not None and not 1 <= int(duration_minutes) <= 24 * 60:
        raise ToolError(f'{duration_minutes} minutes is not a plausible study session.')
    parts = []
    if duration_minutes is not None:
        parts.append(f'{row["duration_minutes"]} → {int(duration_minutes)} min')
    if (topic or '').strip():
        parts.append(f'about {topic.strip()}')
    return _queue(
        ctx,
        {'type': 'edit_study_session', 'date': row['date'], 'session_id': row['id'],
         'duration_minutes': None if duration_minutes is None else int(duration_minutes),
         'topic': (topic or '').strip() or None},
        f'Study on {row["date"]}: ' + ', '.join(parts),
    )


#: What propose_delete can remove, and the table each lives in.
DELETABLE = {
    'food_entry': 'food_entries',
    'workout': 'workout_sessions',
    'study_session': 'learning_sessions',
    'sleep': 'sleep_entries',
}


@tool(
    name='propose_delete',
    description=(
        'Remove one logged item. This is the only change that waits for the person '
        'to tap Confirm, so tell them it is ready to confirm rather than done. Ids '
        'come from get_day or get_recent_actions. To take back something you just '
        'did, prefer this over guessing a correction.'
    ),
    parameters=_obj(
        {
            'kind': {'type': 'string', 'enum': sorted(DELETABLE)},
            'id': {'type': 'integer'},
        },
        ['kind', 'id'],
    ),
    writes=True,
)
def propose_delete(ctx, kind=None, id=None):  # noqa: A002 - the schema's name
    table = DELETABLE.get(kind)
    if table is None:
        raise ToolError(f'Cannot delete a "{kind}".')
    row = ctx.conn.execute(
        f'SELECT * FROM {table} WHERE id = ? AND user_id = ?', (id, ctx.user_id),
    ).fetchone()
    if row is None:
        raise ToolError(f'No {kind.replace("_", " ")} with id {id}.')

    if kind == 'food_entry':
        food = ctx.conn.execute('SELECT name FROM foods WHERE id = ?', (row['food_id'],)).fetchone()
        what = f'{food["name"] if food else "food"} {row["grams"]:g} g from {row["meal"]}'
    elif kind == 'workout':
        what = f'the "{row["name"] or "Session"}" workout'
    elif kind == 'study_session':
        what = f'{row["duration_minutes"]} min of study'
    else:
        what = f'sleep ({row["duration_minutes"]} min)'
    return _queue(
        ctx,
        {'type': 'delete', 'entity': kind, 'id': row['id'], 'date': row['date'], 'confirm': True},
        f'Delete {what} on {row["date"]}',
    )


def _apply_edit_food_entry(ctx, action, recompute):
    from . import actions
    before = _rows(ctx, 'food_entries', 'id = ? AND user_id = ?', (action['entry_id'], ctx.user_id))
    if not before:
        raise ToolError('That food entry no longer exists.')
    row = before[0]
    # The entry's own date, not the action's: the action's is editable.
    locks.ensure_editable(row['date'])
    food_id = _own_food(ctx, action['food_id']) if action.get('food_id') else row['food_id']
    ctx.conn.execute(
        'UPDATE food_entries SET grams = ?, meal = ?, food_id = ? WHERE id = ?',
        (float(action['grams']) if action.get('grams') is not None else row['grams'],
         action.get('meal') or row['meal'], food_id, row['id']),
    )
    ctx.conn.commit()
    actions.note_change(ctx.conn, ctx.user_id, 'food_entries', row['id'], 'assistant')
    ctx.effect = {'before': {'food_entries': before}, 'dates': [row['date']]}
    if recompute:
        recompute(ctx.conn, ctx.user_id, row['date'])
    return f'Updated a food on {row["date"]}.'


def _apply_edit_study_session(ctx, action, recompute):
    from . import actions
    before = _rows(ctx, 'learning_sessions', 'id = ? AND user_id = ?',
                   (action['session_id'], ctx.user_id))
    if not before:
        raise ToolError('That study session no longer exists.')
    row = before[0]
    locks.ensure_editable(row['date'])
    ctx.conn.execute(
        'UPDATE learning_sessions SET duration_minutes = ?, notes = ? WHERE id = ?',
        (int(action['duration_minutes']) if action.get('duration_minutes') else row['duration_minutes'],
         action.get('topic') or row['notes'], row['id']),
    )
    ctx.conn.commit()
    actions.note_change(ctx.conn, ctx.user_id, 'learning_sessions', row['id'], 'assistant')
    ctx.effect = {'before': {'learning_sessions': before}, 'dates': [row['date']]}
    if recompute:
        recompute(ctx.conn, ctx.user_id, row['date'])
    return f'Updated a study session on {row["date"]}.'


def _apply_delete(ctx, action, recompute):
    from . import actions
    table = DELETABLE.get(action.get('entity'))
    if table is None:
        raise ToolError('Unknown thing to delete.')
    rows = _rows(ctx, table, 'id = ? AND user_id = ?', (action['id'], ctx.user_id))
    if not rows:
        raise ToolError('That was already gone.')
    locks.ensure_editable(rows[0]['date'])
    before = {table: rows}
    if table == 'workout_sessions':
        before['exercise_sets'] = [dict(row) for row in ctx.conn.execute(
            'SELECT * FROM exercise_sets WHERE session_id = ?', (action['id'],)).fetchall()]
        ctx.conn.execute('DELETE FROM exercise_sets WHERE session_id = ?', (action['id'],))
    ctx.conn.execute(f'DELETE FROM {table} WHERE id = ?', (action['id'],))
    ctx.conn.commit()
    actions.note_change(ctx.conn, ctx.user_id, table, action['id'], 'assistant')
    day = rows[0]['date']
    # All `before`, nothing created: undo re-inserts the rows with their ids.
    ctx.effect = {'before': before, 'deleted': list(before), 'dates': [day]}
    if recompute:
        recompute(ctx.conn, ctx.user_id, day)
    return f'Deleted {action.get("entity", "item").replace("_", " ")} on {day}.'


_APPLIERS['edit_food_entry'] = _apply_edit_food_entry
_APPLIERS['edit_study_session'] = _apply_edit_study_session
_APPLIERS['delete'] = _apply_delete


# --- cards -----------------------------------------------------------------------
#
# The model chooses when a question is better answered by tapping than typing,
# and which kind of card fits. It only supplies content: the kinds and field
# types are a closed list the panel knows how to draw, so a card can never be
# anything but a form. Whatever the person picks comes back as an ordinary
# message, through the same tools as a typed answer.

CARD_TOPICS = ['nutrition', 'training', 'sleep', 'lifestyle', 'learning', 'goals', 'general']


@tool(
    name='present_card',
    description=(
        'Show the person a card to tap instead of typing, then stop and wait for '
        'their answer - do not ask the same thing in text as well. Use it whenever '
        'the answer is a pick from a short list (choice or multi_choice), or a few '
        'small values such as times, numbers, dates or a 1-5 rating (form). Keep '
        'options to the likeliest 2-8, drawn from their data where you have it, and '
        'set allow_other so they can still type something else. Do not use it for '
        'open-ended questions or for a single yes/no.'
    ),
    parameters=_obj(
        {
            'kind': {'type': 'string', 'enum': ['choice', 'multi_choice', 'form']},
            'topic': {'type': 'string', 'enum': CARD_TOPICS},
            'title': {'type': 'string', 'description': 'A short question, e.g. "What was breakfast?"'},
            'prompt': {'type': 'string', 'description': 'One line of help under the title. May be empty.'},
            'options': {
                'type': ['array', 'null'],
                'description': 'For choice and multi_choice. Null for a form.',
                'items': _obj(
                    {
                        'label': {'type': 'string'},
                        'detail': {'type': ['string', 'null'], 'description': 'A short second line, e.g. "3 times this week".'},
                    },
                    ['label', 'detail'],
                ),
            },
            'fields': {
                'type': ['array', 'null'],
                'description': 'For a form. Null for choices.',
                'items': _obj(
                    {
                        'id': {'type': 'string'},
                        'label': {'type': 'string'},
                        'type': {'type': 'string', 'enum': ['text', 'number', 'time', 'date', 'rating', 'slider']},
                        'required': {'type': 'boolean'},
                        'placeholder': {'type': ['string', 'null']},
                        'min': {'type': ['number', 'null']},
                        'max': {'type': ['number', 'null']},
                        'step': {'type': ['number', 'null']},
                        'unit': {'type': ['string', 'null'], 'description': 'Shown after a number or slider, e.g. "h/week".'},
                    },
                    ['id', 'label', 'type', 'required', 'placeholder', 'min', 'max', 'step', 'unit'],
                ),
            },
            'allow_other': {'type': 'boolean', 'description': 'Add a free-text "Something else" box to a choice card.'},
            'submit_label': {'type': ['string', 'null']},
        },
        ['kind', 'topic', 'title', 'prompt', 'options', 'fields', 'allow_other', 'submit_label'],
    ),
)
def present_card(ctx, kind='choice', topic='general', title='', prompt='', options=None,
                 fields=None, allow_other=False, submit_label=None):
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    title = (title or '').strip()[:120]
    if not title:
        raise ToolError('A card needs a title.')

    card = {
        'id': f'model-{len(ctx.queued)}-{abs(hash(title)) % 100000}',
        'source': 'model',
        'mode': 'form' if kind == 'form' else ('multi' if kind == 'multi_choice' else 'choice'),
        'topic': topic if topic in CARD_TOPICS else 'general',
        'eyebrow': (topic if topic in CARD_TOPICS else 'general').title(),
        'title': title,
        'prompt': (prompt or '').strip()[:240],
        'allow_other': bool(allow_other),
        'submit_label': (submit_label or '').strip()[:30] or ('Send' if kind != 'choice' else 'Continue'),
    }

    if kind == 'form':
        clean = []
        for index, field in enumerate((fields or [])[:6]):
            label = (field.get('label') or '').strip()[:60]
            if not label:
                continue
            ftype = field.get('type') if field.get('type') in (
                'text', 'number', 'time', 'date', 'rating', 'slider') else 'text'
            low, high = field.get('min'), field.get('max')
            if ftype == 'rating':
                low, high = 1, 5
            if ftype == 'slider' and (low is None or high is None or high <= low):
                raise ToolError(f'The slider "{label}" needs a min below its max.')
            clean.append({
                'id': f'f{index}', 'label': label, 'type': ftype,
                'required': bool(field.get('required')),
                'placeholder': (field.get('placeholder') or '')[:60] or None,
                'min': low, 'max': high, 'step': field.get('step'),
                'unit': (field.get('unit') or '')[:16] or None,
            })
        if not clean:
            raise ToolError('A form card needs at least one field.')
        card['fields'] = clean
    else:
        clean = []
        for option in (options or [])[:8]:
            label = (option.get('label') or '').strip()[:80]
            if label and label not in [item['label'] for item in clean]:
                clean.append({'label': label, 'value': label,
                              'detail': (option.get('detail') or '').strip()[:80] or None})
        if len(clean) < 2 and not allow_other:
            raise ToolError('A choice card needs at least two options.')
        card['options'] = clean

    ctx.card = card
    return {
        'shown': True,
        'note': ('The card is on screen. End your turn now with at most one short '
                 'sentence; their answer arrives as the next message.'),
    }


@tool(
    name='present_meal_picker',
    description=(
        'Show a tap-one card of this person\'s recent and usual choices for one '
        'meal, built from their history, then stop and wait. Use it whenever they '
        'want to log food without saying what they ate. Pass meal null to start '
        'at the first of breakfast, lunch, dinner, snack with nothing logged.'
    ),
    parameters=_obj(
        {
            'meal': {'type': ['string', 'null'], 'enum': ['breakfast', 'lunch', 'dinner', 'snack', None]},
            'date': {'type': ['string', 'null']},
        },
        ['meal', 'date'],
    ),
)
def present_meal_picker(ctx, meal=None, date=None):
    from . import cards
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    day = _date_or_today(ctx, date)
    queued = {action.get('meal') for action in ctx.queued
              if action.get('type') == 'meal' and action.get('date') == day}
    meal = meal or cards.next_meal(ctx.conn, ctx.user_id, day, queued)
    if meal is None:
        return {'shown': False, 'note': 'Every meal is logged for that day. Say so briefly.'}
    ctx.card = cards.meal_picker(ctx.conn, ctx.user_id, meal, day, ctx.today)
    return {
        'shown': True, 'meal': meal,
        'note': ('The card is on screen. End your turn now with at most one short '
                 'sentence; their answer arrives as the next message.'),
    }


@tool(
    name='present_sleep_card',
    description=(
        'Show a form for last night\'s sleep - bedtime, wake time and a 1-5 '
        'quality rating - prefilled with their usual times, then stop and wait. '
        'Use it whenever they want to log sleep without giving the times.'
    ),
    parameters=_obj({'date': {'type': ['string', 'null'], 'description': 'The morning they woke up.'}}, ['date']),
)
def present_sleep_card(ctx, date=None):
    from . import cards
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    day = _date_or_today(ctx, date)
    ctx.card = cards.sleep_card(ctx.conn, ctx.user_id, day)
    return {
        'shown': True,
        'note': ('The card is on screen. End your turn now with at most one short '
                 'sentence; their answer arrives as the next message.'),
    }


@tool(
    name='present_workout_picker',
    description=(
        'Show a tap-one card for logging a workout: their saved routines, recent '
        'sessions to do again, and body areas to build one from. Picking one brings '
        'up the exercises with sets, reps and weights to fill in, which the app '
        'logs itself. Use it whenever they want to log a workout without listing '
        'the exercises and numbers. Then stop and wait.'
    ),
    parameters=_obj({'date': {'type': ['string', 'null']}}, ['date']),
)
def present_workout_picker(ctx, date=None):
    from . import cards
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    ctx.card = cards.workout_picker(ctx.conn, ctx.user_id, _date_or_today(ctx, date), ctx.today)
    return {
        'shown': True,
        'note': ('The card is on screen. End your turn now with at most one short '
                 'sentence. Do not ask about exercises: the next card collects them.'),
    }


# --- recipe suggestions ---------------------------------------------------------------
#
# See assistant/recipes.py for the flow. The model starts it and writes the
# recipes; the taps in between are answered without it.

@tool(
    name='start_recipe',
    description=(
        'Start suggesting recipes or meal ideas. Pass what the request already '
        'says and null for the rest: the app asks for anything missing with a '
        'card. If it returns ready, call present_recipe_options in this same '
        'turn; otherwise stop and wait. Never log food during this flow.'
    ),
    parameters=_obj(
        {
            'meal': {'type': ['string', 'null'], 'enum': ['breakfast', 'lunch', 'dinner', 'snack', None]},
            'diet': {'type': ['string', 'null'], 'enum': ['vegetarian', 'non-veg', 'vegan', 'eggetarian', None]},
            'cuisine': {'type': ['string', 'null'], 'description': 'e.g. "indian", or "any" if they do not mind.'},
            'wish': {'type': ['string', 'null'], 'description': 'Anything else asked for, e.g. "high protein", "under 20 minutes".'},
        },
        ['meal', 'diet', 'cuisine', 'wish'],
    ),
)
def start_recipe(ctx, meal=None, diet=None, cuisine=None, wish=None):
    from . import recipes
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    choices = {'meal': meal, 'diet': diet, 'cuisine': recipes._slug(cuisine) or None,
               'wish': recipes._slug(wish)[:40] or None}
    card = recipes.next_question(choices)
    if card:
        ctx.card = card
        return {'shown': True, 'note': ('The card is on screen. End your turn now with at most one '
                                        'short sentence.')}
    return {'ready': True, 'for': recipes.describe(choices),
            'note': 'Everything is known. Call present_recipe_options now.'}


@tool(
    name='present_recipe_options',
    description=(
        'Show two or three recipes to choose from, after start_recipe or a '
        'message whose [[recipe ...]] tag has meal, diet and cuisine. Give each '
        'ingredient a plain catalogue-style name ("Chicken breast", "Black beans", '
        '"Basmati rice, cooked") and its grams for the whole recipe; the app works '
        'out calories and protein per serving. Then stop: they pick one next.'
    ),
    parameters=_obj(
        {
            'title': {'type': 'string', 'description': 'e.g. "Three high-protein dinners".'},
            'recipes': {
                'type': 'array',
                'items': _obj(
                    {
                        'name': {'type': 'string'},
                        'summary': {'type': 'string', 'description': 'One short line, e.g. "Smoky, ready in 25 minutes".'},
                        'servings': {'type': 'integer'},
                        'minutes': {'type': ['integer', 'null']},
                        'ingredients': {
                            'type': 'array',
                            'items': _obj({'name': {'type': 'string'}, 'grams': {'type': 'number'}},
                                          ['name', 'grams']),
                        },
                        'steps': {'type': 'array', 'items': {'type': 'string'}},
                    },
                    ['name', 'summary', 'servings', 'minutes', 'ingredients', 'steps'],
                ),
            },
        },
        ['title', 'recipes'],
    ),
)
def present_recipe_options(ctx, title='', recipes=None):
    from . import recipes as flow
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    given = [recipe for recipe in (recipes or []) if recipe.get('name') and recipe.get('ingredients')]
    if not 2 <= len(given) <= 3:
        raise ToolError('Give two or three recipes, each with ingredients.')
    resolved = [flow.resolve(ctx.conn, ctx.user_id, recipe) for recipe in given]
    ids = flow.save_suggestions(ctx.conn, ctx.user_id, resolved)
    ctx.card = flow.options_card(resolved, ids, (title or 'A few ideas').strip()[:80])
    return {
        'shown': True,
        'note': ('The card is on screen. End your turn now with at most one short sentence. '
                 'Do not list the recipes in text, and do not offer to log a meal.'),
    }


def _apply_recipe(ctx, action, recompute):
    from . import recipes as flow
    import nutrition_api
    row, recipe = flow.load(ctx.conn, ctx.user_id, action.get('suggestion_id'))
    if row is None:
        raise ToolError('That suggestion is gone.')
    if row['saved_recipe_id']:
        raise ToolError(f'{recipe["name"]} is already in your recipe book.')
    ingredients = nutrition_api._load_ingredients(ctx.conn, [
        {'food_id': item['food_id'], 'grams': item['grams']}
        for item in recipe['ingredients'] if item['food_id']
    ], ctx.user_id)
    if not ingredients:
        raise ToolError('None of the ingredients matched the food list.')
    uncounted = [item['name'] for item in recipe['ingredients'] if not item['food_id']]
    notes = recipe['summary'] + (f' Not counted: {", ".join(uncounted)}.' if uncounted else '')
    recipe_id = nutrition_api.create_recipe(
        ctx.conn, ctx.user_id, recipe['name'], ingredients, None, recipe['servings'],
        notes.strip() or None, recipe['steps'],
    )
    ctx.conn.execute('UPDATE ai_suggestions SET saved_recipe_id = ? WHERE id = ?', (recipe_id, row['id']))
    ctx.conn.commit()
    ctx.effect = {'created': {'recipes': [recipe_id]}}
    return f'Added {recipe["name"]} to the recipe book'


_APPLIERS['recipe'] = _apply_recipe


# --- study plans and quizzes ------------------------------------------------------
#
# See assistant/study.py. The model starts a plan and fills in its topics; the
# setup taps, the shape of the plan and saving it are the app's.

@tool(
    name='start_study_plan',
    description=(
        'Start making a study plan. Pass what they said and null for the rest; '
        'the app asks for anything missing with cards, ending with a form for '
        'the goal, hours a week and dates. Then stop and wait.'
    ),
    parameters=_obj(
        {
            'subject': {'type': ['string', 'null'], 'description': 'e.g. "Data structures and algorithms".'},
            'level': {'type': ['string', 'null'], 'enum': ['beginner', 'basics', 'intermediate', 'advanced', None]},
            'purpose': {'type': ['string', 'null'], 'enum': ['learn', 'exam', None]},
        },
        ['subject', 'level', 'purpose'],
    ),
)
def start_study_plan(ctx, subject=None, level=None, purpose=None):
    from . import study
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    choices = {'subject': study._slug(subject) or None, 'level': level, 'purpose': purpose}
    ctx.card = study.next_question(ctx.conn, ctx.user_id, choices, ctx.today)
    return {'shown': True, 'note': 'The card is on screen. End your turn now with at most one short sentence.'}


@tool(
    name='get_plan_frame',
    description=(
        'The fixed shape of a study plan: how many weeks, minutes per week, the '
        'pace (thorough, crash or exam) and what each week is for. Call it with '
        'the numbers from the plan form, then write the plan to fit it exactly '
        'with present_study_plan.'
    ),
    parameters=_obj(
        {
            'start': {'type': 'string', 'description': 'YYYY-MM-DD'},
            'end': {'type': 'string', 'description': 'YYYY-MM-DD; the exam date for exam prep.'},
            'hours_per_week': {'type': 'number'},
            'purpose': {'type': 'string', 'enum': ['learn', 'exam']},
            'level': {'type': 'string', 'enum': ['beginner', 'basics', 'intermediate', 'advanced']},
        },
        ['start', 'end', 'hours_per_week', 'purpose', 'level'],
    ),
)
def get_plan_frame(ctx, start, end, hours_per_week, purpose='learn', level='basics'):
    from . import study
    try:
        return study.frame(start, end, hours_per_week, purpose, level)
    except ValueError as error:
        raise ToolError(str(error)) from error


@tool(
    name='present_study_plan',
    description=(
        'Show a week-by-week study plan for them to save. It must match '
        'get_plan_frame: one entry per week, each week\'s minutes close to the '
        'frame\'s. Items are learn, practice, revise or mock; topic is the '
        'syllabus topic the item belongs to (items sharing a topic share its '
        'progress). Then stop and wait.'
    ),
    parameters=_obj(
        {
            'title': {'type': 'string', 'description': 'e.g. "DSA in 8 weeks" or "Calculus exam revision".'},
            'subject': {'type': 'string'},
            'goal': {'type': ['string', 'null']},
            'level': {'type': 'string', 'enum': ['beginner', 'basics', 'intermediate', 'advanced']},
            'purpose': {'type': 'string', 'enum': ['learn', 'exam']},
            'start': {'type': 'string'},
            'end': {'type': 'string'},
            'hours_per_week': {'type': 'number'},
            'weeks': {
                'type': 'array',
                'items': _obj(
                    {
                        'focus': {'type': 'string', 'description': 'The week in a few words.'},
                        'items': {
                            'type': 'array',
                            'items': _obj(
                                {
                                    'title': {'type': 'string'},
                                    'topic': {'type': 'string'},
                                    'detail': {'type': ['string', 'null']},
                                    'kind': {'type': 'string', 'enum': ['learn', 'practice', 'revise', 'mock']},
                                    'minutes': {'type': 'integer'},
                                },
                                ['title', 'topic', 'detail', 'kind', 'minutes'],
                            ),
                        },
                    },
                    ['focus', 'items'],
                ),
            },
        },
        ['title', 'subject', 'goal', 'level', 'purpose', 'start', 'end', 'hours_per_week', 'weeks'],
    ),
)
def present_study_plan(ctx, title, subject, goal=None, level='basics', purpose='learn', start=None,
                       end=None, hours_per_week=0, weeks=None):
    from . import study
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    try:
        shape = study.frame(start, end, hours_per_week, purpose, level)
        clean = study.check_plan(shape, weeks or [])
    except ValueError as error:
        raise ToolError(str(error)) from error
    plan = {
        'title': (title or subject or 'Study plan').strip()[:80], 'subject': subject.strip()[:80],
        'goal': (goal or '').strip()[:160] or None, 'level': level, 'pace': shape['pace'],
        'start': shape['start'], 'end': shape['end'], 'hours_per_week': shape['hours_per_week'],
        'weeks': clean,
    }
    suggestion_id = study.save_suggestion(ctx.conn, ctx.user_id, 'study_plan', plan)
    ctx.card = study.plan_card(suggestion_id, plan)
    return {
        'shown': True,
        'note': ('The plan is on screen with a Save button. End your turn with one short sentence; '
                 'do not repeat the plan in text.'),
    }


@tool(
    name='get_study_plan',
    description=(
        'Their active study plans: this week\'s items, what is done, and how '
        'many minutes they have studied on the plan\'s topics this week. Use it '
        'for "what should I study today" and for feedback on their studying.'
    ),
    parameters=_obj({}, []),
)
def get_study_plan(ctx):
    from . import study
    plans = ctx.conn.execute(
        "SELECT * FROM study_plans WHERE user_id = ? AND status = 'active' ORDER BY id DESC",
        (ctx.user_id,)).fetchall()
    result = []
    for plan in plans:
        week = study.current_week(plan, ctx.today)
        items = ctx.conn.execute(
            'SELECT id, week, title, kind, minutes, done_at IS NOT NULL AS done FROM study_plan_items '
            'WHERE plan_id = ? AND week = ? ORDER BY position', (plan['id'], week)).fetchall()
        totals = ctx.conn.execute(
            'SELECT COUNT(*) AS items, SUM(done_at IS NOT NULL) AS done FROM study_plan_items WHERE plan_id = ?',
            (plan['id'],)).fetchone()
        result.append({
            'title': plan['title'], 'pace': plan['pace'], 'start': plan['start_date'], 'end': plan['end_date'],
            'hours_per_week': plan['hours_per_week'], 'current_week': week,
            'this_week': [dict(row) for row in items],
            'items_done': totals['done'] or 0, 'items_total': totals['items'],
        })
    return {'plans': result}


@tool(
    name='present_quiz',
    description=(
        'Show a short quiz they answer by tapping: 3 to 5 multiple-choice '
        'questions, each with 2-4 options, the index of the right one and a '
        'one-line explanation. Match their level. Then stop: they answer on the card.'
    ),
    parameters=_obj(
        {
            'topic': {'type': 'string'},
            'questions': {
                'type': 'array',
                'items': _obj(
                    {
                        'question': {'type': 'string'},
                        'options': {'type': 'array', 'items': {'type': 'string'}},
                        'answer': {'type': 'integer', 'description': 'Index of the right option, from 0.'},
                        'explanation': {'type': 'string'},
                    },
                    ['question', 'options', 'answer', 'explanation'],
                ),
            },
        },
        ['topic', 'questions'],
    ),
)
def present_quiz(ctx, topic, questions=None):
    from . import study
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    clean = []
    for question in (questions or [])[:5]:
        options = [str(option).strip()[:160] for option in (question.get('options') or []) if str(option).strip()]
        answer = question.get('answer')
        if not 2 <= len(options) <= 4 or not isinstance(answer, int) or not 0 <= answer < len(options):
            raise ToolError('Each question needs 2-4 options and the index of the right one.')
        clean.append({'question': (question.get('question') or '').strip()[:300], 'options': options,
                      'answer': answer, 'explanation': (question.get('explanation') or '').strip()[:300]})
    if not 3 <= len(clean) <= 5:
        raise ToolError('A quiz has 3 to 5 questions.')
    quiz = {'title': f'Quiz: {(topic or "").strip()[:60]}', 'topic': topic, 'questions': clean}
    suggestion_id = study.save_suggestion(ctx.conn, ctx.user_id, 'quiz', quiz)
    ctx.card = study.quiz_card(suggestion_id, quiz)
    return {'shown': True, 'note': 'The quiz is on screen. End your turn with at most one short sentence.'}


def _apply_study_plan(ctx, action, recompute):
    from . import study
    row, plan = study.load(ctx.conn, ctx.user_id, action.get('suggestion_id'), 'study_plan')
    if row is None:
        raise ToolError('That plan is gone.')
    if row['saved_id']:
        raise ToolError('That plan is already saved.')
    plan_id, effect = study.write_plan(ctx.conn, ctx.user_id, plan)
    ctx.conn.execute('UPDATE ai_suggestions SET saved_id = ? WHERE id = ?', (plan_id, row['id']))
    ctx.conn.commit()
    ctx.effect = effect
    return f'Saved the study plan {plan["title"]}'


_APPLIERS['study_plan'] = _apply_study_plan


# --- goals, tasks, habits, routines and targets -----------------------------------
#
# assistant/planning.py builds the cards and answers their taps. These tools are
# the model's way in: starting a flow with what was already said, and the parts
# that need judgement - a goal's milestones, a routine's exercises.

def _shown_card(ctx, card):
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    ctx.card = card
    return {'shown': True, 'note': 'The card is on screen. End your turn now with at most one short sentence.'}


@tool(
    name='start_goal',
    description=(
        'Start setting a goal. Pass the category if it is clear and their words '
        'as wish; the app asks for the rest with cards, ending in a form. When '
        'that form comes back, call present_goal. Then stop and wait.'
    ),
    parameters=_obj(
        {
            'category': {'type': ['string', 'null'],
                         'enum': ['fitness', 'learning', 'lifestyle', 'career', 'finance', 'other', None]},
            'wish': {'type': ['string', 'null'], 'description': 'The goal in their words, e.g. "run a half marathon".'},
        },
        ['category', 'wish'],
    ),
)
def start_goal(ctx, category=None, wish=None):
    from . import planning
    choices = {'category': category}
    card = planning.goal_question(choices, ctx.today)
    if card['id'] == 'goal-details':
        card = planning.goal_question(choices, ctx.today, wish=(wish or '').strip()[:120] or None)
    return _shown_card(ctx, card)


@tool(
    name='present_goal',
    description=(
        'Show a goal for them to save: its title, category, an optional metric '
        '(unit, target and where they are now), the date, 2-8 milestones in '
        'order with dates spread toward the goal date, and up to 6 first steps '
        'they can do in the next two weeks. Milestones are checkpoints, not '
        'tasks. Then stop: they save it on the card.'
    ),
    parameters=_obj(
        {
            'title': {'type': 'string'},
            'category': {'type': 'string', 'enum': ['fitness', 'learning', 'lifestyle', 'career', 'finance', 'other']},
            'description': {'type': ['string', 'null'], 'description': 'Why it matters, in a sentence, if they said.'},
            'metric': {'type': ['string', 'null'], 'description': 'The unit it is measured in, e.g. "km". Null if not measured.'},
            'target': {'type': ['number', 'null']},
            'current': {'type': ['number', 'null']},
            'by': {'type': ['string', 'null'], 'description': 'YYYY-MM-DD.'},
            'milestones': {
                'type': 'array',
                'items': _obj({'title': {'type': 'string'}, 'target_date': {'type': ['string', 'null']}},
                              ['title', 'target_date']),
            },
            'first_steps': {
                'type': 'array',
                'items': _obj({'title': {'type': 'string'}, 'due_date': {'type': ['string', 'null']}},
                              ['title', 'due_date']),
            },
        },
        ['title', 'category', 'description', 'metric', 'target', 'current', 'by', 'milestones', 'first_steps'],
    ),
)
def present_goal(ctx, title, category='other', description=None, metric=None, target=None, current=None,
                 by=None, milestones=None, first_steps=None):
    from . import planning, study
    if ctx.card is not None:
        raise ToolError('One card at a time. Wait for the answer to the first.')
    try:
        goal = planning.clean_goal(title, category, description, metric, target, current, by,
                                   milestones, first_steps, ctx.today)
    except ValueError as error:
        raise ToolError(str(error)) from error
    suggestion_id = study.save_suggestion(ctx.conn, ctx.user_id, 'goal', goal)
    ctx.card = planning.goal_card(suggestion_id, goal)
    return {'shown': True, 'note': ('The goal is on screen with a Save button. End your turn with one short '
                                    'sentence; do not repeat it in text.')}


@tool(
    name='propose_tasks',
    description=(
        'Add tasks to their list: "remind me to call the dentist Friday", "add '
        'renew passport". Dates as YYYY-MM-DD, resolved from today. Link a task '
        'to a goal only with an id from get_open_work. Priority 1 high, 2 '
        'normal, 3 low.'
    ),
    parameters=_obj(
        {
            'tasks': {
                'type': 'array',
                'items': _obj(
                    {
                        'title': {'type': 'string'},
                        'due_date': {'type': ['string', 'null']},
                        'priority': {'type': ['integer', 'null']},
                        'goal_id': {'type': ['integer', 'null']},
                    },
                    ['title', 'due_date', 'priority', 'goal_id'],
                ),
            },
        },
        ['tasks'],
    ),
    writes=True,
)
def propose_tasks(ctx, tasks=None):
    clean = []
    for entry in tasks or []:
        title = (entry.get('title') or '').strip()[:160]
        if not title:
            continue
        due = entry.get('due_date')
        if due:
            try:
                _date.fromisoformat(due)
            except ValueError as error:
                raise ToolError(f'"{due}" is not a date. Use YYYY-MM-DD.') from error
        goal_id = entry.get('goal_id')
        if goal_id and not ctx.conn.execute('SELECT 1 FROM goals WHERE id = ? AND user_id = ?',
                                            (goal_id, ctx.user_id)).fetchone():
            raise ToolError(f'No goal with id {goal_id}. Call get_open_work, or leave goal_id null.')
        priority = entry.get('priority') or 2
        if priority not in (1, 2, 3):
            priority = 2
        clean.append({'title': title, 'due_date': due, 'priority': priority, 'goal_id': goal_id})
    if not clean:
        raise ToolError('No tasks given.')
    listed = ', '.join(entry['title'] + (f' (due {entry["due_date"]})' if entry['due_date'] else '')
                       for entry in clean)
    return _queue(ctx, {'type': 'tasks', 'tasks': clean}, f'New task{"s" if len(clean) > 1 else ""}: {listed}')


@tool(
    name='present_tasks',
    description=(
        'Show their open tasks as a card to tick off several at once. Use it '
        'for "what is on my list", "I finished some tasks". Then stop.'
    ),
    parameters=_obj({}, []),
)
def present_tasks(ctx):
    from . import planning
    card = planning.tasks_card(ctx.conn, ctx.user_id, ctx.today)
    if card is None:
        return {'shown': False, 'note': 'They have no open tasks. Say so in one sentence.'}
    return _shown_card(ctx, card)


@tool(
    name='propose_habit',
    description=(
        'Add a habit to their evening check-in, as a question they answer each '
        'day: "Did you meditate for 10 minutes?". kind is yes-no for most '
        'habits, rating for a 1-5 self-rating, text for a note. If they have '
        'not said what the habit is, call present_habit_form instead.'
    ),
    parameters=_obj(
        {
            'name': {'type': 'string', 'description': 'The question as they will see it.'},
            'kind': {'type': 'string', 'enum': ['yes-no', 'rating', 'text']},
        },
        ['name', 'kind'],
    ),
    writes=True,
)
def propose_habit(ctx, name='', kind='yes-no'):
    from . import planning
    try:
        habit = planning.clean_habit(name, kind)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return _queue(ctx, {'type': 'habit', **habit}, f'New habit: {habit["name"]}')


@tool(
    name='present_habit_form',
    description='Show a small form for a new habit: its question and how it is answered. Then stop.',
    parameters=_obj({'name': {'type': ['string', 'null'], 'description': 'A draft, if they gave one.'}}, ['name']),
)
def present_habit_form(ctx, name=None):
    from . import planning
    return _shown_card(ctx, planning.habit_form((name or '').strip()[:200] or None))


@tool(
    name='start_routine',
    description=(
        'Start building a workout routine, a template they train from again. '
        'If they did not say which split, this shows a card to pick one; then '
        'stop. If the split is known, build it with propose_routine instead.'
    ),
    parameters=_obj({}, []),
)
def start_routine(ctx):
    from . import planning
    return _shown_card(ctx, planning.routine_picker())


def _find_exercise(ctx, name):
    """The catalogue exercise a name means: exact first, then the shortest containing it."""
    name = (name or '').strip()
    row = ctx.conn.execute(
        'SELECT id, name FROM exercises WHERE (user_id IS NULL OR user_id = ?) AND archived = 0 '
        'AND LOWER(name) = LOWER(?)', (ctx.user_id, name)).fetchone()
    if row is None and name:
        row = ctx.conn.execute(
            'SELECT id, name FROM exercises WHERE (user_id IS NULL OR user_id = ?) AND archived = 0 '
            'AND name LIKE ? ORDER BY LENGTH(name) LIMIT 1', (ctx.user_id, f'%{name}%')).fetchone()
    return row


@tool(
    name='propose_routine',
    description=(
        'Save a workout routine: a name, its split, and 3-10 exercises in the '
        'order they are done with target sets and reps. Use catalogue exercise '
        'names (search_exercises if unsure). It is saved to Training at once.'
    ),
    parameters=_obj(
        {
            'name': {'type': 'string', 'description': 'e.g. "Push A".'},
            'split': {'type': 'string', 'enum': ['push', 'pull', 'legs', 'upper', 'lower', 'full-body', 'custom']},
            'notes': {'type': ['string', 'null']},
            'exercises': {
                'type': 'array',
                'items': _obj(
                    {
                        'exercise': {'type': 'string', 'description': 'The catalogue name.'},
                        'sets': {'type': 'integer'},
                        'reps': {'type': 'integer'},
                    },
                    ['exercise', 'sets', 'reps'],
                ),
            },
        },
        ['name', 'split', 'notes', 'exercises'],
    ),
    writes=True,
)
def propose_routine(ctx, name='', split='custom', notes=None, exercises=None):
    from . import planning
    name = (name or '').strip()[:60]
    if not name:
        raise ToolError('A routine needs a name.')
    entries = exercises or []
    if not 3 <= len(entries) <= 10:
        raise ToolError('A routine has 3 to 10 exercises.')
    clean, missing = [], []
    for entry in entries:
        found = _find_exercise(ctx, entry.get('exercise'))
        if found is None:
            missing.append(entry.get('exercise') or '?')
            continue
        sets, reps = int(entry.get('sets') or 3), int(entry.get('reps') or 10)
        if not 1 <= sets <= 10 or not 1 <= reps <= 100:
            raise ToolError(f'{found["name"]}: {sets} x {reps} is not plausible.')
        clean.append({'exercise_id': found['id'], 'name': found['name'], 'sets': sets, 'reps': reps})
    if missing:
        raise ToolError(f'Not in the catalogue: {", ".join(missing)}. Use search_exercises for the real names.')
    routine = {'name': name, 'split_type': planning.SPLIT_TYPES.get(split, 'custom'),
               'notes': (notes or '').strip()[:300] or None, 'exercises': clean}
    listed = ', '.join(f'{entry["name"]} {entry["sets"]}x{entry["reps"]}' for entry in clean)
    return _queue(ctx, {'type': 'routine', **routine}, f'New routine {name}: {listed}')


@tool(
    name='present_targets',
    description=(
        'Show their daily targets (calories, protein, water, steps, sleep, '
        'weekly study) as a form, prefilled with what applies now, to change '
        'any of them. Use it when they want to review or change targets '
        'without naming numbers. Then stop.'
    ),
    parameters=_obj({}, []),
)
def present_targets(ctx):
    from . import planning
    return _shown_card(ctx, planning.targets_card(ctx.conn, ctx.user_id, ctx.today))


@tool(
    name='propose_targets',
    description=(
        'Change daily targets to numbers they named: "set my protein to 150 g". '
        'Null for every target not mentioned. Sleep and study are in minutes '
        '(8 hours = 480; 5 hours of study a week = 300).'
    ),
    parameters=_obj(
        {
            'calorie_target': {'type': ['integer', 'null']},
            'protein_target_g': {'type': ['integer', 'null']},
            'water_target_ml': {'type': ['integer', 'null']},
            'step_target': {'type': ['integer', 'null']},
            'sleep_target_minutes': {'type': ['integer', 'null']},
            'weekly_study_minutes': {'type': ['integer', 'null']},
        },
        ['calorie_target', 'protein_target_g', 'water_target_ml', 'step_target', 'sleep_target_minutes',
         'weekly_study_minutes'],
    ),
    writes=True,
)
def propose_targets(ctx, **values):
    from . import planning
    try:
        action = planning.targets_action(ctx.conn, ctx.user_id, ctx.today, values)
    except ValueError as error:
        raise ToolError(str(error)) from error
    if action is None:
        return {'queued': False, 'note': 'Those are already their targets. Say so.'}
    summary = action.pop('summary')
    action.pop('type')
    return _queue(ctx, {'type': 'targets', **action}, summary)


def _apply_goal(ctx, action, recompute):
    from . import planning, study
    row, goal = study.load(ctx.conn, ctx.user_id, action.get('suggestion_id'), 'goal')
    if row is None:
        raise ToolError('That goal is gone.')
    if row['saved_id']:
        raise ToolError('That goal is already saved.')
    goal_id, effect = planning.write_goal(ctx.conn, ctx.user_id, goal, ctx.today)
    ctx.conn.execute('UPDATE ai_suggestions SET saved_id = ? WHERE id = ?', (goal_id, row['id']))
    ctx.conn.commit()
    ctx.effect = effect
    return f'Saved the goal {goal["title"]}'


def _apply_tasks_add(ctx, action, recompute):
    from . import planning
    for entry in action['tasks']:
        if entry.get('goal_id') and not ctx.conn.execute('SELECT 1 FROM goals WHERE id = ? AND user_id = ?',
                                                         (entry['goal_id'], ctx.user_id)).fetchone():
            raise ToolError('That goal is not yours.')
    ids = planning._insert_tasks(ctx.conn, ctx.user_id, action['tasks'])
    ctx.conn.commit()
    ctx.effect = {'created': {'tasks': ids}}
    return f'Added {len(ids)} task(s).'


def _apply_habit(ctx, action, recompute):
    from . import planning
    habit = planning.clean_habit(action.get('name'), action.get('kind'))
    habit_id, effect = planning.write_habit(ctx.conn, ctx.user_id, habit)
    ctx.conn.commit()
    ctx.effect = effect
    return f'Added the habit "{habit["name"]}" to the check-in.'


def _apply_routine(ctx, action, recompute):
    from . import planning
    for entry in action['exercises']:
        if not ctx.conn.execute('SELECT 1 FROM exercises WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
                                (entry['exercise_id'], ctx.user_id)).fetchone():
            raise ToolError('That routine names an exercise that is not available.')
    routine_id, effect = planning.write_routine(ctx.conn, ctx.user_id, action)
    ctx.conn.commit()
    ctx.effect = effect
    return f'Saved the routine {action["name"]}.'


def _apply_targets(ctx, action, recompute):
    from . import planning
    clean = planning.clean_targets(action['targets'])
    effect = planning.write_targets(ctx.conn, ctx.user_id, clean)
    ctx.conn.commit()
    # Targets judge every day, so changing them rescores history, as the
    # profile page does.
    if recompute:
        recompute(ctx.conn, ctx.user_id, None)
        ctx.conn.commit()
    ctx.effect = effect
    return f'Targets set: {planning.describe_targets(clean)}.'


_APPLIERS['goal'] = _apply_goal
_APPLIERS['tasks'] = _apply_tasks_add
_APPLIERS['habit'] = _apply_habit
_APPLIERS['routine'] = _apply_routine
_APPLIERS['targets'] = _apply_targets


# Memory tools (workstream A): remember, forget, recall, search_journal.
from . import memory_tools  # noqa: E402,F401
# Inventory and dishes register their own tools - see assistant/pantry_tools.py.
from . import pantry_tools  # noqa: E402,F401
# Workstream modules register their tools with @tool on import. One line each.
from . import insights  # noqa: E402,F401 - read-only analytics: trends, comparisons, records
# A meal from a photo: its applier registers on import - see assistant/meal_photo.py.
from . import meal_photo  # noqa: E402,F401
