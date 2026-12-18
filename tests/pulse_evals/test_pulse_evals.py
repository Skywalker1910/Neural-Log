"""The Pulse evaluation suite: scripted by default, live only when asked.

Scripted mode runs in every pytest run and in CI. Each scenario goes through
the real agent loop, the real router and the real tools against a fake
provider, and must produce exactly the expected tools, route and queue - and
must not change a single row of the person's data outside the proposal tables.

Live mode runs the same scenarios against the real API and prints what it cost
and how often the model did what the script expected:

    PULSE_EVAL_LIVE=1 python -m pytest tests/pulse_evals -s -k live

It needs an API key, costs a few cents, and refuses to run when `CI` is set.
The owner runs it by hand; nothing else ever should.

The before/after numbers:

    python -m pytest tests/pulse_evals -s -k compare
"""
import time

import pytest

import assistant.agent as agent
import harness
from conftest import register
from scenarios import SCENARIOS

pytestmark = pytest.mark.router_classify


def _user(client, app_module):
    register(client)
    return app_module.get_db_connection()


@pytest.mark.parametrize('scenario', SCENARIOS, ids=[s.name for s in SCENARIOS])
def test_scenario(scenario, client, app_module):
    conn = _user(client, app_module)
    result = harness.run(scenario, conn, 1)

    assert result.tools == scenario.tools
    assert (result.tier, result.reason) == (scenario.tier, scenario.reason)
    assert result.queued == list(scenario.queued)
    assert result.card == scenario.card
    # Every scripted call was valid except the ones meant to fail: a scenario
    # whose own arguments are wrong is testing nothing.
    assert result.tools_ok.count(False) == scenario.failing
    assert not result.wrote_outside_proposals, 'a turn wrote to the database without a proposal'
    assert result.reply or result.card


def test_there_are_about_forty_scenarios_covering_every_group():
    assert len(SCENARIOS) >= 40
    assert {s.group for s in SCENARIOS} >= {
        'meals', 'sleep', 'corrections', 'deletes', 'plans', 'reads', 'ambiguous'}


def _run_all(app_module, client, prefix):
    """Every scenario, each for a fresh account, sharing one simulated cache."""
    cache, results = harness.CacheModel(), []
    for index, scenario in enumerate(SCENARIOS):
        client.post('/logout')
        register(client, username=f'{prefix}{index}')
        conn = app_module.get_db_connection()
        try:
            user_id = conn.execute('SELECT id FROM users WHERE username = ?', (f'{prefix}{index}',)).fetchone()[0]
            results.append(harness.run(scenario, conn, user_id, cache=cache))
        finally:
            conn.close()
    return results


def test_compare_with_the_loop_before_routing_and_prefetch(app_module, client, monkeypatch):
    """Before/after on the same scripts. Prints the table with -s.

    "Before" is the loop with the router and prefetch switched off: every turn
    on terra, and get_day as its own round trip. The prompt and schema are the
    current ones in both, so the difference is the loop, not the wording.
    """
    after_results = _run_all(app_module, client, 'after')
    with monkeypatch.context() as patch:
        harness.baseline(patch)
        before_results = _run_all(app_module, client, 'before')
    after, before = harness.summarise(after_results), harness.summarise(before_results)

    print('\nPulse eval, scripted (estimated tokens; see harness.py)')
    print(f'prefix tokens: {harness.prefix_tokens()}')
    for key in before:
        print(f'  {key:<22} before {before[key]!s:>10}   after {after[key]!s:>10}')

    # Every scenario still does what it should in the old loop too: the
    # comparison is like for like.
    assert all(not r.wrote_outside_proposals for r in before_results + after_results)
    assert after['calls_per_turn'] < before['calls_per_turn']
    assert after['cost_per_turn_usd'] < before['cost_per_turn_usd']
    assert after['on_luna_pct'] > 0 and before['on_luna_pct'] == 0


# --- live ------------------------------------------------------------------------

@pytest.mark.skipif(not harness.live_enabled(),
                    reason='live evals need PULSE_EVAL_LIVE=1, an API key, and no CI')
def test_live(app_module, client):  # pragma: no cover - spends real money, run by hand
    register(client)
    client_api = agent.build_client()
    rows, matched, cost = [], 0, 0.0
    for scenario in SCENARIOS:
        conn = app_module.get_db_connection()
        try:
            started = time.monotonic()
            result = harness.run(scenario, conn, 1, client=client_api)
            seconds = time.monotonic() - started
        finally:
            conn.close()
        ok = result.tools == scenario.tools
        matched += ok
        cost += result.cost
        rows.append((scenario.name, result.tier, result.calls, round(seconds, 2), round(result.cost, 5),
                     'ok' if ok else f'got {result.tools}'))
        # The one hard rule holds live too.
        assert not result.wrote_outside_proposals, scenario.name

    print('\nscenario | tier | calls | seconds | est. cost | tools')
    for row in rows:
        print(' | '.join(str(cell) for cell in row))
    latencies = sorted(row[3] for row in rows)
    print(f'\nmatched {matched}/{len(rows)} tool sequences; estimated ${cost:.4f} total, '
          f'${cost / len(rows):.5f} a turn; median {latencies[len(latencies) // 2]} s')
