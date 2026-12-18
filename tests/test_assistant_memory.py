"""What Pulse remembers: memories, the journal index, and who can see them.

The isolation tests are the ones that matter. Every memory and every journal
entry is one person's, and no tool, endpoint or edited payload may reach
another person's - not to read it, not to search it, not to change it.
Everything else is the feature working; those are the feature being safe.

No test reaches a provider: extraction runs against a scripted fake client.
"""
import json
from datetime import date, timedelta

import assistant.agent as agent
import assistant.memory as memory
import assistant.tools as tools
import memory_api
from conftest import login, register
from test_assistant_api import FakeClient, call, drain, sse, turn, use_fake


def user_id_of(client):
    return client.get('/api/current-user').get_json()['user_id']


def two_people(client):
    """alice and mallory, each with a memory and a journal entry. Ends as alice."""
    register(client, username='alice')
    alice = user_id_of(client)
    client.put('/api/lifestyle/2026-10-05', json={'journal': 'Alice felt stressed about the exam.'})
    client.post('/api/memories', json={'text': 'Vegetarian.', 'kind': 'fact'})
    client.post('/logout')

    register(client, username='mallory')
    mallory = user_id_of(client)
    client.put('/api/lifestyle/2026-10-05', json={'journal': 'Mallory secret: stressed about money.'})
    secret = client.post('/api/memories', json={'text': 'Mallory hides a secret stash of chocolate.',
                                                'kind': 'preference'}).get_json()
    client.post('/logout')
    login(client, 'alice')
    return alice, mallory, secret['id']


def ctx_for(app_module, user_id, today='2026-12-17'):
    return tools.ToolContext(app_module.get_db_connection(), user_id, today=today)


# --- the migration ------------------------------------------------------------------

def test_migration_applies_to_an_existing_database_and_indexes_old_journals(client, app_module):
    """A box that has run every migration up to 031 gets 032 on the next boot,
    and the journals already written become searchable."""
    register(client)
    conn = app_module.get_db_connection()
    # Put the database back as it was before 032.
    for trigger in ('journal_fts_insert', 'journal_fts_update', 'journal_fts_delete'):
        conn.execute(f'DROP TRIGGER IF EXISTS {trigger}')
    for table in ('journal_fts', 'ai_memories', 'ai_memory_scans'):
        conn.execute(f'DROP TABLE IF EXISTS {table}')
    conn.execute("DELETE FROM schema_migrations WHERE version = '032_ai_memory'")
    conn.execute("INSERT INTO lifestyle_days (user_id, date, journal) "
                 "VALUES (1, '2026-10-01', 'Long run by the river, felt strong.')")
    conn.commit()
    conn.close()

    app_module.init_db()

    conn = app_module.get_db_connection()
    assert conn.execute("SELECT 1 FROM schema_migrations WHERE version = '032_ai_memory'").fetchone()
    assert conn.execute('SELECT COUNT(*) FROM ai_memories').fetchone()[0] == 0
    found = memory.search_journal(conn, 1, 'river')
    assert [entry['date'] for entry in found['entries']] == ['2026-10-01']


# --- the context block ------------------------------------------------------------

def test_the_context_block_is_capped_and_pinned_first(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    for index in range(40):
        memory.add(conn, 1, f'Memory number {index} about a fairly ordinary preference '
                            f'that takes up a little room.', kind='preference')
    pinned_id, _ = memory.add(conn, 1, 'Allergic to peanuts.', kind='fact')
    memory.update(conn, 1, pinned_id, pinned=True)
    # Suggestions are never used until kept.
    memory.add(conn, 1, 'Probably likes kale.', source='inferred', status='suggested')

    block = memory.context_block(conn, 1)
    lines = [line for line in block.splitlines() if line.startswith('- ')]

    assert memory.estimate_tokens(block) <= memory.CONTEXT_MAX_TOKENS
    assert 0 < len(lines) <= memory.CONTEXT_MAX_ITEMS
    assert lines[0] == f'- [m{pinned_id}] Allergic to peanuts. (fact)'
    assert 'kale' not in block


def test_memories_ride_in_the_first_input_message_never_in_instructions(client, app_module):
    """The instructions are the cached prefix. They stay identical for everyone."""
    two_people(client)
    conn = app_module.get_db_connection()

    sent = []
    for user_id in (1, 2):
        fake = FakeClient(turn(text='ok'))
        drain(agent.run_turn(conn, user_id, [], 'hello', client=fake, today='2026-12-17'))
        sent.append(fake.last_request)

    assert sent[0]['instructions'] == sent[1]['instructions']
    assert 'Vegetarian' not in sent[0]['instructions']
    first = sent[0]['input'][0]
    assert first['role'] == 'developer' and 'Vegetarian.' in first['content']
    assert 'chocolate' in sent[1]['input'][0]['content']
    assert 'chocolate' not in json.dumps(sent[0]['input'])


def test_no_memories_means_no_extra_message(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='ok'))
    drain(agent.run_turn(conn, 1, [], 'hello', client=fake))
    # The date block always leads (workstream E); with nothing remembered it
    # is the only thing in that first message.
    sent = fake.last_request['input']
    assert sent[0]['role'] == 'developer' and 'remember' not in sent[0]['content'].lower()
    assert sent[-1] == {'role': 'user', 'content': 'hello'}


# --- remember and forget, through a real turn --------------------------------------

def chat(client, message):
    return sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))


def test_remember_saves_at_the_end_of_the_turn_and_undo_takes_it_back(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch,
             turn(calls=[call('remember', {'text': 'Trains before work.', 'kind': 'routine'})]),
             turn(text='Noted.'))

    events = chat(client, 'I always train before work')

    applied = next(e for e in events if e['type'] == 'applied')
    action = applied['actions'][0]
    assert action['type'] == 'remember' and action['undoable'] is True
    assert action['target']['path'].startswith('/settings/memory')
    stored = client.get('/api/memories').get_json()['memories']
    assert [(m['text'], m['source'], m['status']) for m in stored] == [
        ('Trains before work.', 'said', 'confirmed')]

    assert client.post(f'/api/assistant/actions/{action["id"]}/undo').status_code == 200
    assert client.get('/api/memories').get_json()['memories'] == []


def test_saying_a_suggestion_confirms_it_and_undo_puts_the_suggestion_back(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    memory_id, _ = memory.add(conn, 1, 'Vegetarian.', source='inferred', status='suggested')
    ctx = ctx_for(app_module, 1)

    tools.TOOLS['remember']['handler'](ctx, text='vegetarian', kind='fact')
    action = dict(ctx.queued[0])
    from assistant import actions as action_log
    message = tools.apply_action(ctx, action)
    action_id = action_log.record(ctx.conn, 1, action, message, ctx.effect)

    assert memory.get(conn, 1, memory_id)['status'] == 'confirmed'
    action_log.undo(ctx.conn, 1, action_id)
    assert memory.get(conn, 1, memory_id)['status'] == 'suggested'


def test_forget_by_words_and_undo_restores_it(client, app_module, monkeypatch):
    register(client)
    client.post('/api/memories', json={'text': 'Hates running.', 'kind': 'dislike'})
    use_fake(monkeypatch,
             turn(calls=[call('forget', {'memory_id': None, 'text': 'running'})]),
             turn(text='Forgotten.'))

    action = next(e for e in chat(client, 'forget that I hate running')
                  if e['type'] == 'applied')['actions'][0]
    assert client.get('/api/memories').get_json()['memories'] == []

    client.post(f'/api/assistant/actions/{action["id"]}/undo')
    assert [m['text'] for m in client.get('/api/memories').get_json()['memories']] == ['Hates running.']


def test_forget_asks_when_several_memories_match(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    memory.add(conn, 1, 'Eats oats for breakfast.')
    memory.add(conn, 1, 'Eats eggs for breakfast at weekends.')
    ctx = ctx_for(app_module, 1)

    result = tools.TOOLS['forget']['handler'](ctx, memory_id=None, text='breakfast')

    assert result['queued'] is False and len(result['candidates']) == 2
    assert ctx.queued == []


# --- recall and the journal ---------------------------------------------------------

def test_recall_finds_by_word_and_marks_it_used(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    memory.add(conn, 1, 'Left knee hurts on long runs.', kind='fact')
    memory.add(conn, 1, 'Likes spicy food.', kind='preference')

    found = tools.TOOLS['recall']['handler'](ctx_for(app_module, 1), query='knee pain')

    assert [item['text'] for item in found['memories']] == ['Left knee hurts on long runs.']
    assert conn.execute("SELECT last_used_at FROM ai_memories WHERE text LIKE 'Left knee%'").fetchone()[0]


def test_search_journal_uses_stems_dates_and_follows_edits(client, app_module):
    register(client)
    client.put('/api/lifestyle/2026-10-03', json={'journal': 'Stressful week at work, slept badly.'})
    client.put('/api/lifestyle/2026-11-12', json={'journal': 'Calm day. Less stress than usual.'})
    client.put('/api/lifestyle/2026-11-13', json={'water_ml': 1500})
    search = tools.TOOLS['search_journal']['handler']
    ctx = ctx_for(app_module, 1)

    everything = search(ctx, query='stress', **{'from': None, 'to': None})
    october = search(ctx, query='stress', **{'from': '2026-10-01', 'to': '2026-10-31'})
    assert {entry['date'] for entry in everything['entries']} == {'2026-10-03', '2026-11-12'}
    assert [entry['date'] for entry in october['entries']] == ['2026-10-03']
    assert '[' in october['entries'][0]['excerpt']

    # Editing the journal re-indexes it; a water-only update does not lose it.
    client.put('/api/lifestyle/2026-10-03', json={'journal': 'A quiet week.'})
    client.put('/api/lifestyle/2026-11-12', json={'water_ml': 2000})
    again = search(ctx, query='stress', **{'from': None, 'to': None})
    assert [entry['date'] for entry in again['entries']] == ['2026-11-12']


def test_search_journal_treats_fts_syntax_as_text(client, app_module):
    register(client)
    client.put('/api/lifestyle/2026-10-03', json={'journal': 'Ran 5k NEAR the park.'})
    search = tools.TOOLS['search_journal']['handler']
    ctx = ctx_for(app_module, 1)

    for nasty in ('"', 'NEAR(', 'park OR', 'journal:park', '-park', '*', 'park"; DROP TABLE x; --'):
        result = search(ctx, query=nasty, **{'from': None, 'to': None})
        assert isinstance(result['entries'], list)
    assert search(ctx, query='park', **{'from': None, 'to': None})['entries']


# --- isolation: alice can never reach mallory --------------------------------------

def test_alice_cannot_read_or_search_mallorys_memories_or_journal(client, app_module):
    alice, mallory, _ = two_people(client)
    ctx = ctx_for(app_module, alice)

    listed = client.get('/api/memories').get_json()['memories']
    recalled = tools.TOOLS['recall']['handler'](ctx, query='secret chocolate stash')
    searched = tools.TOOLS['search_journal']['handler'](ctx, query='Mallory secret money',
                                                         **{'from': None, 'to': None})
    block = memory.context_block(ctx.conn, alice)

    assert [m['text'] for m in listed] == ['Vegetarian.']
    assert recalled['memories'] == []
    assert all('Mallory' not in entry['excerpt'] for entry in searched['entries'])
    assert 'chocolate' not in block
    assert [e['date'] for e in tools.TOOLS['search_journal']['handler'](
        ctx, query='stressed', **{'from': None, 'to': None})['entries']] == ['2026-10-05']
    assert len(tools.TOOLS['search_journal']['handler'](
        ctx, query='stressed', **{'from': None, 'to': None})['entries']) == 1


def test_alice_cannot_change_mallorys_memories_through_any_endpoint(client, app_module):
    _, mallory, secret = two_people(client)

    assert client.put(f'/api/memories/{secret}', json={'text': 'hacked'}).status_code == 404
    assert client.put(f'/api/memories/{secret}', json={'pinned': True}).status_code == 404
    assert client.put(f'/api/memories/{secret}', json={'status': 'dismissed'}).status_code == 404
    assert client.delete(f'/api/memories/{secret}').status_code == 404
    assert client.post('/api/memories/forget-all', json={'confirm': True}).get_json()['forgotten'] == 1

    conn = app_module.get_db_connection()
    row = conn.execute('SELECT * FROM ai_memories WHERE id = ?', (secret,)).fetchone()
    assert row['text'] == 'Mallory hides a secret stash of chocolate.'
    assert row['status'] == 'confirmed' and row['pinned'] == 0


def test_alice_cannot_forget_mallorys_memory_through_a_tool_or_an_edited_card(client, app_module):
    alice, _, secret = two_people(client)
    ctx = ctx_for(app_module, alice)

    try:
        tools.TOOLS['forget']['handler'](ctx, memory_id=secret, text=None)
        raised = False
    except tools.ToolError:
        raised = True
    assert raised
    assert tools.TOOLS['forget']['handler'](ctx, memory_id=None, text='chocolate stash')['queued'] is False

    # The card comes back from the browser and may be edited: the id is
    # checked again when it is applied.
    try:
        tools.apply_action(ctx, {'type': 'forget', 'memory_id': secret, 'summary': 'x'})
        raised = False
    except tools.ToolError:
        raised = True
    assert raised
    assert ctx.conn.execute('SELECT 1 FROM ai_memories WHERE id = ?', (secret,)).fetchone()


def test_alices_extraction_cannot_read_mallorys_conversation(client, app_module):
    alice, mallory, _ = two_people(client)
    conn = app_module.get_db_connection()
    conversation = conn.execute("INSERT INTO ai_conversations (user_id, status) VALUES (?, 'closed')",
                                (mallory,)).lastrowid
    conn.commit()
    fake = FakeClient()

    assert memory.extract_from_conversation(conn, alice, conversation, client=fake) == []
    assert fake.calls == 0


# --- noticing: extraction and patterns ---------------------------------------------

def suggestion(memories):
    return turn(calls=[call('suggest_memories', {'memories': memories})], input_tokens=1300,
                output_tokens=150)


def finished_conversation(conn, user_id, lines):
    conversation = conn.execute("INSERT INTO ai_conversations (user_id, status) VALUES (?, 'closed')",
                                (user_id,)).lastrowid
    for role, text in lines:
        conn.execute('INSERT INTO ai_messages (conversation_id, role, content) VALUES (?, ?, ?)',
                     (conversation, role, json.dumps(text)))
    conn.commit()
    return conversation


TALK = [
    ('user', "I'm vegetarian but I do eat eggs, log my breakfast"),
    ('assistant', 'Adding eggs on toast.'),
    ('user', 'I usually train before work, around 6am, so breakfast is after'),
    ('assistant', 'Noted.'),
]


def test_extraction_suggests_at_most_three_with_real_evidence(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    conversation = finished_conversation(conn, 1, TALK)
    fake = FakeClient(suggestion([
        {'kind': 'fact', 'text': 'Vegetarian; eats eggs.', 'evidence': "I'm vegetarian but I do eat eggs", 'confidence': 0.9},
        {'kind': 'routine', 'text': 'Trains before work.', 'evidence': 'I usually train before work', 'confidence': 0.8},
        # Never said: dropped.
        {'kind': 'dislike', 'text': 'Dislikes fish.', 'evidence': 'I really dislike fish', 'confidence': 0.6},
        {'kind': 'routine', 'text': 'Eats breakfast after training.', 'evidence': 'so breakfast is after', 'confidence': 0.7},
        {'kind': 'fact', 'text': 'Wakes at 6am.', 'evidence': 'around 6am', 'confidence': 0.5},
    ]))

    created = memory.extract_from_conversation(conn, 1, conversation, client=fake)

    assert fake.calls == 1 and len(created) == 3
    rows = conn.execute('SELECT * FROM ai_memories WHERE user_id = 1').fetchall()
    assert {row['status'] for row in rows} == {'suggested'}
    assert {row['source'] for row in rows} == {'inferred'}
    assert 'Dislikes fish.' not in {row['text'] for row in rows}
    assert all(row['evidence'] for row in rows)
    request = fake.last_request
    assert request['model'] == memory.config.EXTRACTION_MODEL and request['store'] is False
    usage_row = conn.execute("SELECT * FROM ai_usage WHERE feature = 'memory'").fetchone()
    assert usage_row['input_tokens'] == 1300 and usage_row['estimated_cost_usd'] > 0

    # Suggestions are not used until kept.
    assert memory.context_block(conn, 1) == ''
    # Scanned once: a second pass costs nothing.
    assert memory.extract_from_conversation(conn, 1, conversation, client=fake) == []
    assert fake.calls == 1


def test_extraction_skips_short_conversations_and_respects_the_budget(client, app_module, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient()
    short = finished_conversation(conn, 1, [('user', 'log oats'), ('assistant', 'Done.')])
    assert memory.extract_from_conversation(conn, 1, short, client=fake) == []

    long = finished_conversation(conn, 1, TALK)
    monkeypatch.setattr(memory.usage, 'check_budget', lambda conn, user_id: (False, 'over'))
    assert memory.extract_from_conversation(conn, 1, long, client=fake) == []
    assert fake.calls == 0
    # Not marked scanned, so it is read once there is budget again.
    assert memory.pending_conversations(conn, 1) == [long]


def test_new_chat_sweeps_the_finished_conversation(client, app_module, monkeypatch):
    register(client)
    monkeypatch.setattr(memory_api, '_dispatch', lambda job: job())
    fake = use_fake(monkeypatch,
                    turn(text='Adding eggs.'), turn(text='Noted.'),
                    suggestion([{'kind': 'fact', 'text': 'Vegetarian; eats eggs.',
                                 'evidence': "I'm vegetarian but I do eat eggs", 'confidence': 0.9}]))
    chat(client, "I'm vegetarian but I do eat eggs, log my breakfast")
    chat(client, 'I usually train before work, around 6am')

    client.post('/api/assistant/conversation/reset', json={})

    assert fake.calls == 3
    suggested = [m for m in client.get('/api/memories').get_json()['memories'] if m['status'] == 'suggested']
    assert [m['text'] for m in suggested] == ['Vegetarian; eats eggs.']


def test_a_weekday_breakfast_habit_is_suggested_by_sql_and_stays_dismissed(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    oats = conn.execute("SELECT id, name FROM foods WHERE name LIKE '%Oat%' LIMIT 1").fetchone()
    today = '2026-12-17'  # a Thursday
    for day in memory._weekdays_back(today, 7)[:5]:
        conn.execute("INSERT INTO food_entries (user_id, date, meal, food_id, grams) "
                     "VALUES (1, ?, 'breakfast', ?, 80)", (day, oats['id']))
    conn.commit()

    created = memory.detect_patterns(conn, 1, today)
    assert len(created) == 1
    item = client.get('/api/memories').get_json()['memories'][0]
    assert item['text'] == f'Usually has {oats["name"]} for breakfast on weekdays.'
    assert item['status'] == 'suggested' and '5 of the last 7' in item['evidence']

    client.put(f'/api/memories/{item["id"]}', json={'status': 'dismissed'})
    assert memory.detect_patterns(conn, 1, today) == []
    assert client.get('/api/memories').get_json()['memories'] == []


def test_regular_training_days_are_suggested(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    monday = date(2026, 12, 14)
    for weeks in range(3):
        conn.execute("INSERT INTO workout_sessions (user_id, date, name) VALUES (1, ?, 'Gym')",
                     ((monday - timedelta(weeks=weeks)).isoformat(),))
    conn.commit()
    memory.detect_patterns(conn, 1, '2026-12-17')
    texts = [row['text'] for row in conn.execute('SELECT text FROM ai_memories')]
    assert texts == ['Usually trains on Mondays.']


# --- the page's endpoints, and leaving --------------------------------------------

def test_the_page_can_edit_pin_keep_and_forget_everything(client, app_module):
    register(client)
    created = client.post('/api/memories', json={'text': 'Likes  oats ', 'kind': 'preference'})
    assert created.status_code == 201 and created.get_json()['text'] == 'Likes oats'
    assert created.get_json()['source'] == 'manual'
    memory_id = created.get_json()['id']

    edited = client.put(f'/api/memories/{memory_id}', json={'text': 'Likes oats with honey', 'pinned': True})
    assert edited.get_json()['text'] == 'Likes oats with honey' and edited.get_json()['pinned'] is True
    assert client.put(f'/api/memories/{memory_id}', json={'kind': 'nonsense'}).status_code == 400
    assert client.post('/api/memories', json={'text': ''}).status_code == 400
    assert client.post('/api/memories', json={'text': 'x' * 300}).status_code == 400

    assert client.post('/api/memories/forget-all', json={}).status_code == 400
    assert client.post('/api/memories/forget-all', json={'confirm': True}).get_json()['forgotten'] == 1
    assert client.get('/api/memories').get_json()['memories'] == []


def test_the_endpoints_need_a_session(client):
    assert client.get('/api/memories').status_code in (302, 401)


def test_deleting_an_account_removes_its_memories_and_journal_index(client, app_module):
    register(client, username='owner')
    client.post('/logout')
    register(client, username='bob')
    bob = user_id_of(client)
    client.put('/api/lifestyle/2026-10-05', json={'journal': 'Bob private thoughts.'})
    client.post('/api/memories', json={'text': 'Bob is vegan.'})
    conn = app_module.get_db_connection()
    finished_conversation(conn, bob, TALK)
    conn.execute('INSERT INTO ai_memory_scans (conversation_id, user_id) VALUES (999, ?)', (bob,))
    conn.commit()
    client.post('/logout')
    login(client, 'owner')

    assert client.delete(f'/api/admin/users/{bob}').get_json()['success'] is True

    for table in ('ai_memories', 'ai_memory_scans'):
        assert conn.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id = ?', (bob,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM journal_fts WHERE journal_fts MATCH 'private'").fetchone()[0] == 0
