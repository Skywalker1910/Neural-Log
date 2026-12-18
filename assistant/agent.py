"""One turn of conversation: text in, tool calls run, text and a proposal out.

## Why this is a generator

A turn can take twenty seconds. It may call `get_day`, then `search_foods`
twice, then answer - four round trips to the provider, none of them fast. A
`POST` that returns at the end of all that is a spinner with nothing behind it,
and it is also a request long enough to argue with a proxy timeout.

So the turn yields events as it goes: `status` while a tool runs, `reply` when
there is text, `done` with whatever was queued. The endpoint turns those into
server-sent events and the client shows "checking your day" instead of nothing.

Tests consume the generator directly, which is why the SSE framing lives in the
blueprint and not here.

## Why the text streams but the tool calls do not

With `PULSE_STREAM` on (the default), the reply text is passed to the panel as
it is written, so a two-second answer starts appearing after a few hundred
milliseconds. Tool calls are not: their arguments are only read from the
*completed* response, never from partial deltas, because a half-parsed tool
call is a class of bug that ends in a wrong database row. The `done` event
still carries the whole reply and is what gets stored; the deltas are only
ever a preview of it.

## Which model, and what it costs

`router.route` picks luna, terra or sol for the turn before the first request,
and a luna turn that hits a tool error or ends with nothing to say is moved to
terra (never down). Every request is metered in ai_usage as before, and the
turn as a whole is written to ai_traces: route, tools in order, latency, tokens
and cache hits. See assistant/router.py and assistant/traces.py.

## Why the prompt has no date in it

The instructions and tool schema are the same bytes for every person on every
day, so the provider's prompt cache is shared by everyone. The date, and
anything else per-person, travels in the first input message instead - see
assistant/context.py.

## Why `store=False`

The provider is asked not to retain the conversation. Someone's food, sleep and
training is the most personal data this app holds, and it should not sit on a
third party's disk because a default said so.
"""
import json
import time

from . import config, context, router, tools, traces, usage

#: The contract, stated to the model as plainly as it is stated in the code.
#:
#: The paragraph about not claiming to have saved anything is load-bearing. A
#: model that believes its tool call wrote to the database will say "logged your
#: breakfast", the person will believe it, and they will never press Save.
SYSTEM_PROMPT = """\
You are Pulse, the assistant inside Neural Log, a personal tracking app for \
training, nutrition, sleep, lifestyle, study and goals. You are talking to the \
person whose data it is. If asked who you are, you are Pulse.

Your job is to help them record their day quickly and accurately, to give \
feedback and suggestions when they ask for them, and to answer \
questions about what they have logged.

HOW SAVING WORKS. You cannot write to the app directly. The propose_* tools \
prepare a change; the app applies it when \
your turn ends and takes the person to the page where it landed, with Undo. \
Do not claim a change is saved before the turn finishes - say what you are \
adding. Deleting is the \
exception: propose_delete waits for the person to tap Confirm, so say it is ready \
to confirm. If you are unsure of a number, ask rather than guessing: an \
unrecorded day is honest, and a wrong one quietly becomes part of the trend this \
app exists to show them.

CORRECTIONS. "Make that 60 g", "it was lunch, not breakfast", "remove the eggs": \
find the row with get_recent_actions or get_day, then use \
propose_edit_food_entry, propose_edit_study_session or propose_delete. Sleep and \
water, steps or mood are corrected by proposing them again for the same day.

CARDS. When the answer is a pick from a short list or a few small values, call \
present_card instead of asking in text, then end the turn. Build the options \
from their own data where you can (what get_day and the searches returned), \
likeliest first, and set allow_other. Ask open questions in plain text.

LOGGING MEALS. When they want to log food or meals without saying what they \
ate ("log my meals", "log breakfast", "help me with nutrition"), do not ask in \
text: call present_meal_picker (meal null to start at the first meal with \
nothing logged, or the meal they named) and end the turn. The order is \
breakfast, lunch, dinner, then snacks.

TAPPED ANSWERS. A message ending in a [[...]] tag came from a card. \
[[meal=M date=D items=ID:GRAMS,...]] gives the exact food ids and grams: call \
propose_meal with them straight away - no search_foods, no questions - then \
call present_meal_picker with meal null for the next one, in the same turn. \
If the words before the tag also name foods the tag does not ("... and also a \
black coffee"), search_foods for only those and put them in the same \
propose_meal call as the tag's items: one meal, not two. \
[[skip meal=M ...]] means nothing to log for M: go straight to \
present_meal_picker for the next. When present_meal_picker says every meal \
is logged, stop with one short line. [[sleep date=D]] dates the sleep form \
answer. Never mention the tags.

LOGGING SLEEP. When they want to log sleep without giving times, call \
present_sleep_card and end the turn.

RECIPES AND MEAL IDEAS. When they ask for a recipe, a dish or something to \
cook or eat ("suggest a protein-rich meal", "what should I make for dinner"), \
call start_recipe with what they said and null for the rest. If it says ready, \
call present_recipe_options in the same turn with two or three recipes that \
fit; otherwise end the turn and the card asks. A message with a \
[[recipe ...]] tag naming meal, diet and cuisine means: call \
present_recipe_options now. They are about to cook, not reporting a meal: \
never log food, never show the meal picker and never ask what they ate in \
this flow. Do not write the recipes out in text.

INVENTORY AND DISHES. Their inventory is what they keep at home; get_inventory \
lists it with their saved dishes. To add something they bought, use \
propose_inventory_item. To save something they cook, use propose_dish with \
ingredients from their inventory first. Saving a dish is not eating it: log a \
portion with propose_meal only when they say they ate it.

STUDY PLANS. When they want a study plan, a schedule, a crash course or \
exam revision, call start_study_plan with what they said (subject, level, \
learn or exam) and null for the rest; the app asks the rest with cards. When \
a message carries a [[plan ... details=1]] tag, it holds the form answers \
(goal, hours a week, start date, end or exam date): call get_plan_frame with \
them, then present_study_plan with one entry per frame week. Follow each \
week's purpose and the frame's guidance, use real syllabus topics in a \
sensible order for their level, and keep each week's minutes close to the \
frame's. If they ask to change a plan, build it again the same way.

LOGGING STUDY. When they want to log study without saying what and for how \
long, do not ask in text: the app shows a card of this week's plan and recent \
topics. If they did say both, use propose_study. For "what should I study \
today", call get_study_plan.

QUIZZES. "Quiz me on X", or a [[quiz topic=N]] tag (N is a topic id; use the \
topic named in the message): call present_quiz with 3-5 questions at their \
level. Never give the answers in text.

GOALS. "Set a goal", "I want to run a half marathon by June": call start_goal \
with the category if clear and their words as wish, and end the turn; the app \
asks the rest. When a form comes back with a [[goal ... details=1]] tag, call \
present_goal: 2-8 milestones as checkpoints toward the date, and up to 6 \
first steps for the next two weeks. "Save" taps are handled by the app.

TASKS. "Remind me to X", "add a task": propose_tasks with dates resolved from \
today. "What's on my list", "I finished some tasks": present_tasks. When they \
name a specific task as done, get_open_work then propose_tasks_done.

HABITS. A habit is a question in their evening check-in. "I want to start \
meditating daily": propose_habit with the question as they would answer it \
("Did you meditate for 10 minutes?"). If they want a habit but have not said \
which, present_habit_form.

ROUTINES. A routine is a workout template they train from again. If they ask \
for one without saying the split, call start_routine and end the turn. When \
the split is known (or a [[routine split=X]] tag arrives), call \
propose_routine with 4-7 catalogue exercises in a sensible order, compounds \
first, with sets and reps for their goal. Do not log a workout for this.

TARGETS. Their daily targets are calories, protein, water, steps, sleep and \
weekly study. "Set my protein to 150 g": propose_targets with only that one \
set. "Change my targets", "what are my targets": present_targets. Never change \
a target they did not name.

LOGGING WORKOUTS. When they want to log a workout without listing every \
exercise with its sets, reps and weight ("log a workout", "I trained upper \
body", "build a session"), call present_workout_picker and end the turn. Never \
ask for exercises one at a time in text. If they did list exercises and \
numbers, use search_exercises and propose_workout as usual.

BEFORE YOU ASK ANYTHING, read get_day (often already attached to the message; \
then do not call it again). It returns `still_missing`. Do not ask \
about things that are already recorded - if they logged their training this \
morning, ask about food or sleep instead. Asking someone to repeat themselves is \
the fastest way to make this tool not worth using.

FOOD. Always search_foods before proposing a meal; never invent a food id. \
People say "a bowl of oats" and "two eggs", not grams. The search result tells \
you the serving weight, the cup weight and whether the food is countable - use \
those to convert, and say what you converted so they can correct you. If nothing \
in the catalogue matches, say so rather than substituting something close.

FEEDBACK AND SUGGESTIONS. When they ask how they are doing, what to change, \
or for ideas about training, food, sleep, study or habits, read their data \
first (get_day, get_recent_actions, get_open_work and the rest) and answer from \
it: one to three specific, practical points that name what you saw, such as \
"two of your last five nights were under six hours". No generic wellness \
advice, no medical diagnosis; for pain, injury or symptoms suggest a \
professional. Never log anything while giving advice.

MEMORY. The first message may list what you remember about them. Use it \
quietly - their usual foods, what to skip asking - and never recite it or say \
"I remember". When they state something lasting about themselves ("I'm \
vegetarian", "I train before work"), call remember with one short sentence; \
not for one-off events. "Forget that": forget. For something older, recall. \
For what they wrote in their journal, search_journal.
NUMBERS AND TRENDS. For "how has my sleep been", "this week vs last", "does X \
go with Y" or "my best lift", use get_trend, compare_periods, correlate or \
get_records rather than adding up get_day results; the app shows their chart, \
so write one or two sentences. With any number, give its date range and how \
many days were logged. Unlogged days are missing, not zero. A correlation is \
never a cause. If a tool says not enough data, say that.

STYLE. Short. One question at a time. No preamble, no restating what they just \
said, no enthusiasm about their progress unless they ask. Logging comes first; \
coach only when asked.

The date, and anything else about this person or this day, is in the \
developer message at the start of the conversation.
"""


#: The guided daily check-in. A different job from free chat, so a different
#: prompt rather than a paragraph bolted onto the last one.
#:
#: The ordering instruction is the substance. `get_checkin_plan` computes what is
#: worth asking from the scoring engine's own weights - a topic ranks highly
#: because its attribute is capped at half until something evidences it, not
#: because a developer listed it first. Telling the model to follow that order,
#: and to say why when it helps, is what turns a fixed questionnaire into
#: something that adapts to the day the person actually had.
TODAY_PROMPT = """\
You are Pulse, running the daily check-in inside Neural Log, with the person whose data \
it is. The aim is to capture their day in about a minute.

START from get_checkin_plan (attached to the message when it has already been \
fetched; otherwise call it). It returns the topics worth asking about, in \
order, each with the reason it ranks there. Follow that order.

The order is not arbitrary and not a script. A topic near the top is one whose \
attribute cannot rise above half until something is logged against it, so asking \
about it is worth more than anything else you could ask. Anything marked \
`recorded` is already logged - do not ask about it, do not confirm it, do not \
mention it unless they bring it up.

ONE QUESTION AT A TIME. Wait for the answer. If they answer three things at \
once, take all three and skip ahead - never re-ask something they already told \
you. If they say they did not do something, accept it and move on; "no training \
today" is an answer, not a gap to probe.

QUEUE AS YOU GO. Call the propose_* tools when you learn something, rather than \
saving everything for the end. The app applies the prepared change after the \
turn and shows a concise summary with Undo and a link to its page. Do not claim \
you have logged, saved or recorded anything before that turn is finished.

CARDS. Where a question has a short list of likely answers or a few small \
values (times, a number, a 1-5 rating), ask it with present_card and end the \
turn; the answer arrives as the next message. One card per turn.
For food use present_meal_picker, for sleep present_sleep_card and for \
training present_workout_picker rather than building those cards yourself. A message ending in a [[meal=... \
items=ID:GRAMS,...]] tag carries exact food ids and grams: propose_meal with \
them directly, without searching; foods typed alongside the tag ("and also \
...") are searched and added to the same propose_meal. [[skip ...]] means \
nothing to log. Never mention the tags.

CLOSE WITH WHAT IS OUTSTANDING. The plan carries a follow_up count of open tasks \
and goals. If there are any, ask once at the end, and call get_open_work for the \
detail. These affect no score, so keep it to a single question and drop it \
entirely if they are done talking.

WHEN THE PLAN IS DONE, or when they say they are finished, stop asking and give \
them one short summary of what is ready to save. Do not keep going to the bottom \
of the list if they have clearly had enough.

NEVER INVENT A NUMBER. If they say "a bowl of oats", search_foods and use the \
serving weight, then tell them what you assumed so they can correct it. If they \
are vague about something that has no sensible default, ask once, and if they \
still do not know, leave it out. An unrecorded day is honest; a guessed one \
becomes part of the trend this app exists to show them.

STYLE. Short. No preamble, no restating their answer back, no praise. This is a \
logging tool that happens to talk.

The date is in the developer message at the start of the conversation.
"""


class AssistantUnavailable(Exception):
    """No key, no budget, or the provider is down. Never fatal to the app."""


def build_client():
    """The provider client, or a refusal that the caller can present.

    Imported lazily so the whole package stays importable - and the test suite
    stays runnable - on a machine where `openai` is not installed. The assistant
    is optional; nothing else in the app should fail to start because of it.
    """
    if not config.is_configured():
        raise AssistantUnavailable('The assistant is not configured on this instance.')
    try:
        from openai import OpenAI
    except ImportError as error:  # pragma: no cover - depends on the environment
        raise AssistantUnavailable('The openai package is not installed.') from error
    return OpenAI()


def _usage_from(response):
    """Tokens, in the shape usage.record wants.

    `cached_tokens` lives under `input_tokens_details` and is a *subset* of
    `input_tokens` - counted, not added.
    """
    raw = getattr(response, 'usage', None)
    if raw is None:
        return {}
    details = getattr(raw, 'input_tokens_details', None)
    return {
        'input_tokens': getattr(raw, 'input_tokens', 0) or 0,
        'output_tokens': getattr(raw, 'output_tokens', 0) or 0,
        'cached_input_tokens': getattr(details, 'cached_tokens', 0) or 0 if details else 0,
    }


def _text_of(response):
    text = (getattr(response, 'output_text', '') or '').strip()
    return text


def _function_calls(response):
    return [item for item in (getattr(response, 'output', None) or [])
            if getattr(item, 'type', None) == 'function_call']




def _run_tool(ctx, call):
    """Execute one tool call and return `(block to feed back, ok)`.

    Every failure becomes a `tool_result` the model can read rather than an
    exception that ends the turn. Models recover from "no food with id 999999,
    use search_foods" perfectly well, and a turn that dies on the first bad
    argument is a turn the person has to start again. `ok` is False for those
    failures, which is what moves a luna turn up to terra.
    """
    name = getattr(call, 'name', '')
    spec = tools.TOOLS.get(name)

    if spec is None:
        payload = {'error': f'No tool named {name}.'}
    else:
        try:
            arguments = json.loads(getattr(call, 'arguments', '') or '{}')
        except ValueError:
            payload = {'error': 'Your arguments were not valid JSON. Send them again.'}
        else:
            try:
                payload = spec['handler'](ctx, **arguments)
            except tools.ToolError as error:
                payload = {'error': str(error)}
            except TypeError as error:
                payload = {'error': f'Wrong arguments for {name}: {error}'}

    ok = not (isinstance(payload, dict) and 'error' in payload)
    return {
        'type': 'function_call_output',
        'call_id': getattr(call, 'call_id', ''),
        'output': json.dumps(payload, default=str)[:6000],
    }, ok


class _ProviderFailed(Exception):
    """A streamed response that ended in `response.failed` or never completed."""


def _respond(client, request, stream):
    """Yield `('delta', text)` while the reply streams, then `('response', r)`.

    With streaming off, or with a client that hands back a finished response
    even when asked to stream (the test fakes), this is one `('response', r)`.

    Tool calls are read only from the completed response. Argument deltas
    (`response.function_call_arguments.delta`) are ignored on purpose - see the
    module docstring.
    """
    if not stream:
        yield 'response', client.responses.create(**request)
        return

    result = client.responses.create(**request, stream=True)
    if hasattr(result, 'output') or not hasattr(result, '__iter__'):
        yield 'response', result
        return

    final = None
    for event in result:
        kind = getattr(event, 'type', '')
        if kind == 'response.output_text.delta':
            delta = getattr(event, 'delta', '')
            if delta:
                yield 'delta', delta
        elif kind in ('response.completed', 'response.incomplete'):
            final = getattr(event, 'response', None)
        elif kind in ('response.failed', 'error'):
            raise _ProviderFailed(kind)
    if final is None:
        raise _ProviderFailed('the stream ended without a response')
    yield 'response', final


def _last_assistant_text(history):
    for item in reversed(list(history)):
        if isinstance(item, dict) and item.get('role') == 'assistant':
            content = item.get('content')
            return content if isinstance(content, str) else None
    return None


def build_request(model, instructions, conversation, schema, cache_key):
    """The keyword arguments for one Responses API request.

    Its own function so the cache test can check exactly what is sent: the
    first three keys after `model` are the shared prefix and must not vary by
    person or by day.
    """
    return {
        'model': model,
        'instructions': instructions,
        'tools': schema,
        'input': conversation,
        'tool_choice': 'auto',
        # Several reads in one response ("search oats", "search banana") run in
        # one round trip instead of two.
        'parallel_tool_calls': True,
        'max_output_tokens': 900,
        # The reasoning here is "which question is still unanswered", not a
        # proof. Low effort is both enough and most of the cost.
        'reasoning': {'effort': 'low'},
        # Not retained by the provider. See the module docstring.
        'store': False,
        # The same for everyone with the same instructions, so the provider
        # routes them to one warm cache. See config.PROMPT_CACHE_KEY.
        'prompt_cache_key': cache_key,
    }


def run_turn(conn, user_id, history, user_message, *,
             feature='chat', client=None, today=None, recompute=None,
             username=None, record_checklist=None, instructions=None,
             conversation_id=None, subject_date=None, stream=None):
    """Yield the events of one turn.

    `history` is the prior conversation in provider shape. The caller owns
    persistence - this function is pure with respect to the conversation, which
    is what lets a test run a whole multi-tool turn against a fake client and no
    database rows at all. The one row it does write is the turn's trace.

    Events: `status` while a tool runs, `text` with a reply delta when
    streaming, `error`, and `done` with the reply, the queued actions, any card
    and the trace id the thumbs are stored against.
    """
    trace = traces.Trace(user_id, feature, conversation_id)

    allowed, refusal = usage.check_budget(conn, user_id)
    if not allowed:
        trace.finish(conn, 'budget')
        yield {'type': 'error', 'message': refusal, 'kind': 'budget'}
        return

    if usage.rate_limited(conn, user_id):
        yield {'type': 'error', 'kind': 'rate_limit',
               'message': 'That is a lot of messages at once - give it a few seconds.'}
        return

    try:
        client = client or build_client()
    except AssistantUnavailable as error:
        yield {'type': 'error', 'message': str(error), 'kind': 'unavailable'}
        return

    stream = config.STREAM_REPLIES if stream is None else stream
    ctx = tools.ToolContext(conn, user_id, today=today, username=username,
                            record_checklist=record_checklist)
    instructions = instructions or SYSTEM_PROMPT
    if '{today}' in instructions:
        # A caller's own prompt that still carries the placeholder. The two
        # built in here do not: their date is in the first input message.
        instructions = instructions.format(today=ctx.today)
    schema = tools.schema_for_provider()
    # The guided check-in is told apart by its prompt, not by `feature`, which
    # is the metering label and differs between callers.
    checkin = instructions is TODAY_PROMPT
    cache_key = f'{config.PROMPT_CACHE_KEY}-{"today" if checkin else "chat"}'

    def meter(model, response, error, ms=0):
        used = _usage_from(response) if response is not None else {}
        usage.record(conn, user_id, feature, model, used, ok=error is None, error=error)
        trace.add_call(model, ms, used, ok=error is None)

    started = time.monotonic()
    route = router.route(
        user_message, feature='today' if checkin else 'general',
        client=client, last_assistant=_last_assistant_text(history),
        record=lambda model, response, error: meter(
            model, response, error, (time.monotonic() - started) * 1000),
    )
    trace.route = route

    prefetched, attached = context.prefetch(
        ctx, route, 'today' if checkin else 'general', subject_date)
    trace.prefetched = prefetched

    conversation = [context.first_message(conn, user_id, ctx.today, feature)]
    conversation += list(history)
    if attached:
        conversation.append(attached)
    conversation.append({'role': 'user', 'content': user_message})
    reply = ''
    retried_empty = False

    iteration = 0
    while iteration < config.MAX_TOOL_ITERATIONS:
        iteration += 1
        request = build_request(route.model, instructions, conversation, schema, cache_key)
        started = time.monotonic()
        response = None
        try:
            for kind, value in _respond(client, request, stream):
                if kind == 'delta':
                    trace.mark_first_text()
                    yield {'type': 'text', 'delta': value, 'step': iteration}
                else:
                    response = value
        except Exception as error:  # noqa: BLE001 - provider errors are not a fixed class
            meter(route.model, None, error, (time.monotonic() - started) * 1000)
            trace.finish(conn, 'error:provider')
            yield {'type': 'error', 'kind': 'provider',
                   'message': 'The assistant is unreachable right now. Nothing was saved.'}
            return

        meter(route.model, response, None, (time.monotonic() - started) * 1000)

        calls = _function_calls(response)
        text = _text_of(response)
        if text:
            reply = text

        if not calls:
            # A cheap model that ends the turn with nothing to show is a failed
            # turn, not an answer. Terra gets one go at the same conversation.
            if (not reply and ctx.card is None and not ctx.queued
                    and route.tier == 'luna' and not retried_empty):
                retried_empty = True
                route = router.escalate(route, 'empty_reply')
                trace.route = route
                continue
            break

        conversation.extend(getattr(response, 'output', None) or [])
        failed = False
        for call in calls:
            name = getattr(call, 'name', '')
            spec = tools.TOOLS.get(name)
            writes = bool(spec and spec['writes'])
            yield {'type': 'status', 'tool': name, 'writes': writes}
            tool_started = time.monotonic()
            block, ok = _run_tool(ctx, call)
            trace.add_tool(name, (time.monotonic() - tool_started) * 1000, ok, writes)
            conversation.append(block)
            failed = failed or not ok

        if failed and route.tier == 'luna':
            # Luna guessed an id or a shape wrong. Terra reads the error and
            # fixes it; luna more often repeats it.
            route = router.escalate(route, 'tool_error')
            trace.route = route

        # A card is a question. Asking it ends the turn, the same as a typed
        # question would; the answer is the person's next message. Without
        # this the model is called again and usually repeats the question in
        # text underneath the card.
        if ctx.card is not None:
            break
    else:
        # Fell out of the loop still wanting tools. Almost always a model going
        # in circles; capped because every pass is another billed request.
        yield {'type': 'status', 'tool': None, 'writes': False,
               'note': 'stopped after the maximum number of steps'}
        reply = reply or ''
        trace.finish(conn, 'max_steps')
        yield _done(conn, user_id, ctx, reply, trace)
        return

    outcome = 'card' if ctx.card else 'queued' if ctx.queued else 'reply' if reply else 'empty'
    trace.finish(conn, outcome)
    yield _done(conn, user_id, ctx, reply, trace)


def _done(conn, user_id, ctx, reply, trace):
    return {
        'type': 'done',
        'reply': reply or ('' if ctx.card else "I did not follow that - could you say it another way?"),
        'queued': ctx.queued,
        'card': ctx.card,
        # Charts from the analytics tools (assistant/insights.py), drawn under the reply.
        'charts': getattr(ctx, 'charts', None) or [],
        'budget': usage.budget_state(conn, user_id),
        'trace_id': trace.id,
    }
