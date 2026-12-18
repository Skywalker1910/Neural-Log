"""Pulse's memory tools: remember, forget, recall, search_journal.

In their own module so the parallel workstreams are not all editing tools.py;
one import line at the bottom of tools.py registers them.

`remember` and `forget` are writes, so they follow the rule every write
follows: they queue an action, the app applies it when the turn ends, and the
action log keeps what it changed so the Undo chip takes it back. `recall` and
`search_journal` only read, and read only this person's rows - the scoping is
in assistant/memory.py, where every query takes the user id.
"""
from . import memory
from .tools import _APPLIERS, ToolError, _date_or_today, _obj, _queue, tool


@tool(
    name='remember',
    description=(
        'Remember something lasting the person said about themselves - a diet, '
        'a dislike, a routine, a fact about their life, the reason behind a goal - '
        'so later conversations can use it. Saved when the turn ends, with Undo. '
        'Not for one-off events, and not for numbers that belong in their logs.'
    ),
    parameters=_obj(
        {
            'text': {'type': 'string', 'description': 'One short sentence about the person, without their name, e.g. "Vegetarian; eats eggs."'},
            'kind': {'type': 'string', 'enum': list(memory.KINDS)},
        },
        ['text', 'kind'],
    ),
    writes=True,
)
def remember(ctx, text='', kind='fact'):
    try:
        clean = memory._clean_text(text)
        kind = memory._clean_kind(kind)
    except memory.MemoryInvalid as error:
        raise ToolError(str(error)) from error
    return _queue(ctx, {'type': 'remember', 'text': clean, 'kind': kind}, f'Remember: {clean}')


@tool(
    name='forget',
    description=(
        'Forget a memory: by its id (the m-number in what you remember, without '
        'the m) or by its words. Applied when the turn ends, with Undo. If several '
        'memories match the words, ask which one.'
    ),
    parameters=_obj(
        {
            'memory_id': {'type': ['integer', 'null']},
            'text': {'type': ['string', 'null'], 'description': 'Words from the memory, if no id.'},
        },
        ['memory_id', 'text'],
    ),
    writes=True,
)
def forget(ctx, memory_id=None, text=None):
    if memory_id is not None:
        row = memory.get(ctx.conn, ctx.user_id, memory_id)
        if row is None:
            raise ToolError(f'No memory m{memory_id}. Use recall to find it.')
        rows = [dict(row)]
    elif (text or '').strip():
        rows = memory.candidates_for(ctx.conn, ctx.user_id, text)
        if not rows:
            return {'queued': False, 'note': 'Nothing remembered matches that. Say so.'}
    else:
        raise ToolError('Give memory_id or text.')

    if len(rows) > 1:
        return {
            'queued': False,
            'candidates': [{'memory_id': row['id'], 'text': row['text']} for row in rows[:6]],
            'note': 'Several memories match. Ask which, then call forget with its memory_id.',
        }
    row = rows[0]
    return _queue(ctx, {'type': 'forget', 'memory_id': row['id']}, f'Forget: {row["text"]}')


@tool(
    name='recall',
    description=(
        'Search what you remember about the person beyond the memories already '
        'in this conversation, e.g. "breakfast" or "knee". Read only.'
    ),
    parameters=_obj(
        {'query': {'type': 'string', 'description': 'A few words. Empty lists the most relevant.'}},
        ['query'],
    ),
)
def recall(ctx, query=''):
    found = memory.recall(ctx.conn, ctx.user_id, query)
    return {
        'query': query,
        'memories': [{'memory_id': item['id'], 'kind': item['kind'], 'text': item['text']}
                     for item in found],
    }


@tool(
    name='search_journal',
    description=(
        'Search the journal entries the person wrote, by words, optionally '
        'between two dates. For "what did I write about stress in October". '
        'Returns dates and short excerpts with matches in [brackets]. Read only.'
    ),
    parameters=_obj(
        {
            'query': {'type': 'string'},
            'from': {'type': ['string', 'null'], 'description': 'YYYY-MM-DD or null.'},
            'to': {'type': ['string', 'null'], 'description': 'YYYY-MM-DD or null.'},
        },
        ['query', 'from', 'to'],
    ),
)
def search_journal(ctx, query='', **dates):
    date_from = _date_or_today(ctx, dates.get('from')) if dates.get('from') else None
    date_to = _date_or_today(ctx, dates.get('to')) if dates.get('to') else None
    if not (query or '').strip():
        raise ToolError('Give some words to search for.')
    return memory.search_journal(ctx.conn, ctx.user_id, query, date_from, date_to)


# --- applying -------------------------------------------------------------------

def _apply_memory(ctx, action, recompute):
    try:
        memory_id, effect = memory.add(ctx.conn, ctx.user_id, action.get('text'),
                                       kind=action.get('kind') or 'fact', source='said')
    except memory.MemoryInvalid as error:
        raise ToolError(str(error)) from error
    # None when it was already remembered: nothing changed, so nothing to undo.
    ctx.effect = effect
    return f'Remembered: {action.get("text")}' if effect else f'Already remembered: {action.get("text")}'


def _apply_forget(ctx, action, recompute):
    # The id comes back from the card and is checked again here: an edited
    # payload pointing at someone else's memory finds nothing.
    before = memory.delete(ctx.conn, ctx.user_id, action.get('memory_id'))
    if before is None:
        raise ToolError('That memory is already gone.')
    ctx.effect = {'before': {'ai_memories': [before]}, 'deleted': ['ai_memories']}
    return f'Forgot: {before["text"]}'


_APPLIERS['remember'] = _apply_memory
_APPLIERS['forget'] = _apply_forget
