"""Cards built from the person's own history: the meal picker and the sleep form.

These are what make "log my meals" a few taps instead of a conversation. The
options come from a query rather than from the model, so they are meals the
person really ate, in the amounts they really ate them, and a tap carries the
food ids so the next turn needs no catalogue search.
"""
import json
from datetime import date, timedelta

import assistant.agent as agent
import assistant.cards as cards
from conftest import register
from test_assistant_api import call, food_id, sse, turn, use_fake

TODAY = '2026-12-16'


def ago(days, today=None):
    base = date.fromisoformat(today) if today else date.today()
    return (base - timedelta(days=days)).isoformat()


def eat(conn, day, meal, *items, user_id=1):
    for position, (food, grams) in enumerate(items):
        conn.execute(
            'INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) '
            'VALUES (?, ?, ?, ?, ?, ?)', (user_id, day, meal, food, grams, position))
    conn.commit()


def foods(conn):
    return food_id(conn, 'Oat'), food_id(conn, 'Banana'), food_id(conn, 'Egg')


# --- the picker ------------------------------------------------------------------------

def test_picker_offers_recent_then_usual_with_ids_in_the_tag(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats, banana, egg = foods(conn)
    eat(conn, ago(1, TODAY), 'breakfast', (oats, 60), (banana, 120))
    eat(conn, ago(2, TODAY), 'breakfast', (egg, 100))
    for days in (3, 4, 5):
        eat(conn, ago(days, TODAY), 'breakfast', (oats, 60), (banana, 120))

    card = cards.meal_picker(conn, 1, 'breakfast', TODAY)

    recent = [o for o in card['options'] if o['group'] == 'Recent']
    assert len(recent) == 2
    assert recent[0]['detail'].startswith('Yesterday')
    assert f'items={oats}:60,{banana}:120' in recent[0]['value']
    assert recent[0]['value'].startswith('Breakfast: ')
    assert card['options'][-1]['label'] == 'Skip for now'
    assert '[[skip meal=breakfast' in card['options'][-1]['value']
    assert card['allow_other'] is True and card['source'] == 'server'


def test_picker_with_no_history_still_lets_them_type(client, app_module):
    register(client)
    card = cards.meal_picker(app_module.get_db_connection(), 1, 'lunch', TODAY)
    assert [o['label'] for o in card['options']] == ['Skip for now']
    assert card['allow_other'] is True


def test_another_users_meals_are_never_offered(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats, _, _ = foods(conn)
    eat(conn, ago(1, TODAY), 'breakfast', (oats, 60), user_id=99)
    card = cards.meal_picker(conn, 1, 'breakfast', TODAY)
    assert [o['label'] for o in card['options']] == ['Skip for now']


def test_the_tool_starts_at_the_first_meal_not_logged(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats, _, _ = foods(conn)
    eat(conn, TODAY, 'breakfast', (oats, 60))
    ctx = agent.tools.ToolContext(conn, 1, today=TODAY)

    result = agent.tools.present_meal_picker(ctx, meal=None, date=None)

    assert result['meal'] == 'lunch'
    assert ctx.card['title'] == 'What was lunch?'


def test_the_tool_says_when_everything_is_logged(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats, _, _ = foods(conn)
    for meal in cards.MEAL_ORDER:
        eat(conn, TODAY, meal, (oats, 60))
    ctx = agent.tools.ToolContext(conn, 1, today=TODAY)
    assert agent.tools.present_meal_picker(ctx, meal=None, date=None)['shown'] is False
    assert ctx.card is None


def test_sleep_card_is_prefilled_with_their_usual_times(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    for days, bed in ((1, '23:30'), (2, '23:00'), (3, '23:15')):
        conn.execute('INSERT INTO sleep_entries (user_id, date, bedtime, wake_time, duration_minutes) '
                     'VALUES (1, ?, ?, ?, 450)', (ago(days, TODAY), bed, '07:00'))
    conn.commit()

    card = cards.sleep_card(conn, 1, TODAY)

    values = {field['id']: field['value'] for field in card['fields']}
    assert values == {'bedtime': '23:15', 'wake_time': '07:00', 'quality': None}
    assert card['mode'] == 'form' and card['message_suffix'] == f'[[sleep date={TODAY}]]'


# --- in a conversation -----------------------------------------------------------------

def card_of(events):
    return next((e['card'] for e in events if e['type'] == 'input_card'), None)


def test_asking_to_log_meals_shows_the_picker_even_if_the_model_only_talks(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='What did you have for breakfast?'))

    events = sse(client.post('/api/assistant/chat', json={'message': 'Help me log today’s meals.'}))

    card = card_of(events)
    assert card and card['id'].startswith('meal-breakfast-')


def test_a_tapped_meal_is_queued_and_the_next_meal_follows(client, app_module, monkeypatch):
    """The model path: "Oats" is not the catalogue's name for that food, so the
    words say something the tag does not and the server does not log it alone.
    A tap whose words match the tag needs no model - see below."""
    register(client)
    conn = app_module.get_db_connection()
    oats = food_id(conn, 'Oat')
    use_fake(monkeypatch, turn(calls=[call('propose_meal', {
        'date': None, 'meal': 'breakfast',
        'items': [{'food_id': oats, 'name': 'Oats', 'grams': 60}],
    })]), turn(text='Adding breakfast.'))

    events = sse(client.post('/api/assistant/chat', json={
        'message': f'Breakfast: Oats 60 g [[meal=breakfast date={date.today()} items={oats}:60]]',
        'auto_apply': True,
    }))

    assert any(e['type'] == 'applied' for e in events)
    assert card_of(events)['id'].startswith('meal-lunch-')


def test_a_skipped_meal_moves_on(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='Okay.'))
    events = sse(client.post('/api/assistant/chat', json={
        'message': f'I have nothing to log for breakfast [[skip meal=breakfast date={date.today()}]]',
    }))
    assert card_of(events)['id'].startswith('meal-lunch-')


def test_words_that_contain_meal_words_do_not_open_the_picker(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    assert cards.general_input_card(conn, 1, 'please update my goal, it was great', [], TODAY) is None


def test_asking_to_log_sleep_shows_the_form(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='When did you go to bed?'))
    events = sse(client.post('/api/assistant/chat', json={'message': 'I want to log last night’s sleep.'}))
    assert card_of(events)['id'].startswith('sleep-')


# --- several things at one meal ----------------------------------------------------------
#
# People eat more than one thing at a meal: black coffee, boiled eggs and oats.
# The picker's options toggle, the client adds the ticked options' items into
# one [[meal=...]] tag, and that tag is queued as one meal without the model.

def names(conn, *ids):
    return [conn.execute('SELECT name FROM foods WHERE id = ?', (i,)).fetchone()['name'] for i in ids]


def test_only_the_meal_picker_is_multi_select(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats, banana, egg = foods(conn)
    eat(conn, ago(1, TODAY), 'breakfast', (oats, 60), (banana, 120))

    card = cards.meal_picker(conn, 1, 'breakfast', TODAY)

    assert card['multi'] is True and card['meal'] == 'breakfast' and card['date'] == TODAY
    first = card['options'][0]
    assert first['items'] == [{'food_id': oats, 'name': names(conn, oats)[0], 'grams': 60},
                              {'food_id': banana, 'name': names(conn, banana)[0], 'grams': 120}]
    skip = card['options'][-1]
    assert skip['single'] is True and 'items' not in skip
    assert 'multi' not in cards.sleep_card(conn, 1, TODAY)
    assert 'multi' not in (cards.workout_picker(conn, 1, TODAY) or {})


def test_a_tag_with_the_same_food_twice_is_one_amount():
    assert cards.meal_tag_items('5:60,9:120,5:30.5') == [(5, 90.5), (9, 120.0)]


def test_three_picked_options_are_one_meal_and_need_no_model(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    oats, banana, egg = foods(conn)
    fake = use_fake(monkeypatch)
    oat_name, banana_name, egg_name = names(conn, oats, banana, egg)
    day = date.today().isoformat()

    # Oats appears in two picked options: one row of 90 g, not two.
    message = (f'Breakfast: {oat_name} 90 g, {banana_name} 120 g, {egg_name} 100 g '
               f'[[meal=breakfast date={day} items={oats}:90,{banana}:120,{egg}:100]]')
    events = sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))

    assert fake.calls == 0
    done = next(e for e in events if e['type'] == 'done')
    assert [action['type'] for action in done['queued']] == ['meal']
    assert [(i['food_id'], i['grams']) for i in done['queued'][0]['items']] == [
        (oats, 90), (banana, 120), (egg, 100)]
    assert any(e['type'] == 'applied' for e in events)
    rows = conn.execute('SELECT food_id, grams FROM food_entries WHERE user_id = 1 AND date = ? '
                        'AND meal = ? ORDER BY position', (day, 'breakfast')).fetchall()
    assert [(r['food_id'], r['grams']) for r in rows] == [(oats, 90), (banana, 120), (egg, 100)]
    assert card_of(events)['id'].startswith('meal-lunch-')


def test_duplicates_in_the_tag_itself_are_summed(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    oats, banana, _ = foods(conn)
    fake = use_fake(monkeypatch)
    oat_name, banana_name = names(conn, oats, banana)
    day = date.today().isoformat()

    message = (f'Breakfast: {oat_name} 60 g, {banana_name} 120 g, {oat_name} 30 g '
               f'[[meal=breakfast date={day} items={oats}:60,{banana}:120,{oats}:30]]')
    events = sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))

    assert fake.calls == 0
    done = next(e for e in events if e['type'] == 'done')
    assert [(i['food_id'], i['grams']) for i in done['queued'][0]['items']] == [(oats, 90), (banana, 120)]


def test_typed_extras_go_to_the_model_with_the_tag(client, app_module, monkeypatch):
    """Something typed beside the ticks still counts: the model adds it to the same meal."""
    register(client)
    conn = app_module.get_db_connection()
    oats, banana, _ = foods(conn)
    oat_name, banana_name = names(conn, oats, banana)
    day = date.today().isoformat()
    fake = use_fake(monkeypatch, turn(text='Adding breakfast.'))

    message = (f'Breakfast: {oat_name} 60 g, {banana_name} 120 g and also a black coffee '
               f'[[meal=breakfast date={day} items={oats}:60,{banana}:120]]')
    sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))

    assert fake.calls == 1
    assert 'and also a black coffee' in json.dumps(fake.last_request['input'])
    assert cards.meal_tap(conn, 1, message) is None


def test_a_tag_for_a_food_that_is_not_theirs_is_left_to_the_model(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    assert cards.meal_tap(conn, 1, f'Breakfast: Mystery 10 g [[meal=breakfast date={TODAY} items=999999:10]]') is None
