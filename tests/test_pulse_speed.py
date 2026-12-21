"""Speed, cost and quality: the router, the cache prefix, prefetch, streaming
and traces, all against fake providers.

The test that protects the bill is `test_the_cached_prefix_is_identical_for_
two_people_on_two_days`. The provider discounts a repeated prefix by about 90%,
and that discount is shared by everyone only while the instructions and tool
schema carry nothing personal. One stray f-string in the prompt and every
account warms its own copy every day.
"""
import json
from types import SimpleNamespace

import pytest

import assistant.agent as agent
import assistant.config as config
import assistant.context as context
import assistant.router as router
import assistant.traces as traces
from conftest import assert_admin_only, register
from test_assistant_api import FakeClient, call, drain, food_id, sse, turn, use_fake


# --- the router ------------------------------------------------------------------

@pytest.mark.parametrize('message, tier, reason', [
    ('2 eggs for breakfast', 'luna', 'rule:simple_log'),
    ('bowl of oats and a banana', 'luna', 'rule:simple_log'),
    ('slept 11:30 to 6:45', 'luna', 'rule:simple_log'),
    ('I had a coffee', 'luna', 'rule:simple_log'),
    ('10000 steps', 'luna', 'rule:simple_log'),
    ('what did I eat today?', 'luna', 'rule:simple_read'),
    ('hi', 'luna', 'rule:smalltalk'),
    ('make that 60 g', 'terra', 'rule:correction'),
    ('delete yesterday\'s run', 'terra', 'rule:correction'),
    ('it was lunch, not breakfast', 'terra', 'rule:correction'),
    ('plan two weeks of Spanish', 'terra', 'rule:judgement'),
    ('how am I doing this week?', 'terra', 'rule:judgement'),
    ('suggest a protein-rich dinner', 'terra', 'rule:judgement'),
    ('x' * 300, 'terra', 'rule:long'),
    ('Breakfast [[meal=breakfast date=2026-12-17 items=12:80]]', 'luna', 'rule:card_tap'),
    ('Nothing for lunch [[skip meal=lunch date=2026-12-17]]', 'luna', 'rule:card_tap'),
    ('Spanish [[plan subject=Spanish details=1]]', 'terra', 'rule:generation_tap'),
    ('Quiz [[quiz topic=3]]', 'terra', 'rule:generation_tap'),
    ('Something [[mystery x=1]]', 'terra', 'rule:unknown_tag'),
])
def test_rules_route_the_obvious_cases_without_a_request(message, tier, reason):
    decided = router.rules(message)
    assert (decided.tier, decided.reason) == (tier, reason)


def test_rules_leave_the_unclear_to_the_classifier():
    assert router.rules('yes') is None
    assert router.rules('the usual') is None


def test_a_checkin_is_always_judgement():
    assert router.rules('8 hours', feature='today').tier == 'terra'
    # ...except a tapped meal card, which only copies ids into a form.
    assert router.rules('[[meal=lunch date=2026-12-17 items=1:100]]', feature='today').tier == 'luna'


def test_sol_is_used_only_when_switched_on(monkeypatch):
    message = 'Plan [[plan subject=Maths details=1]]'
    assert router.rules(message).tier == 'terra'
    monkeypatch.setattr(config, 'SOL_ENABLED', True)
    decided = router.rules(message)
    assert (decided.tier, decided.reason) == ('sol', 'rule:heavy_generation')
    assert decided.model == config.MODEL_TIERS['sol']


def test_the_router_switched_off_is_terra_for_everything(monkeypatch):
    monkeypatch.setattr(config, 'ROUTER_ENABLED', False)
    assert router.route('2 eggs for breakfast').tier == 'terra'


def test_escalation_only_goes_up():
    luna = router.Route('luna', 'rule:simple_log', 'log')
    up = router.escalate(luna, 'tool_error')
    assert (up.tier, up.reason) == ('terra', 'rule:simple_log+escalated:tool_error')
    assert router.escalate(up, 'again') is up
    sol = router.Route('sol', 'rule:heavy_generation', 'generate')
    assert router.escalate(sol, 'x') is sol


def _verdict(text):
    return SimpleNamespace(output=[], output_text=text, usage=SimpleNamespace(
        input_tokens=120, output_tokens=4, input_tokens_details=SimpleNamespace(cached_tokens=0)))


@pytest.mark.router_classify
def test_the_classifier_routes_an_unclear_message_and_is_metered(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(_verdict('{"route": "simple"}'), turn(text='Logged-ready.'))

    _, done = drain(agent.run_turn(conn, 1, [{'role': 'assistant', 'content': 'Same as yesterday?'}],
                                   'yes', client=fake))

    assert fake.calls == 2
    trace = conn.execute('SELECT * FROM ai_traces WHERE id = ?', (done['trace_id'],)).fetchone()
    assert trace['route_reason'] == 'classify:simple'
    assert trace['tier'] == 'luna'
    assert trace['calls'] == 2
    # Both requests are metered against the budget.
    assert conn.execute('SELECT COUNT(*) FROM ai_usage').fetchone()[0] == 2


@pytest.mark.router_classify
@pytest.mark.parametrize('answer', ['not json', '{"route": "complex"}', '{"other": 1}'])
def test_a_classifier_that_is_unsure_or_unreadable_means_terra(app_module, client, answer):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(_verdict(answer), turn(text='ok'))
    _, done = drain(agent.run_turn(conn, 1, [], 'the usual', client=fake))
    assert conn.execute('SELECT tier FROM ai_traces WHERE id = ?', (done['trace_id'],)).fetchone()[0] == 'terra'


@pytest.mark.router_classify
def test_a_classifier_outage_falls_back_to_terra_and_carries_on(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='Here you go.'), fail_on=1)
    _, done = drain(agent.run_turn(conn, 1, [], 'the usual', client=fake))
    assert done['reply'] == 'Here you go.'
    trace = conn.execute('SELECT route_reason, tier FROM ai_traces').fetchone()
    assert tuple(trace) == ('classify:failed', 'terra')


def test_a_simple_log_runs_on_luna(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='Two eggs, ready.'))
    drain(agent.run_turn(conn, 1, [], '2 eggs for breakfast', client=fake))
    assert fake.last_request['model'] == config.MODEL_TIERS['luna']


def test_a_correction_runs_on_terra(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='Which entry?'))
    drain(agent.run_turn(conn, 1, [], 'make that 60 g', client=fake))
    assert fake.last_request['model'] == config.MODEL_TIERS['terra']


def test_a_tool_error_on_luna_moves_the_rest_of_the_turn_to_terra(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    oats = food_id(conn)
    models = []
    fake = FakeClient(
        turn(calls=[call('propose_meal', {'date': None, 'meal': 'breakfast',
                                          'items': [{'food_id': 999999, 'name': 'x', 'grams': 80}]})]),
        turn(calls=[call('propose_meal', {'date': None, 'meal': 'breakfast',
                                          'items': [{'food_id': oats, 'name': 'Oats', 'grams': 80}]})]),
        turn(text='Ready.'),
    )
    original = fake.responses.create
    fake.responses.create = lambda **kw: (models.append(kw['model']), original(**kw))[1]

    _, done = drain(agent.run_turn(conn, 1, [], '80 g oats for breakfast', client=fake))

    luna, terra = config.MODEL_TIERS['luna'], config.MODEL_TIERS['terra']
    assert models == [luna, terra, terra]
    trace = conn.execute('SELECT * FROM ai_traces WHERE id = ?', (done['trace_id'],)).fetchone()
    assert trace['route_reason'] == 'rule:simple_log+escalated:tool_error'
    assert trace['models'] == f'{luna},{terra}'
    assert [t['ok'] for t in json.loads(trace['tool_calls'])] == [False, True]


def test_luna_ending_with_nothing_gets_one_retry_on_terra(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text=''), turn(text='Two eggs, ready to add.'))
    _, done = drain(agent.run_turn(conn, 1, [], '2 eggs for breakfast', client=fake))
    assert fake.calls == 2
    assert fake.last_request['model'] == config.MODEL_TIERS['terra']
    assert done['reply'] == 'Two eggs, ready to add.'


# --- the cache prefix ----------------------------------------------------------

def test_the_cached_prefix_is_identical_for_two_people_on_two_days(app_module, client):
    register(client, username='alice')
    client.post('/logout')
    register(client, username='bob')
    conn = app_module.get_db_connection()

    requests = []
    for user_id, day in ((1, '2026-12-17'), (2, '2026-12-18')):
        for prompt in (None, agent.TODAY_PROMPT):
            fake = FakeClient(turn(text='ok'))
            drain(agent.run_turn(conn, user_id, [], 'make that 60 g', client=fake,
                                 today=day, instructions=prompt))
            requests.append((user_id, day, prompt, fake.last_request))

    def prefix(request):
        return json.dumps([request['instructions'], request['tools'], request['prompt_cache_key']])

    chat = [r for r in requests if r[2] is None]
    checkin = [r for r in requests if r[2] is not None]
    assert prefix(chat[0][3]) == prefix(chat[1][3])
    assert prefix(checkin[0][3]) == prefix(checkin[1][3])
    for _, day, _, request in requests:
        assert day not in request['instructions']
        # The date travels in the first input message instead.
        first = request['input'][0]
        assert first['role'] == 'developer' and day in first['content']


def test_the_prompts_carry_no_placeholders():
    """A `{today}` left in a built-in prompt would be formatted per request and
    split the cache again."""
    assert '{' not in agent.SYSTEM_PROMPT and '{' not in agent.TODAY_PROMPT


def test_context_blocks_is_the_hook_for_per_person_text(app_module, client, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    monkeypatch.setattr(context, 'context_blocks',
                        lambda conn, user_id, today, feature='general': ['DATE', 'MEMORY: allergic to kiwi'])
    fake = FakeClient(turn(text='ok'))
    drain(agent.run_turn(conn, 1, [], 'hi', client=fake))
    assert fake.last_request['input'][0]['content'] == 'DATE\n\nMEMORY: allergic to kiwi'
    assert 'kiwi' not in fake.last_request['instructions']


# --- fewer round trips -----------------------------------------------------------

def test_get_day_is_attached_up_front_for_a_log(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='ok'))
    _, done = drain(agent.run_turn(conn, 1, [{'role': 'user', 'content': 'earlier'},
                                            {'role': 'assistant', 'content': 'noted'}],
                                   '2 eggs for breakfast', client=fake, today='2026-12-17'))
    sent = fake.last_request['input']
    # Context first, then history, then the prefetch, then the new message: the
    # prefetch changes as the day fills up, so it sits after the cacheable part.
    assert [item['role'] for item in sent] == ['developer', 'user', 'assistant', 'developer', 'user']
    assert 'get_day(2026-12-17)' in sent[3]['content']
    assert '"still_missing"' in sent[3]['content']
    trace = conn.execute('SELECT prefetched FROM ai_traces WHERE id = ?', (done['trace_id'],)).fetchone()
    assert trace[0] == 'get_day'


def test_the_checkin_attaches_its_plan(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='How did you sleep?'))
    drain(agent.run_turn(conn, 1, [], "Let's run through today.", client=fake, today='2026-12-17',
                         instructions=agent.TODAY_PROMPT, subject_date='2026-12-17'))
    assert any(item['role'] == 'developer' and 'get_checkin_plan(2026-12-17)' in item['content']
               for item in fake.last_request['input'])


@pytest.mark.parametrize('message', ['[[meal=lunch date=2026-12-17 items=1:100]]', 'hi',
                                     '[[plan subject=x details=1]]'])
def test_no_prefetch_where_it_would_be_wasted(app_module, client, message):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='ok'))
    drain(agent.run_turn(conn, 1, [], message, client=fake))
    assert [item['role'] for item in fake.last_request['input']] == ['developer', 'user']


def test_prefetch_can_be_switched_off(app_module, client, monkeypatch):
    register(client)
    monkeypatch.setattr(config, 'PREFETCH_ENABLED', False)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(text='ok'))
    drain(agent.run_turn(conn, 1, [], '2 eggs for breakfast', client=fake))
    assert len(fake.last_request['input']) == 2


def test_parallel_tool_calls_in_one_response_all_run_in_order(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(
        turn(calls=[call('search_foods', {'query': 'oats'}, call_id='a'),
                    call('search_foods', {'query': 'banana'}, call_id='b'),
                    call('get_day', {'date': '2026-12-16'}, call_id='c')]),
        turn(text='Found both.'),
    )
    events, done = drain(agent.run_turn(conn, 1, [], 'oats and a banana', client=fake))

    assert fake.calls == 2
    assert fake.last_request['parallel_tool_calls'] is True
    assert [e['tool'] for e in events if e['type'] == 'status'] == ['search_foods', 'search_foods', 'get_day']
    outputs = [item for item in fake.last_request['input']
               if isinstance(item, dict) and item.get('type') == 'function_call_output']
    assert [item['call_id'] for item in outputs] == ['a', 'b', 'c']
    assert done['reply'] == 'Found both.'


# --- streaming -------------------------------------------------------------------

class StreamingClient:
    """Streams scripted text deltas, then completes with the scripted response."""

    def __init__(self, *scripts):
        self._scripts = list(scripts)
        self.requests = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        deltas, final, ending = self._scripts.pop(0)
        assert kwargs.get('stream') is True

        def events():
            for delta in deltas:
                yield SimpleNamespace(type='response.output_text.delta', delta=delta)
            # Argument deltas are ignored: calls are read from the final response.
            yield SimpleNamespace(type='response.function_call_arguments.delta', delta='{"da')
            if ending == 'completed':
                yield SimpleNamespace(type='response.completed', response=final)
            elif ending == 'failed':
                yield SimpleNamespace(type='response.failed', response=final)
        return events()


def test_reply_text_streams_as_deltas_and_done_carries_the_whole_reply(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = StreamingClient((['Two ', 'eggs, ', 'ready.'], turn(text='Two eggs, ready.'), 'completed'))

    events, done = drain(agent.run_turn(conn, 1, [], '2 eggs for breakfast', client=fake, stream=True))

    assert [e['delta'] for e in events if e['type'] == 'text'] == ['Two ', 'eggs, ', 'ready.']
    assert done['reply'] == 'Two eggs, ready.'
    trace = conn.execute('SELECT first_text_ms FROM ai_traces WHERE id = ?', (done['trace_id'],)).fetchone()
    assert trace[0] is not None


def test_tool_calls_wait_for_the_completed_response_when_streaming(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    oats = food_id(conn)
    fake = StreamingClient(
        ([], turn(calls=[call('propose_meal', {'date': None, 'meal': 'breakfast',
                                               'items': [{'food_id': oats, 'name': 'Oats', 'grams': 80}]})]),
         'completed'),
        (['Ready.'], turn(text='Ready.'), 'completed'),
    )
    events, done = drain(agent.run_turn(conn, 1, [], '80 g oats for breakfast', client=fake, stream=True))
    texts = [e for e in events if e['type'] == 'text']
    assert [e['step'] for e in texts] == [2]
    assert len(done['queued']) == 1


@pytest.mark.parametrize('ending', ['failed', 'none'])
def test_a_stream_that_fails_or_stops_short_is_a_provider_error(app_module, client, ending):
    register(client)
    conn = app_module.get_db_connection()
    fake = StreamingClient((['Half'], turn(text='Half a reply'), ending))
    events, done = drain(agent.run_turn(conn, 1, [], '2 eggs for breakfast', client=fake, stream=True))
    assert done is None
    assert next(e for e in events if e['type'] == 'error')['kind'] == 'provider'
    assert conn.execute('SELECT outcome FROM ai_traces').fetchone()[0] == 'error:provider'


def test_text_events_reach_the_browser_over_sse(client, app_module, monkeypatch):
    register(client)
    fake = StreamingClient((['Hel', 'lo.'], turn(text='Hello.'), 'completed'))
    monkeypatch.setattr(agent, 'build_client', lambda: fake)
    monkeypatch.setattr(config, 'STREAM_REPLIES', True)
    events = sse(client.post('/api/assistant/chat', json={'message': 'hi'}))
    assert [e['delta'] for e in events if e['type'] == 'text'] == ['Hel', 'lo.']
    done = next(e for e in events if e['type'] == 'done')
    assert done['reply'] == 'Hello.' and done['trace_id']


# --- traces and feedback ---------------------------------------------------------

def test_every_turn_leaves_one_trace_with_its_numbers(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(
        turn(calls=[call('search_foods', {'query': 'oats'})], input_tokens=9000, cached=8000),
        turn(text='Found it.', input_tokens=9500, cached=9000),
    )
    _, done = drain(agent.run_turn(conn, 1, [], 'find oats for me', client=fake, feature='general'))

    rows = conn.execute('SELECT * FROM ai_traces').fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row['id'] == done['trace_id']
    assert row['feature'] == 'general'
    assert row['calls'] == 2
    assert (row['input_tokens'], row['cached_input_tokens']) == (18500, 17000)
    assert row['estimated_cost_usd'] > 0
    assert row['outcome'] == 'reply'
    assert [t['name'] for t in json.loads(row['tool_calls'])] == ['search_foods']
    calls = json.loads(row['model_calls'])
    assert len(calls) == 2 and all('ms' in c for c in calls)


def test_a_trace_holds_no_content(app_module, client):
    register(client)
    conn = app_module.get_db_connection()
    fake = FakeClient(turn(calls=[call('search_foods', {'query': 'secret-sauce'})]),
                      turn(text='private reply text'))
    drain(agent.run_turn(conn, 1, [], 'my private message about secret-sauce', client=fake))
    dumped = json.dumps([dict(row) for row in conn.execute('SELECT * FROM ai_traces')])
    for secret in ('private message', 'secret-sauce', 'private reply'):
        assert secret not in dumped


def test_a_budget_refusal_is_traced(app_module, client, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    monkeypatch.setattr(config, 'DAILY_BUDGET_USD', 0.0)
    drain(agent.run_turn(conn, 1, [], 'hi', client=FakeClient()))
    assert tuple(conn.execute('SELECT outcome, calls FROM ai_traces').fetchone()) == ('budget', 0)


def _trace_for(client, monkeypatch, text='hi'):
    use_fake(monkeypatch, turn(text='Hello.'))
    events = sse(client.post('/api/assistant/chat', json={'message': text}))
    return next(e for e in events if e['type'] == 'done')['trace_id']


def test_thumbs_are_stored_against_your_own_trace(client, app_module, monkeypatch):
    register(client)
    trace_id = _trace_for(client, monkeypatch)

    assert client.post(f'/api/assistant/traces/{trace_id}/feedback', json={'value': -1}).status_code == 200
    conn = app_module.get_db_connection()
    assert conn.execute('SELECT feedback FROM ai_traces WHERE id = ?', (trace_id,)).fetchone()[0] == -1
    client.post(f'/api/assistant/traces/{trace_id}/feedback', json={'value': 0})
    assert conn.execute('SELECT feedback FROM ai_traces WHERE id = ?', (trace_id,)).fetchone()[0] is None

    for bad in (2, 'up', True, None):
        assert client.post(f'/api/assistant/traces/{trace_id}/feedback', json={'value': bad}).status_code == 400


def test_alice_cannot_rate_mallorys_reply(client, app_module, monkeypatch):
    register(client, username='mallory')
    trace_id = _trace_for(client, monkeypatch)
    client.post('/logout')
    register(client, username='alice')

    response = client.post(f'/api/assistant/traces/{trace_id}/feedback', json={'value': 1})

    assert response.status_code == 404
    conn = app_module.get_db_connection()
    assert conn.execute('SELECT feedback FROM ai_traces WHERE id = ?', (trace_id,)).fetchone()[0] is None


def test_feedback_needs_login_and_csrf(client, raw_client, monkeypatch):
    assert client.post('/api/assistant/traces/1/feedback', json={'value': 1}).status_code == 302
    assert raw_client.post('/api/assistant/traces/1/feedback', json={'value': 1}).status_code in (302, 403)


def test_traces_are_admin_center_only(client):
    register(client, username='owner')
    client.post('/logout')
    register(client, username='friend')
    assert_admin_only(client, '/api/admin/pulse-traces')


def test_the_admin_view_aggregates_and_pages(client, app_module, monkeypatch, admin_client):
    register(client, username='owner')
    conn = app_module.get_db_connection()
    for index in range(30):
        trace = traces.Trace(1, 'general')
        trace.route = router.Route('luna' if index % 3 else 'terra', 'rule:simple_log', 'log')
        model = config.MODEL_TIERS[trace.route.tier]
        trace.add_call(model, 100 * (index + 1), {'input_tokens': 1000, 'output_tokens': 50,
                                                  'cached_input_tokens': 800})
        trace.finish(conn, 'reply')
    traces.set_feedback(conn, 1, 1, 1)

    first = admin_client.get('/api/admin/pulse-traces?per_page=25').get_json()
    second = admin_client.get('/api/admin/pulse-traces?per_page=25&page=2').get_json()

    assert first['total'] == 30 and first['pages'] == 2
    assert len(first['traces']) == 25 and len(second['traces']) == 5
    assert first['traces'][0]['id'] == 30 and first['traces'][0]['username'] == 'owner'
    summary = first['summary']
    assert summary['turns'] == 30
    assert summary['cache_hit_pct'] == 80.0
    assert summary['median_latency_ms'] >= 0
    assert summary['cost_per_turn_usd'] > 0
    assert summary['thumbs_up'] == 1
    split = {row['model']: row['calls'] for row in summary['by_model']}
    assert split == {config.MODEL_TIERS['luna']: 20, config.MODEL_TIERS['terra']: 10}


def test_an_unwritable_trace_never_breaks_the_turn(app_module, client, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    conn.execute('DROP TABLE ai_traces')
    _, done = drain(agent.run_turn(conn, 1, [], 'hi', client=FakeClient(turn(text='Hello.'))))
    assert done['reply'] == 'Hello.' and done['trace_id'] is None

