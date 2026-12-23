"""What goes into the first input message of a turn, rather than the instructions.

## Why it is not in the instructions

The provider caches the start of every request: the tool definitions, then the
instructions, then the input, for as long as they match byte for byte. Today
that shared start is about 8,500 tokens - 39 tool schemas and the prompt - and
it is the same for every person on every day, *if nothing personal is in it*.

The date used to be. "Today's date is 2026-12-17" sat at the bottom of the
instructions, so the cached prefix ended there and was rebuilt every midnight,
and anything else per-person put there (memories, preferences) would have
split the cache per account. Ten people would each warm their own copy of the
same 8,500 tokens.

So the instructions and tool schema are fixed text, and everything that
varies - the date now, memories later (workstream A) - is a developer message
at the front of the input. `tests/test_pulse_speed.py` asserts the prefix is
identical for two people on two dates, which is what keeps it that way.

## The hook

`context_blocks(conn, user_id, today)` returns a list of short text blocks.
Today it returns only the date. Memory plugs in here by appending its own block;
nothing in the agent loop needs to change for it.

## Prefetch

Nearly every free-chat turn used to start with the model asking for `get_day`:
a whole round trip, at full prefix cost, to read something the server could
have attached. `prefetch` runs the same read-only tool function up front and
attaches its result next to the new message, labelled so the model does not
ask again. It is skipped where it would be wasted (a tapped card whose next
step needs other data, a plan being generated) and never runs a write.
"""
import json
from datetime import date as _date

from . import config, tools


def date_block(today):
    """The date, with the one interpretation people rely on most."""
    try:
        weekday = _date.fromisoformat(today).strftime('%A')
    except ValueError:
        weekday = ''
    label = f'{weekday} {today}'.strip()
    return (f"Today's date is {label}. When someone says \"last night\" they usually mean "
            'the sleep that ended this morning. Logs (meals, workouts, sleep, lifestyle, '
            'study sessions, check-ins) go on today unless the person names an earlier '
            'day, and never on a future date; plans, tasks and goals may be dated ahead.')


def context_blocks(conn, user_id, today, feature='general'):
    """Per-person, per-day text for the front of the input. See the module docstring.

    Each block is a short paragraph. Keep the order stable within a day: the
    blocks sit before the conversation history, so changing them mid-day
    re-bills the history that follows.
    """
    blocks = [date_block(today)]
    # Confirmed memories (workstream A). Per person, so they ride here and
    # never in `instructions`; never raises, so a locked table costs a worse
    # turn rather than no turn.
    from . import memory
    remembered = memory.context_message(conn, user_id)
    if remembered:
        blocks.append(remembered['content'])
    return blocks


def first_message(conn, user_id, today, feature='general'):
    """The developer message every turn's input starts with."""
    return {'role': 'developer', 'content': '\n\n'.join(context_blocks(conn, user_id, today, feature))}


#: Route categories where the next thing the model reads is the day itself.
#: "generate" (a plan, a goal, a quiz) needs other data; a tapped meal card goes
#: straight to propose_meal and the next picker, which read what they need.
_GET_DAY_CATEGORIES = {'log', 'read', 'correction', 'judgement', 'conversation', 'simple'}


def prefetch(ctx, route, feature, subject_date=None):
    """`(names, message)` - the reads attached up front, or `([], None)`.

    Runs the tool handlers directly, the same functions the model would have
    called, so the result is exactly what a `get_day` round trip would have
    returned. Errors are swallowed: a prefetch is an optimisation, and the model
    can still call the tool itself.
    """
    if not config.PREFETCH_ENABLED or route.reason in ('rule:card_tap', 'rule:smalltalk'):
        return [], None

    if feature == 'today':
        name, arguments = 'get_checkin_plan', {'date': subject_date or ctx.today}
    elif route.category in _GET_DAY_CATEGORIES:
        name, arguments = 'get_day', {'date': ctx.today}
    else:
        return [], None

    try:
        result = tools.TOOLS[name]['handler'](ctx, **arguments)
    except Exception:  # noqa: BLE001 - see the docstring
        return [], None

    body = json.dumps(result, default=str, separators=(',', ':'))[:6000]
    return [name], {
        'role': 'developer',
        'content': (f'Already fetched for this message, so do not call {name} for '
                    f'{arguments["date"]} again this turn:\n{name}({arguments["date"]}) = {body}'),
    }
