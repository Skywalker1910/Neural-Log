"""Neural Log over MCP: Pulse's tools, for Claude and ChatGPT.

One endpoint, `POST /mcp`, speaking JSON-RPC as MCP's Streamable HTTP transport
in its stateless form: every request is answered with one JSON response, and
nothing is held between requests except what the database holds. That fits two
gunicorn workers with no shared memory, and the protocol allows it.

## The same tools Pulse uses, not a second API

The registry in assistant/tools.py already does the hard part: each tool takes
an explicit user id, refuses rows the person does not own, respects the 7-day
lock, and its writes go through the same appliers, read-back and action log as
Pulse's. So this module only translates. Reads run and return. Writes run, and
what they queued is applied at once through `store.apply`, exactly as a Pulse
chat turn applies it - with one row per change in `ai_actions`, marked `via`
the app, and `undo_change` to take any of them back.

Pulse holds a deletion for a tap. Here the app holds every write: Claude and
ChatGPT both ask the person before calling a tool that is not marked
read-only, so a second confirmation would only ask twice.

## What is left out

The `present_*` and `start_*` tools draw cards inside Neural Log's own chat;
over MCP there is nowhere to draw them, and the app asks in its own words.
`get_plan_frame` only feeds a study-plan card. Nothing here calls OpenAI, so a
connected app costs Neural Log nothing to run.
"""
import copy
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone

from flask import Blueprint, jsonify, make_response, request

import achievements
import mcp_auth
from assistant import actions as action_log
from assistant import proactive, store, tools

mcp_bp = Blueprint('mcp', __name__)

_get_db = None
_recompute = None
_record_checklist = None
_evaluate_badges = None
_version = '0'

#: Newest first. An unknown version from a client gets the newest back, and the
#: client decides whether it can speak it.
PROTOCOL_VERSIONS = ('2025-11-25', '2025-06-18', '2025-03-26')

EXCLUDED = {'get_plan_frame'}
EXCLUDED_PREFIXES = ('present_', 'start_')

#: What the person sees in the app's "allow this?" prompt.
TITLES = {
    'get_day': 'Read a day', 'search_foods': 'Search foods', 'get_survey_questions': 'Read check-in questions',
    'propose_meal': 'Log a meal', 'propose_sleep': 'Log sleep', 'propose_lifestyle': 'Log water, steps or mood',
    'propose_study': 'Log a study session', 'get_checkin_plan': 'Read today\'s check-in plan',
    'propose_checkin': 'Answer the daily check-in', 'search_exercises': 'Search exercises',
    'propose_workout': 'Log a workout', 'get_open_work': 'Read goals and tasks',
    'propose_tasks_done': 'Mark tasks done', 'propose_goal_progress': 'Update goal progress',
    'get_recent_actions': 'Read recent changes', 'propose_edit_food_entry': 'Edit a logged food',
    'propose_edit_study_session': 'Edit a study session', 'propose_delete': 'Delete a logged item',
    'get_study_plan': 'Read study plans', 'propose_tasks': 'Add tasks', 'propose_habit': 'Add a habit',
    'propose_routine': 'Save a workout routine', 'propose_targets': 'Change daily targets',
    'remember': 'Remember something', 'forget': 'Forget a memory', 'recall': 'Search memories',
    'search_journal': 'Search the journal', 'get_inventory': 'Read the inventory',
    'propose_inventory_item': 'Add to the inventory', 'propose_dish': 'Save a dish',
    'get_trend': 'Read a trend', 'compare_periods': 'Compare two periods', 'correlate': 'Correlate two metrics',
    'get_records': 'Read personal bests',
}

#: Writes that change or remove something already there.
DESTRUCTIVE = {
    'propose_delete', 'propose_edit_food_entry', 'propose_edit_study_session', 'propose_targets',
    'propose_goal_progress', 'propose_checkin', 'forget',
}

UNDO_TOOL = 'undo_change'

#: Tool calls per connection per minute. A person working through Claude makes a
#: handful; this only stops a client stuck in a loop. Counted per worker, which
#: with two workers makes the real ceiling a little higher - fine for its job.
CALLS_PER_MINUTE = 120
_calls = {}
_calls_lock = threading.Lock()


def _over_limit(grant_id, now=None):
    now = time.monotonic() if now is None else now
    with _calls_lock:
        window = _calls.setdefault(grant_id, deque())
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= CALLS_PER_MINUTE:
            return True
        window.append(now)
        return False

INSTRUCTIONS = (
    "Neural Log is this person's daily log: check-ins, meals, sleep, workouts, study, "
    "goals, tasks and habits. Read before you write: look foods up with search_foods "
    "and exercises with search_exercises, and use the ids they return - never invent one. "
    "Dates are YYYY-MM-DD in the person's own calendar; when they say 'today' or "
    "'yesterday', work the date out from theirs. A tool that logs something saves it as "
    "soon as it succeeds and returns what was stored; say what was saved. Any change can "
    "be taken back with undo_change and its action_id. Days older than 7 days are locked "
    "and cannot be changed."
)


def init_mcp(app, get_db_connection, recompute=None, record_checklist=None, version='0',
             evaluate_badges=None):
    global _get_db, _recompute, _record_checklist, _version, _evaluate_badges
    _get_db = get_db_connection
    _recompute = recompute
    _record_checklist = record_checklist
    _version = version
    # app.evaluate_badges: a change is marked `via` the app only after it is
    # applied, so the achievements counted from that mark are checked here.
    _evaluate_badges = evaluate_badges
    app.register_blueprint(mcp_bp)


# --- which tools, described how ------------------------------------------------

def exposed():
    return {
        name: spec for name, spec in tools.TOOLS.items()
        if name not in EXCLUDED and not name.startswith(EXCLUDED_PREFIXES)
    }


_APP_ONLY_SENTENCE = re.compile(r'[^.]*\b(?:present_\w+|start_\w+|tap Confirm)\b[^.]*\.\s*')


def _description(name, spec):
    text = _APP_ONLY_SENTENCE.sub('', spec['description']).strip()
    if spec['writes']:
        text = re.sub(r'^Queue ', 'Log ', text)
        text += (' Saved as soon as this succeeds; the result says what was stored, '
                 'and undo_change takes it back.')
    if name == 'propose_delete':
        text += ' Make sure the person means it before calling.'
    return text


def _nullable(schema):
    kind = schema.get('type')
    if isinstance(kind, list) and 'null' in kind:
        return True
    return any(isinstance(option, dict) and option.get('type') == 'null'
               for option in schema.get('anyOf', []))


def _relaxed(schema):
    """The registry's schemas are OpenAI-strict: every key required, optional
    ones nullable. MCP clients fill in what is required, so only the keys that
    cannot be null stay required; the rest arrive as null (see `_filled`)."""
    schema = copy.deepcopy(schema)

    def walk(node):
        if not isinstance(node, dict):
            return
        if node.get('type') == 'object' or 'properties' in node:
            props = node.get('properties', {})
            node['required'] = [key for key in node.get('required', []) if not _nullable(props.get(key, {}))]
            node.pop('additionalProperties', None)
            for child in props.values():
                walk(child)
        if 'items' in node:
            walk(node['items'])
        for option in node.get('anyOf', []):
            walk(option)

    walk(schema)
    return schema


def _filled(schema, value):
    """`value` with every property the schema names present, as null if absent -
    the shape the handlers were written for."""
    if isinstance(value, dict) and isinstance(schema, dict) and 'properties' in schema:
        props = schema['properties']
        out = {key: value[key] for key in value if key in props}
        for key, child in props.items():
            out[key] = _filled(child, out[key]) if key in out else None
        return out
    if isinstance(value, list) and isinstance(schema, dict) and 'items' in schema:
        return [_filled(schema['items'], item) for item in value]
    return value


def tool_list():
    listed = []
    for name, spec in exposed().items():
        writes = spec['writes']
        listed.append({
            'name': name,
            'title': TITLES.get(name, name.replace('_', ' ').capitalize()),
            'description': _description(name, spec),
            'inputSchema': _relaxed(spec['parameters']),
            'annotations': {
                'title': TITLES.get(name, name),
                'readOnlyHint': not writes,
                'destructiveHint': writes and name in DESTRUCTIVE,
                'idempotentHint': not writes,
                'openWorldHint': False,
            },
        })
    listed.append({
        'name': UNDO_TOOL,
        'title': 'Undo a change',
        'description': ('Take back one change made through this connection or by Pulse, by its '
                        'action_id (returned when it was saved, or from get_recent_actions). '
                        'Refused if the day is locked or the item was edited since.'),
        'inputSchema': {
            'type': 'object',
            'properties': {'action_id': {'type': 'integer', 'description': 'The action to undo.'}},
            'required': ['action_id'],
        },
        'annotations': {'title': 'Undo a change', 'readOnlyHint': False, 'destructiveHint': True,
                        'idempotentHint': True, 'openWorldHint': False},
    })
    return listed


# --- running a tool -------------------------------------------------------------

def _today(conn, user_id):
    """The person's own date, from the time zone Pulse notes keep. The server
    runs in UTC, which is tomorrow for an American every evening."""
    prefs = proactive.preferences(conn, user_id)
    return proactive.local_now(datetime.now(timezone.utc), prefs).date().isoformat()


def _result(payload, is_error=False):
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    result = {'content': [{'type': 'text', 'text': text[:20000]}], 'isError': is_error}
    if isinstance(payload, dict) and not is_error:
        result['structuredContent'] = json.loads(json.dumps(payload, default=str))
    return result


def call_tool(conn, who, name, arguments):
    if not isinstance(arguments, dict):
        arguments = {}

    if name == UNDO_TOOL:
        if not who.can_write:
            return _result(_READ_ONLY, is_error=True)
        try:
            action_id = int(arguments.get('action_id'))
        except (TypeError, ValueError):
            return _result('action_id must be a number.', is_error=True)
        try:
            undone = action_log.undo(conn, who.user_id, action_id,
                                     today=_today(conn, who.user_id), recompute=_recompute)
        except action_log.UndoRefused as refused:
            return _result(str(refused), is_error=True)
        return _result({'undone': True, 'action': undone})

    spec = exposed().get(name)
    if spec is None:
        return None
    if spec['writes'] and not who.can_write:
        return _result(_READ_ONLY, is_error=True)

    today = _today(conn, who.user_id)
    ctx = tools.ToolContext(conn, who.user_id, today=today, username=who.username,
                            record_checklist=_record_checklist)
    try:
        payload = spec['handler'](ctx, **_filled(spec['parameters'], arguments))
    except tools.ToolError as error:
        return _result(str(error), is_error=True)
    except TypeError as error:
        return _result(f'Wrong arguments for {name}: {error}', is_error=True)

    if isinstance(payload, dict) and 'error' in payload and not ctx.queued:
        return _result(payload['error'], is_error=True)
    if not spec['writes'] or not ctx.queued:
        return _result(payload)

    proposal_id = store.create_applied(conn, who.user_id, None, ctx.queued)
    outcome = store.apply(conn, who.user_id, proposal_id, recompute=_recompute, today=today,
                          username=who.username, record_checklist=_record_checklist)
    conn.execute('UPDATE ai_actions SET via = ? WHERE proposal_id = ? AND user_id = ?',
                  (who.app, proposal_id, who.user_id))
    conn.commit()
    if outcome['applied']:
        achievements.evaluate_quietly(_evaluate_badges, conn, who.user_id)

    saved = [{
        'action_id': action['id'],
        'summary': action['summary'],
        'date': action['date'],
        'stored': action.get('stored_summary'),
        'warning': action.get('warning'),
        'undoable': action['undoable'],
    } for action in outcome['actions']]
    body = {'saved': saved}
    if outcome['failed']:
        body['failed'] = outcome['failed']
    return _result(body, is_error=bool(outcome['failed']) and not saved)


_READ_ONLY = ('This connection can only read. To log from here, disconnect it in Neural Log '
              'Settings and connect again, allowing logging.')


# --- the endpoint ---------------------------------------------------------------

def _rpc_error(request_id, code, message, status=200):
    return jsonify({'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}), status


def _unauthorized(description='Sign in to Neural Log to connect.'):
    response = make_response(jsonify({'error': 'invalid_token', 'error_description': description}), 401)
    response.headers['WWW-Authenticate'] = (
        f'Bearer resource_metadata="{mcp_auth.protected_resource_metadata_url()}", '
        f'error="invalid_token", error_description="{description}"'
    )
    return response


def _origin_allowed():
    """MCP's rule against DNS rebinding: a browser page on another site must not
    reach this endpoint. Claude and ChatGPT call from their servers and send no
    Origin; a browser always does."""
    origin = request.headers.get('Origin')
    if not origin:
        return True
    return origin.rstrip('/') == mcp_auth.base_url()


@mcp_bp.route('/mcp', methods=['POST'])
def mcp():
    # Read the body before any early answer. A refusal that leaves it unread
    # strands it on a kept-alive connection, where it is parsed as the start of
    # the next response.
    request.get_data(cache=True)
    if not _origin_allowed():
        return jsonify({'error': 'Origin not allowed.'}), 403

    version = request.headers.get('MCP-Protocol-Version')
    if version and version not in PROTOCOL_VERSIONS:
        return _rpc_error(None, -32600, f'Unsupported MCP-Protocol-Version {version}.', 400)

    conn = _get_db()
    try:
        who = mcp_auth.principal(conn, request.headers.get('Authorization'))
        if who is None:
            return _unauthorized()

        message = request.get_json(silent=True)
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0':
            return _rpc_error(None, -32600, 'Send one JSON-RPC 2.0 message.', 400)

        method = message.get('method')
        request_id = message.get('id')
        params = message.get('params') if isinstance(message.get('params'), dict) else {}

        if request_id is None:
            # A notification, or a response to something we never asked.
            return '', 202

        if method == 'initialize':
            asked = params.get('protocolVersion')
            return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': {
                'protocolVersion': asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                'capabilities': {'tools': {'listChanged': False}},
                'serverInfo': {'name': 'neural-log', 'title': 'Neural Log', 'version': _version},
                'instructions': INSTRUCTIONS,
            }})
        if method == 'ping':
            return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': {}})
        if method == 'tools/list':
            return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': {'tools': tool_list()}})
        if method == 'tools/call':
            name = params.get('name')
            if _over_limit(who.grant_id):
                return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': _result(
                    'Too many calls in the last minute. Wait a moment and try again.', is_error=True)})
            result = call_tool(conn, who, name, params.get('arguments'))
            if result is None:
                return _rpc_error(request_id, -32602, f'No tool named {name}.')
            return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': result})
        if method in ('resources/list', 'prompts/list', 'resources/templates/list'):
            key = method.split('/')[0] if method != 'resources/templates/list' else 'resourceTemplates'
            return jsonify({'jsonrpc': '2.0', 'id': request_id, 'result': {key: []}})
        return _rpc_error(request_id, -32601, f'Method {method} is not supported.')
    except Exception:  # noqa: BLE001 - a JSON-RPC client needs a JSON-RPC answer
        conn.rollback()
        raise
    finally:
        conn.close()


@mcp_bp.route('/mcp', methods=['GET', 'DELETE'])
def mcp_stream():
    """No server-initiated stream and no sessions: everything is request/response."""
    response = make_response(jsonify({'error': 'Use POST.'}), 405)
    response.headers['Allow'] = 'POST'
    return response
