"""Logging a workout in taps: pick the session, then fill in the exercise rows.

The old flow looped. "Build a session" sent a sentence, the model asked for
the first exercise, and a keyword check over the last eight turns saw the word
"workout" and put the routine card back. These pin the replacement: the picker
leads somewhere every time, a tapped choice gets its exercise card without a
model turn, and the picker only appears when this message asks for it.
"""
import assistant.cards as cards
import assistant.tools as tools
from conftest import register
from test_assistant_api import sse, turn, use_fake
from test_assistant_workout import context, exercise, make_routine

TODAY = '2026-09-22'


def logged_session(ctx, name='Push day', day='2026-09-20', sets=((80, 5), (85, 5), (85, 4))):
    bench = exercise(ctx, 'Bench')
    cursor = ctx.conn.cursor()
    cursor.execute('INSERT INTO workout_sessions (user_id, date, name, total_sets) VALUES (?, ?, ?, ?)',
                   (ctx.user_id, day, name, len(sets)))
    session_id = cursor.lastrowid
    for position, (weight, reps) in enumerate(sets):
        cursor.execute('INSERT INTO exercise_sets (session_id, exercise_id, position, weight, weight_unit, reps) '
                       "VALUES (?, ?, ?, ?, 'kg', ?)", (session_id, bench['id'], position, weight, reps))
    ctx.conn.commit()
    return session_id, bench


def test_picker_offers_routines_recent_sessions_and_areas(app_module, client):
    register(client)
    ctx = context(app_module)
    routine_id = make_routine(ctx)
    session_id, _ = logged_session(ctx)

    card = cards.workout_picker(ctx.conn, 1, TODAY)

    groups = {}
    for option in card['options']:
        groups.setdefault(option['group'], []).append(option)
    assert groups['Your routines'][0]['value'].endswith(f'[[routine={routine_id}]]')
    assert groups['Do one again'][0]['label'] == 'Push day'
    assert groups['Do one again'][0]['value'].endswith(f'[[repeat={session_id}]]')
    assert groups['Do one again'][0]['detail'].startswith('Sunday')
    assert 'Upper body' in [option['label'] for option in groups['Build it']]
    assert card['allow_other'] is True


def test_repeating_a_session_prefills_last_times_top_set(app_module, client):
    register(client)
    ctx = context(app_module)
    session_id, bench = logged_session(ctx)

    card = cards.card_for_tag(ctx.conn, 1, f'Push day again [[repeat={session_id}]]')

    assert card['kind'] == 'workout_rows'
    row = card['rows'][0]
    assert (row['exercise_id'], row['sets'], row['weight'], row['reps']) == (bench['id'], 3, 85, 5)
    assert row['selected'] is True


def test_someone_elses_session_cannot_be_repeated(app_module, client):
    register(client)
    ctx = context(app_module, user_id=2)
    session_id, _ = logged_session(ctx)
    assert cards.card_for_tag(ctx.conn, 1, f'again [[repeat={session_id}]]') is None


def test_an_area_lists_their_usual_exercises_first(app_module, client):
    register(client)
    ctx = context(app_module)
    _, bench = logged_session(ctx)

    card = cards.card_for_tag(ctx.conn, 1, 'I trained chest & triceps [[train=chest,triceps]]')

    assert card['kind'] == 'workout_rows'
    assert card['rows'][0]['exercise_id'] == bench['id']
    assert not any(row['selected'] for row in card['rows'])


def test_a_tapped_choice_gets_its_exercises_without_a_model_turn(app_module, client, monkeypatch):
    register(client)
    fake = use_fake(monkeypatch, turn(text='What was the first exercise?'))

    events = sse(client.post('/api/assistant/chat',
                             json={'message': 'I trained shoulders [[train=shoulders]]'}))

    assert fake.calls == 0
    card = next(e['card'] for e in events if e['type'] == 'input_card')
    assert card['kind'] == 'workout_rows'


def test_asking_to_log_a_workout_shows_the_picker_even_if_the_model_only_talks(app_module, client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='What exercises did you do?'))
    events = sse(client.post('/api/assistant/chat', json={'message': 'I want to log a workout.'}))
    card = next(e['card'] for e in events if e['type'] == 'input_card')
    assert card['id'].startswith('workout-')


def test_an_earlier_workout_message_does_not_bring_the_picker_back(app_module, client):
    """The loop: every later answer used to re-trigger on the word 'workout'."""
    register(client)
    conn = app_module.get_db_connection()
    prior = [{'role': 'user', 'content': 'I want to log a workout.'}]
    # An answer naming an area moves forward to its exercises...
    card = cards.general_input_card(conn, 1, 'Upper body', prior, TODAY)
    assert card['kind'] == 'workout_rows'
    # ...and anything else gets no card, rather than the picker again.
    assert cards.general_input_card(conn, 1, 'about an hour', prior, TODAY) is None


def test_the_tool_shows_the_picker(app_module, client):
    register(client)
    ctx = context(app_module)
    result = tools.present_workout_picker(ctx, date=None)
    assert result['shown'] is True and ctx.card['title'] == 'What did you train?'
