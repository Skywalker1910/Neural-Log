"""Small, deterministic input cards for the assistant.

The assistant still decides what it understands and can only queue a proposal.
Cards are a faster way to express the routine answers a model would otherwise
have to ask for one sentence at a time.  They deliberately produce plain
language messages, so they travel through the same validated tool path as a
typed answer.
"""
import re


MUSCLES = {
    'back': ('back',),
    'biceps': ('biceps',),
    'chest': ('chest',),
    'triceps': ('triceps',),
    'shoulders': ('shoulders',),
    'legs': ('quads', 'hamstrings', 'glutes', 'calves'),
    'core': ('core',),
}


def next_input_card(plan, queued=()):
    """Return the first missing measured topic as a serialisable card.

    The check-in plan already knows what is recorded and what matters most.
    Keeping the card selection derived from that plan avoids a second,
    eventually-wrong list of questions in the web layer.
    """
    queued_topics = {
        {'meal': 'food', 'sleep': 'sleep', 'lifestyle': 'steps',
         'study': 'study', 'workout': 'training'}.get(action.get('type'))
        for action in queued
    }
    item = next((item for item in plan['items']
                 if item['status'] == 'missing' and item['topic'] not in queued_topics
                 and item['topic'] != 'checkin'), None)
    if item is None:
        return None

    topic = item['topic']
    cards = {
        'sleep': {
            'title': 'Last night',
            'eyebrow': 'Recovery',
            'prompt': 'Add the times while they are still easy to remember.',
            'fields': [
                {'id': 'bedtime', 'label': 'Bedtime', 'type': 'time'},
                {'id': 'wake_time', 'label': 'Wake time', 'type': 'time'},
            ],
            'submit_label': 'Add sleep',
            'message': 'I slept from {bedtime} to {wake_time}.',
        },
        'food': {
            'title': 'What did you eat?',
            'eyebrow': 'Nutrition',
            'prompt': 'A meal and a rough amount are enough. You can correct it afterwards.',
            'fields': [
                {'id': 'meal', 'label': 'Meal', 'type': 'select',
                 'options': ['Breakfast', 'Lunch', 'Dinner', 'Snack']},
                {'id': 'details', 'label': 'What and how much?', 'type': 'text',
                 'placeholder': 'e.g. oats with milk, about one bowl'},
            ],
            'submit_label': 'Add meal',
            'message': 'For {meal}, I had {details}.',
        },
        'training': {
            'title': 'Movement',
            'eyebrow': 'Training',
            'prompt': 'Name the session, or mark it as a rest day.',
            'fields': [
                {'id': 'details', 'label': 'What did you do?', 'type': 'text',
                 'placeholder': 'e.g. 45 min upper body, 3 sets each'},
            ],
            'choices': [
                {'label': 'Rest day', 'message': 'I did not train today.'},
            ],
            'submit_label': 'Add session',
            'message': 'I trained: {details}.',
        },
        'study': {
            'title': 'Learning',
            'eyebrow': 'Focus',
            'prompt': 'A topic and approximate duration gives the assistant enough to log it.',
            'fields': [
                {'id': 'details', 'label': 'What did you work on?', 'type': 'text',
                 'placeholder': 'e.g. 50 min of a TypeScript course'},
            ],
            'choices': [
                {'label': 'No study today', 'message': 'I did not study today.'},
            ],
            'submit_label': 'Add study',
            'message': 'I studied {details}.',
        },
        'steps': {
            'title': 'Daily movement',
            'eyebrow': 'Activity',
            'prompt': 'A rough step count is useful. It does not have to be exact.',
            'fields': [
                {'id': 'steps', 'label': 'Steps', 'type': 'number', 'placeholder': 'e.g. 6800'},
            ],
            'choices': [
                {'label': 'No tracker today', 'message': 'I do not know my steps today.'},
            ],
            'submit_label': 'Add steps',
            'message': 'I took {steps} steps today.',
        },
    }
    card = cards.get(topic)
    if card is None:
        return None

    return {'id': f'checkin-{topic}', 'topic': topic, 'reason': item['reason'], **card}


def _conversation_text(message, prior):
    """The last few user turns are enough to retain a requested muscle group."""
    user_turns = [turn.get('content', '') for turn in prior[-8:]
                  if turn.get('role') == 'user']
    return ' '.join([*user_turns, message]).lower()


def _routine_choices(conn, user_id):
    rows = conn.execute(
        'SELECT routines.id, routines.name, routines.split_type, '
        'COUNT(routine_exercises.id) AS exercise_count '
        'FROM routines LEFT JOIN routine_exercises ON routine_exercises.routine_id = routines.id '
        'WHERE routines.user_id = ? AND COALESCE(routines.archived, 0) = 0 '
        'GROUP BY routines.id ORDER BY routines.name LIMIT 6',
        (user_id,),
    ).fetchall()
    return [
        {
            'label': row['name'],
            'detail': f"{row['exercise_count']} exercise{'s' if row['exercise_count'] != 1 else ''}"
            + (f" · {row['split_type']}" if row['split_type'] else ''),
            # The assistant can resolve the routine through its ordinary tools;
            # this is a plain language answer, not a browser-supplied action.
            'message': f"I want to log routine #{row['id']}: {row['name']} today.",
        }
        for row in rows
    ]


def preferred_unit(conn, user_id):
    """Which weight unit to open the form in. A default, never a meaning.

    Storage stays per set and is never converted on write - see
    migrations/021. This only decides what the toggle starts on.
    """
    row = conn.execute(
        'SELECT weight_unit FROM user_profile WHERE user_id = ?', (user_id,)
    ).fetchone()
    unit = (row['weight_unit'] if row and 'weight_unit' in row.keys() else None) or 'kg'
    return 'lb' if str(unit).lower().startswith('lb') else 'kg'


def _rows_card(card_id, title, prompt, reason, rows, unit):
    """A training card where every exercise carries its own numbers.

    ## Why rows rather than three shared fields

    The first version of this card asked for "sets each", "reps each" and
    "weight each", then flattened the lot into one sentence for the model to
    re-read. That is fine for a circuit where everything genuinely is 3x10, and
    wrong for every other session: nobody benches and curls the same load, so
    the card either recorded a number that was false for most of the exercises
    or the person gave up and typed it out by hand.

    It also threw away work it had already done. The card queries the exercise
    table to build its list, so it knows each exercise's id - and then discarded
    them, leaving the model to search the names back up one at a time.

    Rows keep both: per-exercise numbers, and the ids, which is what lets the
    submission skip the model entirely.
    """
    return {
        'id': card_id,
        'topic': 'training',
        'eyebrow': 'Training',
        # The client switches on this to render row inputs rather than a flat
        # field list. Unknown kinds fall back to the plain form, so an older
        # client degrades rather than breaks.
        'kind': 'workout_rows',
        'title': title,
        'prompt': prompt,
        'reason': reason,
        'weight_unit': unit,
        'rows': rows,
        # Nobody follows a routine exactly. Without this the person logs the
        # plan rather than the session, which is the specific dishonesty this
        # app is built to avoid.
        'allow_add': True,
        'submit_label': 'Log session',
    }


def _exercise_card(conn, user_id, muscles):
    values = sorted({muscle for group in muscles for muscle in MUSCLES[group]})
    marks = ', '.join('?' for _ in values)
    rows = conn.execute(
        'SELECT id, name, primary_muscle, equipment, category FROM exercises '
        f'WHERE primary_muscle IN ({marks}) '
        'AND (user_id IS NULL OR user_id = ?) AND COALESCE(archived, 0) = 0 '
        'ORDER BY is_compound DESC, name LIMIT 12',
        (*values, user_id),
    ).fetchall()
    if not rows:
        return None

    return _rows_card(
        card_id=f"exercise-picker-{'-'.join(muscles)}",
        title='What did you do?',
        prompt='Tick what you did and fill in each one. Empty rows are ignored.',
        reason='Your muscle groups shape this list.',
        rows=[
            {
                'exercise_id': row['id'], 'name': row['name'],
                'detail': ' - '.join(part for part in (row['primary_muscle'], row['equipment']) if part),
                'category': row['category'],
                # Nothing pre-ticked: this is a menu of what they *could* have
                # done, and a pre-ticked menu logs the menu.
                'selected': False,
                'sets': None, 'reps': None, 'weight': None,
            }
            for row in rows
        ],
        unit=preferred_unit(conn, user_id),
    )


def _routine_exercise_card(conn, user_id, text):
    match = re.search(r'routine #(\d+)', text)
    if not match:
        return None
    routine = conn.execute(
        'SELECT id, name FROM routines WHERE id = ? AND user_id = ? '
        'AND COALESCE(archived, 0) = 0', (int(match.group(1)), user_id),
    ).fetchone()
    if routine is None:
        return None
    rows = conn.execute(
        'SELECT exercises.id, exercises.name, exercises.primary_muscle, '
        'exercises.equipment, exercises.category, '
        'routine_exercises.target_sets, routine_exercises.target_reps '
        'FROM routine_exercises JOIN exercises ON exercises.id = routine_exercises.exercise_id '
        'WHERE routine_exercises.routine_id = ? ORDER BY routine_exercises.position',
        (routine['id'],),
    ).fetchall()
    if not rows:
        return None

    return _rows_card(
        card_id=f"routine-exercises-{routine['id']}",
        title=routine['name'],
        prompt='Targets are filled in as a guide. Change anything you did differently, '
               'untick what you skipped.',
        reason='One of your saved routines.',
        rows=[
            {
                'exercise_id': row['id'], 'name': row['name'],
                'detail': ' - '.join(part for part in (row['primary_muscle'], row['equipment']) if part),
                'category': row['category'],
                # Pre-ticked, unlike the muscle picker: they said they followed
                # this routine, so the likely edit is removing one rather than
                # adding six.
                'selected': True,
                # The plan as a starting point, not as the record. Prefilling
                # saves typing; the person still confirms every number.
                'sets': row['target_sets'], 'reps': row['target_reps'], 'weight': None,
            }
            for row in rows
        ],
        unit=preferred_unit(conn, user_id),
    )


def general_input_card(conn, user_id, message, prior, day=None):
    """Return a useful form after a free-form assistant reply, if one fits."""
    text = _conversation_text(message, prior)
    # Only this message: a meal mentioned three turns ago is not a request now.
    said = message.lower()
    if day and re.search(r'\b(breakfast|lunch|dinner|snacks?|meals?|food|calories?|nutrition|eat|ate)\b', said):
        skipped = set(re.findall(r'\[\[skip meal=(\w+)', text))
        named = None if skipped else next((meal for meal in MEAL_ORDER if meal in said), None)
        meal = named or next_meal(conn, user_id, day, skipped)
        if meal is None:
            return None
        return meal_picker(conn, user_id, meal, day)

    if day and re.search(r'\b(sleep|slept|bed|bedtime|wake|woke)\b', said):
        return sleep_card(conn, user_id, day)

    training_words = ('workout', 'train', 'training', 'gym', 'exercise', 'lift', 'routine')
    if any(word in text for word in training_words):
        from_routine = _routine_exercise_card(conn, user_id, text)
        if from_routine:
            return from_routine
        selected_muscles = [key for key in MUSCLES if key in text]
        if selected_muscles:
            return _exercise_card(conn, user_id, selected_muscles)
        routines = _routine_choices(conn, user_id)
        if routines:
            return {
                'id': 'routine-picker', 'topic': 'training', 'eyebrow': 'Training',
                'title': 'Start from a routine',
                'prompt': 'Choose one of your saved routines, or build a session from scratch.',
                'reason': 'Saved routines keep familiar workouts quick to log.',
                'fields': [], 'choices': routines + [
                    {'label': 'Build a session', 'message': 'I want to build a workout from scratch.'},
                ], 'submit_label': 'Continue', 'message': '',
            }
        return {
            'id': 'training-focus', 'topic': 'training', 'eyebrow': 'Training',
            'title': 'What did you train?',
            'prompt': 'Choose the area and the next card will show exercises to select.',
            'reason': 'Exercise choices are more useful after narrowing the movement.',
            'fields': [], 'choices': [
                {'label': 'Back & biceps', 'message': 'I trained back and biceps today.'},
                {'label': 'Chest & triceps', 'message': 'I trained chest and triceps today.'},
                {'label': 'Shoulders', 'message': 'I trained shoulders today.'},
                {'label': 'Legs', 'message': 'I trained legs today.'},
                {'label': 'Core', 'message': 'I trained core today.'},
            ], 'submit_label': 'Continue', 'message': '',
        }

    if any(word in text for word in ('water', 'steps', 'mood', 'walk')):
        return {
            'id': 'lifestyle-entry', 'topic': 'lifestyle', 'eyebrow': 'Lifestyle',
            'title': 'Daily signals', 'prompt': 'Fill in only the parts you know.',
            'reason': 'These small signals make the daily record more complete.',
            'fields': [
                {'id': 'water', 'label': 'Water (ml)', 'type': 'number', 'placeholder': '2000'},
                {'id': 'steps', 'label': 'Steps', 'type': 'number', 'placeholder': '7000'},
                {'id': 'mood', 'label': 'Mood (1–5)', 'type': 'number', 'placeholder': '4'},
            ], 'submit_label': 'Log lifestyle',
            'message': 'Today I had {water} ml of water, took {steps} steps, and my mood was {mood} out of 5.',
        }

    if any(word in text for word in ('study', 'learn', 'reading', 'course')):
        return {
            'id': 'study-entry', 'topic': 'study', 'eyebrow': 'Learning',
            'title': 'Log learning', 'prompt': 'A topic and duration is all that is needed.',
            'reason': 'Short, real sessions are more useful than a guessed total.',
            'fields': [
                {'id': 'topic', 'label': 'What did you learn?', 'type': 'text', 'placeholder': 'TypeScript course'},
                {'id': 'minutes', 'label': 'Minutes', 'type': 'number', 'placeholder': '45'},
            ], 'submit_label': 'Log session', 'message': 'I studied {topic} for {minutes} minutes.',
        }
    return None


def input_card(conn, user_id, kind, subject_date, message, prior, queued=()):
    if kind == 'today':
        return next_input_card(checkin_plan(conn, user_id, subject_date), queued)
    if queued:
        # Mid-way through the meal flow: a tapped meal was just queued, so the
        # next card is the next meal, whether or not the model asked for it.
        if '[[meal=' in message and all(action.get('type') == 'meal' for action in queued):
            history = _conversation_text(message, prior)
            done = set(re.findall(r'\[\[(?:skip )?meal=(\w+)', history))
            done |= {action.get('meal') for action in queued}
            meal = next_meal(conn, user_id, subject_date, done)
            return meal_picker(conn, user_id, meal, subject_date) if meal else None
        return None
    return general_input_card(conn, user_id, message, prior, subject_date)


def checkin_plan(conn, user_id, subject_date):
    """Imported lazily to keep this presentation module independent of Flask."""
    from . import checkin
    return checkin.plan(conn, user_id, subject_date)


# --- Cards built from the person's own history --------------------------------
#
# The model is told to show these rather than compose a card itself: the
# options come from a query, so they are the person's real meals with real
# weights, and a tap carries the food ids along in a [[...]] tag the panel
# hides. The model can then queue the meal without searching the catalogue
# again, which is the difference between a two-second turn and a ten-second one.

MEAL_ORDER = ('breakfast', 'lunch', 'dinner', 'snack')
HISTORY_DAYS = 120


def _when(day, today):
    from datetime import date as _d
    gap = (_d.fromisoformat(today) - _d.fromisoformat(day)).days
    if gap <= 0:
        return 'Today'
    if gap == 1:
        return 'Yesterday'
    if gap < 7:
        return _d.fromisoformat(day).strftime('%A')
    parsed = _d.fromisoformat(day)
    return f'{parsed.day} {parsed.strftime("%b")}'


def _meal_label(items):
    names = [item['name'] for item in items]
    if len(names) > 3:
        return f'{", ".join(names[:2])} +{len(names) - 2}'
    return ', '.join(names)


def _meal_value(meal, day, items):
    shown = ', '.join(f'{item["name"]} {item["grams"]:g} g' for item in items)
    tag = ','.join(f'{item["food_id"]}:{item["grams"]:g}' for item in items)
    return f'{meal.title()}: {shown} [[meal={meal} date={day} items={tag}]]'


def meal_history(conn, user_id, meal, today):
    """Recent and usual combinations for one meal slot, newest first."""
    from datetime import date as _d, timedelta
    since = (_d.fromisoformat(today) - timedelta(days=HISTORY_DAYS)).isoformat()
    rows = conn.execute(
        'SELECT food_entries.date, food_entries.food_id, foods.name, food_entries.grams, '
        '       foods.kcal_per_100g AS kcal100 '
        'FROM food_entries JOIN foods ON foods.id = food_entries.food_id '
        'WHERE food_entries.user_id = ? AND food_entries.meal = ? '
        '  AND food_entries.date >= ? AND food_entries.date < ? '
        '  AND COALESCE(foods.archived, 0) = 0 '
        'ORDER BY food_entries.date DESC, food_entries.position',
        (user_id, meal, since, today),
    ).fetchall()

    days = {}
    for row in rows:
        days.setdefault(row['date'], []).append({
            'food_id': row['food_id'], 'name': row['name'], 'grams': round(float(row['grams']), 1),
            'kcal': (row['kcal100'] or 0) * float(row['grams']) / 100.0,
        })
    combos = {}
    for day, items in days.items():  # newest first, so the first sighting is the latest
        key = tuple(sorted(item['food_id'] for item in items))
        if key not in combos:
            combos[key] = {'items': items, 'last': day, 'count': 0}
        combos[key]['count'] += 1
    return combos


def meal_picker(conn, user_id, meal, day, today=None):
    """A tap-one card of this person's recent and usual choices for a meal."""
    meal = meal if meal in MEAL_ORDER else 'snack'
    today = today or day
    combos = meal_history(conn, user_id, meal, day)

    options, seen = [], set()

    def add(key, combo, group, detail):
        seen.add(key)
        kcal = round(sum(item['kcal'] for item in combo['items']))
        options.append({
            'label': _meal_label(combo['items']),
            'value': _meal_value(meal, day, combo['items']),
            'detail': f'{detail} · {kcal} kcal' if kcal else detail,
            'group': group,
        })

    for key, combo in list(combos.items())[:3]:
        add(key, combo, 'Recent', _when(combo['last'], today))
    usual = sorted((pair for pair in combos.items() if pair[0] not in seen and pair[1]['count'] >= 2),
                   key=lambda pair: -pair[1]['count'])
    for key, combo in usual[:3]:
        add(key, combo, 'Your usual', f'{combo["count"]} times')

    # Few repeated combinations: offer the single foods they reach for most.
    if len(options) < 5:
        singles = {}
        for combo in combos.values():
            for item in combo['items']:
                entry = singles.setdefault(item['food_id'], {'item': item, 'count': 0})
                entry['count'] += combo['count']
        for food_id, entry in sorted(singles.items(), key=lambda pair: -pair[1]['count']):
            if len(options) >= 6:
                break
            key = (food_id,)
            if key in seen:
                continue
            add(key, {'items': [entry['item']]}, 'Your usual', f'{entry["count"]} times')

    options.append({
        'label': 'Skip for now', 'detail': 'Not eaten, or not yet',
        'value': f'I have nothing to log for {meal} [[skip meal={meal} date={day}]]',
        'group': None,
    })

    title = {'snack': 'Any snacks?'}.get(meal, f'What was {meal}?')
    return {
        'id': f'meal-{meal}-{day}',
        'source': 'server',
        'mode': 'choice',
        'topic': 'nutrition',
        'eyebrow': 'Nutrition',
        'title': title,
        'prompt': ('Tap what you had. You can correct the amounts afterwards.' if len(options) > 1
                   else 'Type what you had below.'),
        'allow_other': True,
        'submit_label': 'Continue',
        'options': options,
    }


def next_meal(conn, user_id, day, skipped=()):
    """The first of breakfast, lunch, dinner, snack with nothing logged that day."""
    logged = {row['meal'] for row in conn.execute(
        'SELECT DISTINCT meal FROM food_entries WHERE user_id = ? AND date = ?', (user_id, day))}
    return next((meal for meal in MEAL_ORDER if meal not in logged and meal not in skipped), None)


def sleep_card(conn, user_id, day):
    """Bedtime and wake time, prefilled with what they usually log."""
    rows = conn.execute(
        'SELECT bedtime, wake_time FROM sleep_entries WHERE user_id = ? AND date < ? '
        '  AND bedtime IS NOT NULL AND wake_time IS NOT NULL ORDER BY date DESC LIMIT 7',
        (user_id, day),
    ).fetchall()

    def usual(column, fallback):
        values = sorted(row[column] for row in rows if row[column])
        return values[len(values) // 2] if values else fallback

    return {
        'id': f'sleep-{day}',
        'source': 'server',
        'mode': 'form',
        'topic': 'sleep',
        'eyebrow': 'Recovery',
        'title': 'How did you sleep?',
        'prompt': 'Prefilled with your usual times. Adjust and send.',
        'allow_other': False,
        'submit_label': 'Log sleep',
        'fields': [
            {'id': 'bedtime', 'label': 'Bedtime', 'type': 'time', 'required': True,
             'value': usual('bedtime', '23:00'), 'placeholder': None, 'min': None, 'max': None,
             'step': None, 'unit': None},
            {'id': 'wake_time', 'label': 'Wake time', 'type': 'time', 'required': True,
             'value': usual('wake_time', '07:00'), 'placeholder': None, 'min': None, 'max': None,
             'step': None, 'unit': None},
            {'id': 'quality', 'label': 'Quality', 'type': 'rating', 'required': False,
             'value': None, 'placeholder': None, 'min': 1, 'max': 5, 'step': None, 'unit': None},
        ],
        'message_suffix': f'[[sleep date={day}]]',
    }
