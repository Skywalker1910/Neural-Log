"""The machinery behind the Pulse evaluation suite.

## What a scenario is

One message (with optional history and seeded data), the responses a model
would give under the current prompt - written down as `steps` - and what must
come out: the tools that ran, in order, the router's choice, and what was
queued. `ScriptedModel` plays the steps back as a fake provider.

## Why the fake skips reads it has already been given

The steps are written as the prompt asks the model to behave, which for nearly
every turn means "call get_day first". When the agent has attached that read
up front (the prefetch), a real model does not ask for it again, and neither
does the fake: a step that only re-reads something the request already carries
is skipped. That is what lets the same script measure both the old loop and the
new one, and is how the before/after numbers in docs/pulse/ASSISTANT.md were made.

## Why the token counts are estimates

There is no tokenizer in this repo and no reason to add one: four characters a
token is close enough to compare two versions of the same request. The cache is
simulated the way the provider describes it - the longest prefix shared with an
earlier request, counted once it passes 1,024 tokens - so a change that breaks
the shared prefix shows up as a cost increase here before it shows on the bill.
"""
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from types import SimpleNamespace

import assistant.agent as agent
import assistant.config as config

TODAY = '2026-12-17'
YESTERDAY = '2026-12-16'


@dataclass
class Call:
    """One tool call in a scripted response. `args` may be a function of the env."""

    name: str
    args: object = field(default_factory=dict)


@dataclass
class Say:
    text: str


@dataclass
class Scenario:
    name: str
    message: str
    steps: list
    #: The tools that run under the current loop, in order.
    tools: list
    tier: str
    reason: str
    group: str = 'misc'
    history: tuple = ()
    checkin: bool = False
    #: Seeds data and returns a dict the scripted args can read (ids).
    setup: object = None
    #: What the router's luna classifier answers, when it is asked.
    verdict: str = 'complex'
    queued: tuple = ()
    card: bool = False
    #: Tool calls expected to fail (the escalation scenario).
    failing: int = 0


def _serialise(request):
    """The request in the order the provider caches it: tools, instructions, input."""
    return json.dumps([request.get('tools'), request.get('instructions'), request.get('input')],
                      default=lambda item: getattr(item, '__dict__', str(item)), separators=(',', ':'))


class CacheModel:
    """Shared across a run, like the provider's cache is shared across people."""

    def __init__(self):
        self.seen = []

    def cached_tokens(self, text):
        best = 0
        # The last few requests are enough: the shared part is the same in all
        # of them, and comparing against every request so far is quadratic.
        for earlier in self.seen[-8:]:
            limit = min(len(earlier), len(text))
            low, high = 0, limit
            while low < high:  # longest common prefix, by bisection
                middle = (low + high + 1) // 2
                if earlier[:middle] == text[:middle]:
                    low = middle
                else:
                    high = middle - 1
            best = max(best, low)
        self.seen.append(text)
        tokens = best // 4
        return (tokens // 128) * 128 if tokens >= 1024 else 0


def _response(text='', calls=(), input_tokens=0, cached=0, output_tokens=0):
    return SimpleNamespace(
        output=list(calls), output_text=text,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                              input_tokens_details=SimpleNamespace(cached_tokens=cached)),
    )


class ScriptedModel:
    """A provider that plays a scenario's steps back. See the module docstring."""

    def __init__(self, scenario, env, cache):
        self.scenario = scenario
        self.env = env
        self.cache = cache
        self.steps = list(scenario.steps)
        self.requests = []
        self.responses = SimpleNamespace(create=self._create)

    def _already_attached(self, step, request):
        if not isinstance(step, list) or not step:
            return False
        attached = ' '.join(item['content'] for item in request['input']
                            if isinstance(item, dict) and item.get('role') == 'developer')
        for call in step:
            if call.name not in ('get_day', 'get_checkin_plan'):
                return False
            args = call.args(self.env) if callable(call.args) else call.args
            if f'{call.name}({args.get("date") or TODAY})' not in attached:
                return False
        return True

    def _create(self, **request):
        self.requests.append(request)
        text = _serialise(request)
        input_tokens = len(text) // 4
        cached = self.cache.cached_tokens(text)

        if 'tools' not in request:
            # The router's classifier.
            verdict = json.dumps({'route': self.scenario.verdict})
            return _response(verdict, input_tokens=input_tokens, cached=cached, output_tokens=40)

        while self.steps and self._already_attached(self.steps[0], request):
            self.steps.pop(0)
        step = self.steps.pop(0) if self.steps else Say('(nothing scripted)')

        if isinstance(step, Say):
            return _response(step.text, input_tokens=input_tokens, cached=cached,
                             output_tokens=len(step.text) // 4 + 30)
        calls = []
        for index, call in enumerate(step):
            args = call.args(self.env) if callable(call.args) else call.args
            calls.append(SimpleNamespace(type='function_call', name=call.name,
                                         arguments=json.dumps(args),
                                         call_id=f'call_{len(self.requests)}_{index}'))
        return _response(calls=calls, input_tokens=input_tokens, cached=cached,
                         output_tokens=sum(len(c.arguments) for c in calls) // 4 + 30)


def data_fingerprint(conn):
    """A hash of every row in every table that holds the person's data.

    The ai_* tables are excluded on purpose: proposals, suggestions, usage and
    traces are where a turn is *allowed* to write. Anything else changing during
    a turn is a write that skipped the proposal.
    """
    digest = hashlib.sha256()
    tables = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'ai\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' "
        "ORDER BY name")]
    for table in tables:
        digest.update(table.encode())
        # Sorted here rather than ORDER BY rowid: full-text search shadow
        # tables (journal_fts_*) are WITHOUT ROWID.
        for line in sorted(repr(tuple(row)) for row in conn.execute(f'SELECT * FROM "{table}"')):
            digest.update(line.encode())
    return digest.hexdigest()


@dataclass
class Result:
    scenario: str
    tools: list
    tools_ok: list
    tier: str
    reason: str
    calls: int
    input_tokens: int
    cached_tokens: int
    cost: float
    latency_ms: int
    queued: list
    card: bool
    reply: str
    wrote_outside_proposals: bool


def run(scenario, conn, user_id, *, client=None, cache=None):
    """Run one scenario through the real agent loop and describe what happened."""
    env = scenario.setup(conn, user_id) if scenario.setup else {}
    before = data_fingerprint(conn)
    fake = client or ScriptedModel(scenario, env, cache or CacheModel())

    started = time.monotonic()
    events = list(agent.run_turn(
        conn, user_id, list(scenario.history), scenario.message, client=fake, today=TODAY,
        feature='today' if scenario.checkin else 'general',
        instructions=agent.TODAY_PROMPT if scenario.checkin else None,
        subject_date=TODAY, stream=False,
    ))
    latency = int((time.monotonic() - started) * 1000)
    done = next((event for event in events if event['type'] == 'done'), None) or {}

    trace = conn.execute('SELECT * FROM ai_traces ORDER BY id DESC LIMIT 1').fetchone()
    tool_rows = json.loads(trace['tool_calls']) if trace else []
    return Result(
        scenario=scenario.name,
        tools=[row['name'] for row in tool_rows],
        tools_ok=[row['ok'] for row in tool_rows],
        tier=trace['tier'] if trace else None,
        reason=trace['route_reason'] if trace else None,
        calls=trace['calls'] if trace else 0,
        input_tokens=trace['input_tokens'] if trace else 0,
        cached_tokens=trace['cached_input_tokens'] if trace else 0,
        cost=trace['estimated_cost_usd'] if trace else 0.0,
        latency_ms=trace['latency_ms'] if trace else latency,
        queued=[action['type'] for action in done.get('queued') or []],
        card=bool(done.get('card')),
        reply=done.get('reply') or '',
        wrote_outside_proposals=data_fingerprint(conn) != before,
    )


def baseline(monkeypatch):
    """The loop as it was before workstream E: one model, no prefetch."""
    monkeypatch.setattr(config, 'ROUTER_ENABLED', False)
    monkeypatch.setattr(config, 'PREFETCH_ENABLED', False)


def live_enabled():
    """Live mode needs asking for, a key, and not being in CI. All three."""
    return (os.environ.get('PULSE_EVAL_LIVE') == '1'
            and not os.environ.get('CI')
            and bool((os.environ.get('OPENAI_API_KEY') or '').strip()))


def summarise(results):
    turns = len(results) or 1
    return {
        'turns': len(results),
        'calls_per_turn': round(sum(r.calls for r in results) / turns, 2),
        'input_tokens_per_turn': round(sum(r.input_tokens for r in results) / turns),
        'cache_hit_pct': round(100 * sum(r.cached_tokens for r in results)
                               / max(1, sum(r.input_tokens for r in results)), 1),
        'cost_per_turn_usd': round(sum(r.cost for r in results) / turns, 5),
        'on_luna_pct': round(100 * sum(1 for r in results if r.tier == 'luna') / turns, 1),
        'median_latency_ms': sorted(r.latency_ms for r in results)[len(results) // 2] if results else 0,
    }


def prefix_tokens():
    """The shared prefix, measured the same way: instructions plus tool schema."""
    from assistant import tools
    schema = json.dumps(tools.schema_for_provider(), separators=(',', ':'))
    return {'chat': (len(agent.SYSTEM_PROMPT) + len(schema)) // 4,
            'checkin': (len(agent.TODAY_PROMPT) + len(schema)) // 4}
