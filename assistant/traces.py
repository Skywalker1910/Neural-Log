"""One record per Pulse turn, so speed and cost are measured rather than guessed.

## Why a trace, when ai_usage already records every request

ai_usage answers "what did this month cost". It cannot answer the questions
that decide what to fix next:

- *Why was that turn slow?* - a turn is several requests and a tool or two in
  between; only the turn knows which one took the time.
- *Do simple logs really run on luna?* - only the router knows what it chose,
  and why.
- *Is the cache working?* - per turn, cached tokens over input tokens.
- *Was the answer any good?* - the thumbs under the reply land here.

So `Trace` is filled in as the turn runs and written once at the end, in one
insert. A failure to write it is swallowed: the trace is for the operator, and
an operator's ledger must never be the reason somebody's breakfast was not
logged.

## Why it holds no content

Tool names, timings, token counts and the route - never the message, the tool
arguments or the reply. Those are the person's words and live in ai_messages,
which is deleted with the account. A trace is an operational ledger like
ai_usage, safe for the Admin page to list.
"""
import json
import statistics
import time

from . import config


class Trace:
    """What one turn did, collected as it happens."""

    def __init__(self, user_id, feature, conversation_id=None):
        self.user_id = user_id
        self.feature = feature
        self.conversation_id = conversation_id
        self.started = time.monotonic()
        self.route = None
        self.prefetched = []
        self.tools = []
        self.calls = []
        self.first_text_ms = None
        self.id = None

    def elapsed_ms(self):
        return int((time.monotonic() - self.started) * 1000)

    def add_call(self, model, ms, usage=None, ok=True):
        usage = usage or {}
        input_tokens = int(usage.get('input_tokens') or 0)
        output_tokens = int(usage.get('output_tokens') or 0)
        cached = int(usage.get('cached_input_tokens') or 0)
        self.calls.append({
            'model': model, 'ms': int(ms), 'input': input_tokens, 'output': output_tokens,
            'cached': cached, 'ok': bool(ok),
            'cost': round(config.estimate_cost(model, input_tokens, output_tokens, cached), 6),
        })

    def add_tool(self, name, ms, ok=True, writes=False):
        self.tools.append({'name': name, 'ms': int(ms), 'ok': bool(ok), 'writes': bool(writes)})

    def mark_first_text(self):
        if self.first_text_ms is None:
            self.first_text_ms = self.elapsed_ms()

    def finish(self, conn, outcome):
        """Write the row. Returns its id, or None if it could not be written."""
        models = []
        for call in self.calls:
            if call['model'] not in models:
                models.append(call['model'])
        try:
            cursor = conn.execute(
                'INSERT INTO ai_traces (user_id, conversation_id, feature, tier, models, route_reason, '
                ' prefetched, tool_calls, model_calls, calls, input_tokens, output_tokens, '
                ' cached_input_tokens, estimated_cost_usd, latency_ms, first_text_ms, outcome) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    self.user_id, self.conversation_id, self.feature,
                    self.route.tier if self.route else None,
                    ','.join(models) or None,
                    self.route.reason if self.route else None,
                    ','.join(self.prefetched) or None,
                    json.dumps(self.tools), json.dumps(self.calls), len(self.calls),
                    sum(c['input'] for c in self.calls), sum(c['output'] for c in self.calls),
                    sum(c['cached'] for c in self.calls),
                    round(sum(c['cost'] for c in self.calls), 6),
                    self.elapsed_ms(), self.first_text_ms, outcome,
                ),
            )
            conn.commit()
        except Exception:  # noqa: BLE001 - see the module docstring
            return None
        self.id = cursor.lastrowid
        return self.id


def set_feedback(conn, user_id, trace_id, value):
    """Thumbs on one of your own replies. 0 clears it. False if not yours."""
    value = {1: 1, -1: -1, 0: None}.get(value, 'invalid')
    if value == 'invalid':
        raise ValueError('Feedback is 1, -1 or 0.')
    cursor = conn.execute(
        'UPDATE ai_traces SET feedback = ?, feedback_at = CURRENT_TIMESTAMP '
        'WHERE id = ? AND user_id = ?',
        (value, trace_id, user_id),
    )
    conn.commit()
    return cursor.rowcount == 1


def _median(values):
    return statistics.median(values) if values else 0


def report(conn, days=30, page=1, per_page=25):
    """Aggregates over the window, plus one page of turns, newest first.

    The aggregates are computed in Python over the window rather than in SQL:
    SQLite has no median, and at ten people a month of turns is a few thousand
    small rows.
    """
    since = f"datetime('now', '-{int(days)} days')"
    rows = conn.execute(
        'SELECT tier, models, model_calls, calls, input_tokens, cached_input_tokens, '
        '       estimated_cost_usd, latency_ms, first_text_ms, feedback, route_reason '
        f'FROM ai_traces WHERE created_at >= {since}'
    ).fetchall()

    turns = len(rows)
    input_tokens = sum(row['input_tokens'] for row in rows)
    cached = sum(row['cached_input_tokens'] for row in rows)

    by_model = {}
    for row in rows:
        for call in json.loads(row['model_calls'] or '[]'):
            entry = by_model.setdefault(call['model'], {'model': call['model'], 'calls': 0, 'cost': 0.0})
            entry['calls'] += 1
            entry['cost'] += call.get('cost') or 0
    by_tier = {}
    for row in rows:
        tier = row['tier'] or 'none'
        by_tier[tier] = by_tier.get(tier, 0) + 1
    by_reason = {}
    for row in rows:
        # The rule, not the escalation suffix: "how often does simple_log fire".
        reason = (row['route_reason'] or 'none').split('+')[0]
        by_reason[reason] = by_reason.get(reason, 0) + 1

    total = turns
    per_page = max(1, min(100, int(per_page)))
    pages = max(1, -(-total // per_page))
    page = max(1, min(int(page), pages))
    listed = conn.execute(
        'SELECT ai_traces.id, ai_traces.created_at, ai_traces.feature, ai_traces.tier, '
        '       ai_traces.models, ai_traces.route_reason, ai_traces.prefetched, ai_traces.tool_calls, '
        '       ai_traces.calls, ai_traces.input_tokens, ai_traces.output_tokens, '
        '       ai_traces.cached_input_tokens, ai_traces.estimated_cost_usd, ai_traces.latency_ms, '
        '       ai_traces.first_text_ms, ai_traces.outcome, ai_traces.feedback, users.username '
        'FROM ai_traces LEFT JOIN users ON users.id = ai_traces.user_id '
        f'WHERE ai_traces.created_at >= {since} '
        'ORDER BY ai_traces.id DESC LIMIT ? OFFSET ?',
        (per_page, (page - 1) * per_page),
    ).fetchall()

    return {
        'days': int(days),
        'estimated': True,
        'summary': {
            'turns': turns,
            'median_latency_ms': int(_median([row['latency_ms'] for row in rows])),
            'median_first_text_ms': int(_median([row['first_text_ms'] for row in rows
                                                 if row['first_text_ms'] is not None])),
            'cost_per_turn_usd': round(sum(row['estimated_cost_usd'] for row in rows) / turns, 6) if turns else 0,
            'calls_per_turn': round(sum(row['calls'] for row in rows) / turns, 2) if turns else 0,
            'cache_hit_pct': round(100 * cached / input_tokens, 1) if input_tokens else 0,
            'thumbs_up': sum(1 for row in rows if row['feedback'] == 1),
            'thumbs_down': sum(1 for row in rows if row['feedback'] == -1),
            'by_model': sorted(
                ({**entry, 'cost': round(entry['cost'], 4)} for entry in by_model.values()),
                key=lambda entry: -entry['calls'],
            ),
            'by_tier': [{'tier': tier, 'turns': count} for tier, count in sorted(by_tier.items())],
            'by_reason': sorted(
                ({'reason': reason, 'turns': count} for reason, count in by_reason.items()),
                key=lambda entry: -entry['turns'],
            ),
        },
        'page': page,
        'pages': pages,
        'per_page': per_page,
        'total': total,
        'traces': [
            {
                'id': row['id'],
                'created_at': row['created_at'],
                'username': row['username'],
                'feature': row['feature'],
                'tier': row['tier'],
                'models': (row['models'] or '').split(',') if row['models'] else [],
                'route_reason': row['route_reason'],
                'prefetched': row['prefetched'],
                'tools': json.loads(row['tool_calls'] or '[]'),
                'calls': row['calls'],
                'input_tokens': row['input_tokens'],
                'output_tokens': row['output_tokens'],
                'cached_input_tokens': row['cached_input_tokens'],
                'estimated_cost_usd': round(row['estimated_cost_usd'], 6),
                'latency_ms': row['latency_ms'],
                'first_text_ms': row['first_text_ms'],
                'outcome': row['outcome'],
                'feedback': row['feedback'],
            }
            for row in listed
        ],
    }
