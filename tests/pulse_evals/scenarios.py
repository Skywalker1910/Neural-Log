"""Forty-odd conversations Pulse has every day, written down once.

Each `steps` list is what a model does under the current prompt, including the
`get_day` it is told to read first. `tools` is what actually runs once the
agent has attached that read up front. See harness.py for how one becomes the
other, and docs/pulse/ASSISTANT.md for the before/after numbers they produce.

Grouped by what the person is doing, because that is how a regression is
reported: "corrections got worse", not "scenario 23 failed".
"""
from datetime import date, timedelta

from harness import TODAY, YESTERDAY, Call, Say, Scenario


def food(conn, name):
    return conn.execute('SELECT id FROM foods WHERE name = ? AND user_id IS NULL', (name,)).fetchone()['id']


def exercise(conn, name):
    return conn.execute('SELECT id FROM exercises WHERE name = ? LIMIT 1', (name,)).fetchone()['id']


def _ids(**finders):
    """A setup that looks up catalogue ids and seeds nothing."""
    def setup(conn, user_id):
        return {key: finder(conn) for key, finder in finders.items()}
    return setup


def _entry(conn, user_id, name, grams, meal='breakfast', day=TODAY):
    return conn.execute(
        'INSERT INTO food_entries (user_id, date, meal, food_id, grams) VALUES (?, ?, ?, ?, ?)',
        (user_id, day, meal, food(conn, name), grams),
    ).lastrowid


def _seed_oats(conn, user_id):
    env = {'entry': _entry(conn, user_id, 'Rolled Oats, dry', 80)}
    conn.commit()
    return env


def _seed_eggs(conn, user_id):
    env = {'entry': _entry(conn, user_id, 'Egg, whole', 100)}
    conn.commit()
    return env


def _seed_study(conn, user_id):
    env = {'session': conn.execute(
        'INSERT INTO learning_sessions (user_id, date, duration_minutes, notes) VALUES (?, ?, 45, ?)',
        (user_id, TODAY, 'Spanish')).lastrowid}
    conn.commit()
    return env


def _seed_run(conn, user_id):
    env = {'workout': conn.execute(
        "INSERT INTO workout_sessions (user_id, date, name) VALUES (?, ?, 'Run')",
        (user_id, YESTERDAY)).lastrowid}
    conn.commit()
    return env


def _seed_sleep(conn, user_id):
    env = {'sleep': conn.execute(
        "INSERT INTO sleep_entries (user_id, date, bedtime, wake_time, duration_minutes) "
        "VALUES (?, ?, '23:00', '07:00', 480)", (user_id, TODAY)).lastrowid}
    conn.commit()
    return env


def _recent_oats(conn, user_id):
    """Oats logged through Pulse, so get_recent_actions has something to find."""
    env = _seed_oats(conn, user_id)
    conn.execute(
        "INSERT INTO ai_actions (user_id, action_type, summary, payload, status) "
        "VALUES (?, 'meal', 'Logged 80 g oats', '{}', 'applied')", (user_id,))
    conn.commit()
    return env


def _meal(meal, *pairs, day=None):
    """propose_meal args from (env key, display name, grams) triples."""
    def build(env):
        return {'date': day, 'meal': meal,
                'items': [{'food_id': env[key], 'name': name, 'grams': grams} for key, name, grams in pairs]}
    return build


def _plan_weeks(env):
    from assistant import study
    shape = study.frame(TODAY, (date.fromisoformat(TODAY) + timedelta(days=13)).isoformat(), 3, 'learn', 'basics')
    return {
        'title': 'Spanish in 2 weeks', 'subject': 'Spanish', 'goal': None, 'level': 'basics',
        'purpose': 'learn', 'start': shape['start'], 'end': shape['end'], 'hours_per_week': 3,
        'weeks': [{'focus': f'Week {week["week"]}', 'items': [
            {'title': 'Core vocabulary', 'topic': 'Vocabulary', 'detail': None, 'kind': 'learn',
             'minutes': week['minutes'] // 2},
            {'title': 'Present tense drills', 'topic': 'Grammar', 'detail': None, 'kind': 'practice',
             'minutes': week['minutes'] - week['minutes'] // 2},
        ]} for week in shape['week_plan']],
    }


DAY = Call('get_day', {'date': TODAY})
SEARCH = 'search_foods'

SCENARIOS = [
    # --- meals: plain logs, on luna -------------------------------------------------
    Scenario('two eggs', '2 eggs for breakfast', group='meals',
             setup=_ids(egg=lambda c: food(c, 'Egg, whole')),
             steps=[[DAY], [Call(SEARCH, {'query': 'egg'})],
                    [Call('propose_meal', _meal('breakfast', ('egg', 'Egg', 100)))], Say('Adding 2 eggs (100 g).')],
             tools=[SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('oats and a banana, in parallel', 'bowl of oats and a banana', group='meals',
             setup=_ids(oats=lambda c: food(c, 'Rolled Oats, dry'), banana=lambda c: food(c, 'Banana')),
             steps=[[DAY], [Call(SEARCH, {'query': 'oats'}), Call(SEARCH, {'query': 'banana'})],
                    [Call('propose_meal', _meal('breakfast', ('oats', 'Oats', 80), ('banana', 'Banana', 120)))],
                    Say('Adding 80 g oats and a banana. I took a bowl as 80 g.')],
             tools=[SEARCH, SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('chicken and rice', 'I had chicken and rice for lunch', group='meals',
             setup=_ids(chicken=lambda c: food(c, 'Chicken Breast, cooked'),
                        rice=lambda c: food(c, 'White Rice, cooked')),
             steps=[[DAY], [Call(SEARCH, {'query': 'chicken'}), Call(SEARCH, {'query': 'rice'})],
                    [Call('propose_meal', _meal('lunch', ('chicken', 'Chicken', 150), ('rice', 'Rice', 180)))],
                    Say('Adding chicken and rice for lunch.')],
             tools=[SEARCH, SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('a glass of milk', 'a glass of milk', group='meals',
             setup=_ids(milk=lambda c: food(c, 'Milk, whole')),
             steps=[[DAY], [Call(SEARCH, {'query': 'milk'})],
                    [Call('propose_meal', _meal('snack', ('milk', 'Milk', 250)))], Say('Adding 250 ml of milk.')],
             tools=[SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('salmon for dinner', 'for dinner I had salmon', group='meals',
             setup=_ids(salmon=lambda c: food(c, 'Salmon, cooked')),
             steps=[[DAY], [Call(SEARCH, {'query': 'salmon'})],
                    [Call('propose_meal', _meal('dinner', ('salmon', 'Salmon', 140)))], Say('Adding salmon.')],
             tools=[SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('an apple', 'I ate an apple', group='meals',
             setup=_ids(apple=lambda c: food(c, 'Apple')),
             steps=[[DAY], [Call(SEARCH, {'query': 'apple'})],
                    [Call('propose_meal', _meal('snack', ('apple', 'Apple', 180)))], Say('Adding an apple.')],
             tools=[SEARCH, 'propose_meal'], tier='luna', reason='rule:simple_log', queued=('meal',)),
    Scenario('tapped meal card', f'Breakfast [[meal=breakfast date={TODAY} items=12:80]]', group='meals',
             setup=_ids(oats=lambda c: food(c, 'Rolled Oats, dry')),
             steps=[[Call('propose_meal', _meal('breakfast', ('oats', 'Oats', 80), day=TODAY)),
                     Call('present_meal_picker', {'meal': None, 'date': TODAY})]],
             tools=['propose_meal', 'present_meal_picker'], tier='luna', reason='rule:card_tap',
             queued=('meal',), card=True),
    Scenario('skipped meal', f'Nothing for lunch [[skip meal=lunch date={TODAY}]]', group='meals',
             steps=[[Call('present_meal_picker', {'meal': None, 'date': TODAY})]],
             tools=['present_meal_picker'], tier='luna', reason='rule:card_tap', card=True),
    Scenario('log my meals', 'log my meals', group='meals', verdict='simple',
             steps=[[DAY], [Call('present_meal_picker', {'meal': None, 'date': None})]],
             tools=['present_meal_picker'], tier='luna', reason='classify:simple', card=True),

    # --- sleep ---------------------------------------------------------------------
    Scenario('sleep times', 'slept 11:30 to 6:45', group='sleep',
             steps=[[DAY], [Call('propose_sleep', {'date': None, 'bedtime': '23:30', 'wake_time': '06:45',
                                                   'duration_minutes': None, 'quality': None})],
                    Say('Adding 7 h 15 min of sleep.')],
             tools=['propose_sleep'], tier='luna', reason='rule:simple_log', queued=('sleep',)),
    Scenario('bed and wake', 'I went to bed at 23:00 and woke at 7', group='sleep',
             steps=[[DAY], [Call('propose_sleep', {'date': None, 'bedtime': '23:00', 'wake_time': '07:00',
                                                   'duration_minutes': None, 'quality': None})], Say('Adding 8 h.')],
             tools=['propose_sleep'], tier='luna', reason='rule:simple_log', queued=('sleep',)),
    Scenario('sleep without times', "I want to log last night's sleep", group='sleep', verdict='simple',
             steps=[[DAY], [Call('present_sleep_card', {'date': None})]],
             tools=['present_sleep_card'], tier='luna', reason='classify:simple', card=True),
    Scenario('vague sleep', 'slept badly, maybe 5 hours?', group='sleep', verdict='complex',
             steps=[[DAY], Say('Roughly when did you go to bed and get up?')],
             tools=[], tier='terra', reason='classify:complex'),

    # --- lifestyle -----------------------------------------------------------------
    Scenario('water', 'drank 2 litres of water', group='lifestyle',
             steps=[[DAY], [Call('propose_lifestyle', {'date': None, 'water_ml': 2000, 'steps': None,
                                                       'mood': None})], Say('Adding 2 L of water.')],
             tools=['propose_lifestyle'], tier='luna', reason='rule:simple_log', queued=('lifestyle',)),
    Scenario('steps', '10000 steps today', group='lifestyle',
             steps=[[DAY], [Call('propose_lifestyle', {'date': None, 'water_ml': None, 'steps': 10000,
                                                       'mood': None})], Say('Adding 10,000 steps.')],
             tools=['propose_lifestyle'], tier='luna', reason='rule:simple_log', queued=('lifestyle',)),
    Scenario('mood', 'mood was 4 today', group='lifestyle', verdict='simple',
             steps=[[DAY], [Call('propose_lifestyle', {'date': None, 'water_ml': None, 'steps': None,
                                                       'mood': 4})], Say('Mood 4, noted.')],
             tools=['propose_lifestyle'], tier='luna', reason='classify:simple', queued=('lifestyle',)),

    # --- study and training -----------------------------------------------------------
    Scenario('study session', 'studied Spanish for 45 minutes', group='study',
             steps=[[DAY], [Call('propose_study', {'date': None, 'topic': 'Spanish', 'duration_minutes': 45})],
                    Say('Adding 45 min of Spanish.')],
             tools=['propose_study'], tier='luna', reason='rule:simple_log', queued=('study',)),
    Scenario('study without details', 'I want to log a study session', group='study', verdict='simple',
             steps=[[DAY], Say('What did you study, and for how long?')],
             tools=[], tier='luna', reason='classify:simple'),
    Scenario('workout picker', 'I trained upper body', group='training',
             steps=[[DAY], [Call('present_workout_picker', {'date': None})]],
             tools=['present_workout_picker'], tier='luna', reason='rule:simple_log', card=True),
    Scenario('a run', 'ran 5 km in 30 min', group='training', verdict='simple',
             setup=_ids(run=lambda c: exercise(c, 'Running')),
             steps=[[DAY], [Call('search_exercises', {'query': 'running'})],
                    [Call('propose_workout', lambda env: {'date': None, 'name': 'Run', 'exercises': [
                        {'exercise_id': env['run'], 'name': 'Running', 'sets': [
                            {'reps': None, 'weight': None, 'weight_unit': None, 'duration_minutes': 30}]}]})],
                    Say('Adding a 30 minute run.')],
             tools=['search_exercises', 'propose_workout'], tier='luna', reason='rule:simple_log',
             queued=('workout',)),

    # --- corrections, on terra ---------------------------------------------------------
    Scenario('make that 60 g', 'make that 60 g', group='corrections', setup=_seed_oats,
             history=({'role': 'user', 'content': 'bowl of oats'},
                      {'role': 'assistant', 'content': 'Adding 80 g of oats.'}),
             steps=[[DAY], [Call('propose_edit_food_entry', lambda env: {
                 'entry_id': env['entry'], 'grams': 60, 'meal': None, 'food_id': None})], Say('Changing it to 60 g.')],
             tools=['propose_edit_food_entry'], tier='terra', reason='rule:correction', queued=('edit_food_entry',)),
    Scenario('wrong meal', 'it was lunch, not breakfast', group='corrections', setup=_seed_oats,
             steps=[[DAY], [Call('propose_edit_food_entry', lambda env: {
                 'entry_id': env['entry'], 'grams': None, 'meal': 'lunch', 'food_id': None})], Say('Moving it to lunch.')],
             tools=['propose_edit_food_entry'], tier='terra', reason='rule:correction', queued=('edit_food_entry',)),
    Scenario('study minutes', 'change my study session to 30 minutes', group='corrections', setup=_seed_study,
             steps=[[DAY], [Call('propose_edit_study_session', lambda env: {
                 'session_id': env['session'], 'duration_minutes': 30, 'topic': None})], Say('Changing it to 30 min.')],
             tools=['propose_edit_study_session'], tier='terra', reason='rule:correction',
             queued=('edit_study_session',)),
    Scenario('re-propose sleep', 'actually I slept from 11 to 7', group='corrections', setup=_seed_sleep,
             steps=[[DAY], [Call('propose_sleep', {'date': None, 'bedtime': '23:00', 'wake_time': '07:00',
                                                   'duration_minutes': None, 'quality': None})], Say('Updating it.')],
             tools=['propose_sleep'], tier='terra', reason='rule:correction', queued=('sleep',)),
    Scenario('undo the last thing', 'undo the last thing you did', group='corrections', setup=_recent_oats,
             steps=[[DAY], [Call('get_recent_actions', {'limit': 5})],
                    [Call('propose_delete', lambda env: {'kind': 'food_entry', 'id': env['entry']})],
                    Say('Ready to confirm: removing the oats.')],
             tools=['get_recent_actions', 'propose_delete'], tier='terra', reason='rule:correction',
             queued=('delete',)),

    # --- deletes -------------------------------------------------------------------
    Scenario("yesterday's run", "delete yesterday's run", group='deletes', setup=_seed_run,
             steps=[[Call('get_day', {'date': YESTERDAY})],
                    [Call('propose_delete', lambda env: {'kind': 'workout', 'id': env['workout']})],
                    Say('Ready to confirm.')],
             tools=['get_day', 'propose_delete'], tier='terra', reason='rule:correction', queued=('delete',)),
    Scenario('remove the eggs', 'remove the eggs', group='deletes', setup=_seed_eggs,
             steps=[[DAY], [Call('propose_delete', lambda env: {'kind': 'food_entry', 'id': env['entry']})],
                    Say('Ready to confirm.')],
             tools=['propose_delete'], tier='terra', reason='rule:correction', queued=('delete',)),
    Scenario('delete sleep', 'delete my sleep from last night', group='deletes', setup=_seed_sleep,
             steps=[[DAY], [Call('propose_delete', lambda env: {'kind': 'sleep', 'id': env['sleep']})],
                    Say('Ready to confirm.')],
             tools=['propose_delete'], tier='terra', reason='rule:correction', queued=('delete',)),

    # --- plans and goals --------------------------------------------------------------
    Scenario('study plan request', 'plan two weeks of Spanish', group='plans',
             steps=[[Call('start_study_plan', {'subject': 'Spanish', 'level': None, 'purpose': None})]],
             tools=['start_study_plan'], tier='terra', reason='rule:judgement', card=True),
    Scenario('study plan form', f'Spanish, 3 h a week [[plan subject=Spanish start={TODAY} details=1]]',
             group='plans',
             steps=[[Call('get_plan_frame', lambda env: {
                 'start': TODAY, 'end': _plan_weeks(env)['end'], 'hours_per_week': 3,
                 'purpose': 'learn', 'level': 'basics'})],
                    [Call('present_study_plan', _plan_weeks)], Say('Here is your plan.')],
             tools=['get_plan_frame', 'present_study_plan'], tier='terra', reason='rule:generation_tap', card=True),
    Scenario('goal wish', 'I want to run a half marathon by June', group='plans', verdict='complex',
             steps=[[Call('start_goal', {'category': 'fitness', 'wish': 'run a half marathon by June'})]],
             tools=['start_goal'], tier='terra', reason='classify:complex', card=True),
    Scenario('set a goal', 'Set a goal', group='plans',
             steps=[[Call('start_goal', {'category': None, 'wish': None})]],
             tools=['start_goal'], tier='terra', reason='rule:judgement', card=True),
    Scenario('goal form', 'Half marathon [[goal category=fitness details=1]]', group='plans',
             steps=[[Call('present_goal', {
                 'title': 'Run a half marathon', 'category': 'fitness', 'description': None, 'metric': 'km',
                 'target': 21.1, 'current': 5, 'by': '2027-06-01',
                 'milestones': [{'title': 'Run 10 km', 'target_date': '2027-02-01'},
                                {'title': 'Run 15 km', 'target_date': '2027-04-01'}],
                 'first_steps': [{'title': 'Three easy runs this week', 'due_date': None}]})]],
             tools=['present_goal'], tier='terra', reason='rule:generation_tap', card=True),
    Scenario('a reminder', 'remind me to call mum tomorrow', group='plans',
             steps=[[DAY], [Call('propose_tasks', {'tasks': [
                 {'title': 'Call mum', 'due_date': '2026-12-18', 'priority': None,
                  'goal_id': None}]})], Say('Adding it for tomorrow.')],
             tools=['propose_tasks'], tier='terra', reason='rule:judgement', queued=('tasks',)),
    Scenario('a target', 'set my protein target to 150 g', group='plans',
             steps=[[Call('propose_targets', {'calorie_target': None, 'protein_target_g': 150,
                                              'water_target_ml': None, 'step_target': None,
                                              'sleep_target_minutes': None, 'weekly_study_minutes': None})],
                    Say('Setting protein to 150 g.')],
             tools=['propose_targets'], tier='terra', reason='rule:judgement', queued=('targets',)),
    Scenario('a habit', 'I want to start meditating daily', group='plans', verdict='complex',
             steps=[[Call('propose_habit', {'name': 'Did you meditate for 10 minutes?', 'kind': 'yes-no'})],
                    Say('Adding it to your check-in.')],
             tools=['propose_habit'], tier='terra', reason='classify:complex', queued=('habit',)),

    # --- reads ---------------------------------------------------------------------
    Scenario('what did I eat', 'what did I eat today?', group='reads',
             steps=[[DAY], Say('Nothing logged yet today.')],
             tools=[], tier='luna', reason='rule:simple_read'),
    Scenario('what have I logged', 'what have I logged today?', group='reads',
             steps=[[DAY], Say('Nothing yet.')],
             tools=[], tier='luna', reason='rule:simple_read'),
    Scenario('protein so far', 'how much protein did I have today?', group='reads', setup=_seed_eggs,
             steps=[[DAY], Say('About 13 g so far.')],
             tools=[], tier='luna', reason='rule:simple_read'),
    Scenario('yesterday', 'what did I eat yesterday?', group='reads',
             steps=[[Call('get_day', {'date': YESTERDAY})], Say('Nothing logged yesterday.')],
             tools=['get_day'], tier='luna', reason='rule:simple_read'),
    Scenario('what to study', 'what should I study today', group='reads',
             steps=[[Call('get_study_plan', {})], Say('No plan yet - want one?')],
             tools=['get_study_plan'], tier='terra', reason='rule:judgement'),
    Scenario('how am I doing', 'how am I doing this week?', group='reads',
             steps=[[DAY], [Call('get_recent_actions', {'limit': 10})], Say('Two things stand out.')],
             tools=['get_recent_actions'], tier='terra', reason='rule:judgement'),

    # --- ambiguous -------------------------------------------------------------------
    Scenario('yes to a question', 'yes', group='ambiguous', verdict='simple',
             history=({'role': 'user', 'content': 'log breakfast'},
                      {'role': 'assistant', 'content': 'Same as yesterday?'}),
             steps=[[DAY], Say('Which items should I add?')],
             tools=[], tier='luna', reason='classify:simple'),
    Scenario('the usual', 'the usual', group='ambiguous', verdict='complex',
             steps=[[DAY], [Call('present_meal_picker', {'meal': None, 'date': None})]],
             tools=['present_meal_picker'], tier='terra', reason='classify:complex', card=True),
    Scenario('hmm', 'hmm', group='ambiguous', verdict='complex',
             steps=[[DAY], Say('Want to log something, or ask about your day?')],
             tools=[], tier='terra', reason='classify:complex'),
    Scenario('hello', 'hi', group='ambiguous',
             steps=[Say('Hi - what would you like to log?')],
             tools=[], tier='luna', reason='rule:smalltalk'),

    # --- escalation and the check-in ----------------------------------------------------
    Scenario('luna guesses an id', '2 eggs for breakfast', group='escalation', failing=1,
             setup=_ids(egg=lambda c: food(c, 'Egg, whole')),
             steps=[[DAY], [Call('propose_meal', {'date': None, 'meal': 'breakfast',
                                                  'items': [{'food_id': 999999, 'name': 'Egg', 'grams': 100}]})],
                    [Call(SEARCH, {'query': 'egg'})],
                    [Call('propose_meal', _meal('breakfast', ('egg', 'Egg', 100)))], Say('Adding 2 eggs.')],
             tools=['propose_meal', SEARCH, 'propose_meal'], tier='terra',
             reason='rule:simple_log+escalated:tool_error', queued=('meal',)),
    Scenario('check-in opener', "Let's run through today.", group='checkin', checkin=True,
             steps=[[Call('get_checkin_plan', {'date': TODAY})], [Call('present_sleep_card', {'date': None})]],
             tools=['present_sleep_card'], tier='terra', reason='rule:checkin', card=True),
]
