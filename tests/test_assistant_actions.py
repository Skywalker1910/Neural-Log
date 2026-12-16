"""What the assistant changed: the log, undo, held deletions and model cards.

The assistant applies what it hears without a Save button, so these are the
guarantees that make that acceptable. Every applied change is logged with the
rows it touched, can be taken back in one call, and is counted as corrected
when the person changes it afterwards. A deletion never applies without a tap.
"""
import json

import assistant.actions as actions
import assistant.agent as agent
from conftest import register
from test_assistant_api import FakeClient, call, food_id, sse, turn, use_fake


def meal_call(conn, grams=80):
    return call('propose_meal', {
        'date': None, 'meal': 'breakfast',
        'items': [{'food_id': food_id(conn), 'name': 'Oats', 'grams': grams}],
    })


def chat(client, message='I had oats', **extra):
    return sse(client.post('/api/assistant/chat',
                           json={'message': message, 'auto_apply': True, **extra}))


def count(conn, table):
    return conn.execute(f'SELECT COUNT(*) AS n FROM {table}').fetchone()['n']


# --- applying and logging -----------------------------------------------------------

def test_an_applied_meal_is_logged_with_its_rows_and_its_page(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='Adding 80 g of oats.'))

    events = chat(client)

    applied = next(e for e in events if e['type'] == 'applied')
    action = applied['actions'][0]
    entry_id = conn.execute('SELECT id FROM food_entries').fetchone()['id']
    assert action['type'] == 'meal' and action['undoable'] is True
    assert action['entities'] == [{'table': 'food_entries', 'id': entry_id}]
    assert action['target']['label'] == 'Nutrition'
    assert action['target']['path'].startswith('/nutrition?date=')
    assert f'highlight=food_entries:{entry_id}' in action['target']['path']
    assert not any(e['type'] == 'proposal' for e in events)

    day = action['date']
    entries = client.get(f'/api/nutrition/{day}').get_json()['entries']
    assert entries[0]['via_assistant'] is True


def test_undo_removes_what_was_created_and_only_once(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    action_id = next(e for e in chat(client) if e['type'] == 'applied')['actions'][0]['id']

    response = client.post(f'/api/assistant/actions/{action_id}/undo')

    assert response.status_code == 200
    assert response.get_json()['action']['status'] == 'undone'
    assert count(conn, 'food_entries') == 0
    again = client.post(f'/api/assistant/actions/{action_id}/undo')
    assert again.status_code == 400


def test_a_manual_edit_counts_as_a_correction_and_blocks_undo(client, app_module, monkeypatch):
    """Undo after an edit would silently throw the edit away."""
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    action_id = next(e for e in chat(client) if e['type'] == 'applied')['actions'][0]['id']
    entry_id = conn.execute('SELECT id FROM food_entries').fetchone()['id']

    client.put(f'/api/nutrition/entries/{entry_id}', json={'grams': 60})

    row = conn.execute('SELECT corrections, last_correction_source FROM ai_actions WHERE id = ?',
                       (action_id,)).fetchone()
    assert row['corrections'] == 1 and row['last_correction_source'] == 'manual'
    assert client.post(f'/api/assistant/actions/{action_id}/undo').status_code == 400


def test_a_row_the_assistant_never_wrote_is_not_a_correction(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    day = '2026-12-01'
    client.post(f'/api/nutrition/{day}/entries',
                json={'food_id': food_id(conn), 'grams': 50, 'meal': 'lunch'})
    entry_id = conn.execute('SELECT id FROM food_entries').fetchone()['id']

    assert actions.note_change(conn, 1, 'food_entries', entry_id) == 0


def test_undo_of_a_merge_puts_the_old_values_back(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    day = agent.tools._date.today().isoformat()
    client.put(f'/api/lifestyle/{day}', json={'water_ml': 1000, 'steps': 4000})
    use_fake(monkeypatch, turn(calls=[call('propose_lifestyle', {
        'date': None, 'water_ml': 2500, 'steps': None, 'mood': None})]), turn(text='ok'))

    action_id = next(e for e in chat(client, 'I drank 2.5 l') if e['type'] == 'applied')['actions'][0]['id']
    assert conn.execute('SELECT water_ml FROM lifestyle_days').fetchone()['water_ml'] == 2500

    client.post(f'/api/assistant/actions/{action_id}/undo')
    row = conn.execute('SELECT water_ml, steps FROM lifestyle_days').fetchone()
    assert (row['water_ml'], row['steps']) == (1000, 4000)


# --- deletions wait for a tap ---------------------------------------------------------

def test_a_deletion_is_held_for_confirmation_and_can_be_undone(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    chat(client)
    entry_id = conn.execute('SELECT id FROM food_entries').fetchone()['id']

    use_fake(monkeypatch, turn(calls=[call('propose_delete', {'kind': 'food_entry', 'id': entry_id})]),
             turn(text='Ready to confirm.'))
    events = chat(client, 'remove the oats')

    assert not any(e['type'] == 'applied' for e in events)
    proposal = next(e for e in events if e['type'] == 'proposal')
    assert proposal['actions'][0]['type'] == 'delete'
    assert count(conn, 'food_entries') == 1

    applied = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply', json={}).get_json()
    assert applied['success'] is True and count(conn, 'food_entries') == 0
    # The meal's own action now counts as corrected by the assistant.
    sources = [row['last_correction_source'] for row in conn.execute(
        "SELECT last_correction_source FROM ai_actions WHERE action_type = 'meal'")]
    assert sources == ['assistant']

    delete_id = applied['actions'][0]['id']
    client.post(f'/api/assistant/actions/{delete_id}/undo')
    assert conn.execute('SELECT id FROM food_entries').fetchone()['id'] == entry_id


def test_mixed_turn_applies_the_edit_and_holds_the_delete(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    chat(client)
    use_fake(monkeypatch, turn(calls=[meal_call(conn, grams=40)]), turn(text='ok'))
    chat(client, 'and more oats')
    first, second = [row['id'] for row in conn.execute('SELECT id FROM food_entries ORDER BY id')]

    use_fake(monkeypatch, turn(calls=[
        call('propose_edit_food_entry', {'entry_id': first, 'grams': 60, 'meal': None, 'food_id': None}, 'c1'),
        call('propose_delete', {'kind': 'food_entry', 'id': second}, 'c2'),
    ]), turn(text='ok'))
    events = chat(client, 'make the first 60 g and drop the second')

    assert next(e for e in events if e['type'] == 'applied')['actions'][0]['type'] == 'edit_food_entry'
    assert next(e for e in events if e['type'] == 'proposal')['actions'][0]['type'] == 'delete'
    assert conn.execute('SELECT grams FROM food_entries WHERE id = ?', (first,)).fetchone()['grams'] == 60
    assert count(conn, 'food_entries') == 2


def test_undo_respects_another_users_rows(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    action_id = next(e for e in chat(client) if e['type'] == 'applied')['actions'][0]['id']

    try:
        actions.undo(conn, 2, action_id)
    except actions.UndoRefused:
        pass
    else:
        raise AssertionError('another user undid my action')
    assert count(conn, 'food_entries') == 1


# --- cards the model chooses ------------------------------------------------------------

CARD = {
    'kind': 'choice', 'topic': 'nutrition', 'title': 'What was breakfast?', 'prompt': '',
    'options': [{'label': 'Oats', 'detail': '4 times this week'},
                {'label': 'Eggs on toast', 'detail': None}],
    'fields': None, 'allow_other': True, 'submit_label': None,
}


def test_a_card_ends_the_turn_and_reaches_the_client(client, app_module, monkeypatch):
    register(client)
    fake = use_fake(monkeypatch, turn(calls=[call('present_card', CARD)]),
                    turn(text='should not be reached'))

    events = sse(client.post('/api/assistant/chat', json={'message': 'log breakfast'}))

    assert fake.calls == 1
    card = next(e['card'] for e in events if e['type'] == 'input_card')
    assert card['source'] == 'model' and card['mode'] == 'choice'
    assert [option['label'] for option in card['options']] == ['Oats', 'Eggs on toast']
    assert card['allow_other'] is True
    # Remembered as the question, so the next answer has context.
    conn = app_module.get_db_connection()
    last = conn.execute("SELECT content FROM ai_messages WHERE role = 'assistant' "
                        'ORDER BY id DESC LIMIT 1').fetchone()
    assert 'What was breakfast?' in json.loads(last['content'])


def test_a_form_card_keeps_only_known_field_types(client, app_module):
    register(client)
    ctx = agent.tools.ToolContext(app_module.get_db_connection(), 1)
    agent.tools.present_card(ctx, kind='form', topic='learning', title='Plan details', prompt='',
                             options=None, allow_other=False, submit_label=None, fields=[
                                 {'id': 'x', 'label': 'Hours a week', 'type': 'slider', 'required': True,
                                  'placeholder': None, 'min': 1, 'max': 20, 'step': 1, 'unit': 'h'},
                                 {'id': 'y', 'label': 'How confident?', 'type': 'rating', 'required': False,
                                  'placeholder': None, 'min': None, 'max': None, 'step': None, 'unit': None},
                             ])

    fields = ctx.card['fields']
    assert [field['type'] for field in fields] == ['slider', 'rating']
    assert (fields[1]['min'], fields[1]['max']) == (1, 5)


def test_a_choice_card_needs_options(app_module, client):
    register(client)
    ctx = agent.tools.ToolContext(app_module.get_db_connection(), 1)
    try:
        agent.tools.present_card(ctx, kind='choice', topic='general', title='Pick', prompt='',
                                 options=[{'label': 'Only one', 'detail': None}], fields=None,
                                 allow_other=False, submit_label=None)
    except agent.tools.ToolError:
        return
    raise AssertionError('a one-option card was accepted')


# --- the measure ---------------------------------------------------------------------------

def test_admin_report_counts_undone_and_corrected(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    conn.execute('UPDATE users SET is_admin = 1 WHERE id = 1')
    conn.commit()
    use_fake(monkeypatch, turn(calls=[meal_call(conn)]), turn(text='ok'))
    action_id = next(e for e in chat(client) if e['type'] == 'applied')['actions'][0]['id']
    client.post(f'/api/assistant/actions/{action_id}/undo')

    report = client.get('/api/admin/ai-actions').get_json()

    meal = next(item for item in report['types'] if item['type'] == 'meal')
    assert meal['applied'] == 1 and meal['undone'] == 1 and meal['revision_rate'] == 1.0
