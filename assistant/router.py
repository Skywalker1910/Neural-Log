"""Which model a Pulse turn runs on, and why.

## Why route at all

Most of what people send Pulse is transcription. "2 eggs for breakfast", a
tapped meal card, "what did I eat today?" - the work is finding a food id and
filling in a form, and the cheap model does it as well as the expensive one at
a tenth of the price. The rest is judgement: "make that 60 g" needs the right
row found, "plan two weeks of Spanish" needs a plan. Paying terra's rate for
the first kind is most of the bill and buys nothing.

## Why rules first

A rule is free, instant and explainable. A tapped card carries a `[[...]]` tag
that says exactly what it is, and a sentence that starts "delete" is not a
simple log whatever a classifier thinks. So the rules run first, and every
decision carries a `reason` that lands in the trace - "rule:simple_log",
"rule:correction" - which is what makes a wrong route findable afterwards.

Only a message the rules cannot place goes to luna for a one-word verdict, and
anything that goes wrong with that verdict (a timeout, an unparseable answer)
lands on terra. The safe default is the capable model, never the cheap one.

## Why escalation only goes up

A luna turn that hits a tool error or ends with nothing to say is switched to
terra for the rest of the turn (`agent.run_turn` does it, through `escalate`).
Nothing ever moves a turn *down*: a turn that started on terra was judged to
need it, and changing model mid-turn to save a fraction of a cent is how a
correction ends up half-applied.
"""
import json
import re
from dataclasses import dataclass, replace

from . import config


@dataclass(frozen=True)
class Route:
    """A decision: the tier, the concrete model, and the reason in a few words.

    `category` is the kind of turn the rules thought this was (log, read,
    correction, ...). The agent uses it to decide whether a `get_day` prefetch is
    worth attaching; the trace keeps it for the Admin view.
    """

    tier: str
    reason: str
    category: str = 'conversation'

    @property
    def model(self):
        return config.MODEL_TIERS.get(self.tier) or config.CHAT_MODEL


def escalate(route, why):
    """The same turn on terra, with the reason appended.

    A no-op on terra and sol: escalation never goes down, and sol is already
    above terra.
    """
    if route.tier != 'luna':
        return route
    return replace(route, tier='terra', reason=f'{route.reason}+escalated:{why}')


# --- the rules ------------------------------------------------------------------

#: Card tags whose next step is filling in a form with values the tag already
#: carries. Exact ids and grams arrive in the message; the model's whole job is
#: to copy them into propose_meal and show the next card.
_TAP_LUNA = re.compile(r'\[\[(?:skip )?meal=|\[\[sleep date=')

#: Card tags that start real generation: a study plan, a goal's milestones, a
#: quiz, recipes, a routine. Judgement, so never luna.
_TAP_GENERATE = re.compile(r'\[\[(?:plan|goal|quiz|recipe|routine)\b')

#: The heaviest of those: a whole multi-week plan or a goal's milestones from a
#: finished form. The only place sol is used, and only when it is switched on.
_TAP_HEAVY = re.compile(r'\[\[(?:plan|goal)\b[^\]]*details=1')

_CORRECTION = re.compile(
    r"\b(make (?:that|it|the)|change|instead|actually|wrong|not (?:breakfast|lunch|dinner|a snack)|"
    r"was (?:lunch|dinner|breakfast)|delete|remove|undo|fix|correct|edit|scratch that|"
    r"take (?:that|it) (?:off|out)|didn'?t)\b",
    re.IGNORECASE,
)

_JUDGEMENT = re.compile(
    r"\b(plan|schedule|suggest|recipe|ideas?|should i|how am i|how do i|how can i|why|advice|"
    r"goal|routine|quiz|improve|better|compare|trend|recommend|help me|what if|explain|"
    r"feedback|progress|motivat|habit|target|remind)\b",
    re.IGNORECASE,
)

_LOG_VERB = re.compile(
    r"\b(i (?:had|ate|drank|slept|woke|went to bed|walked|ran|studied|did|trained|lifted)|"
    r"had|ate|drank|slept|for (?:breakfast|lunch|dinner|a snack|snack)|"
    r"\d[\d,]* (?:steps|ml|l|litres?|liters?|glasses?|cups?|minutes?|mins?|hours?|hrs?|g|grams?|kcal))\b",
    re.IGNORECASE,
)

_PORTION = re.compile(
    r"^(?:an? |one |two |three |half (?:a |an )?|\d+(?:\.\d+)? ?)?"
    r"(?:(?:bowl|cup|glass|slice|plate|handful|serving|scoop|pack|packet|can|bottle|piece)s? of\b|"
    r"\d+(?:\.\d+)? ?(?:g|grams?|ml)\b|\d+ \w+)",
    re.IGNORECASE,
)

_READ = re.compile(
    r"^(?:what (?:did|have) i (?:eat|eaten|log|logged|had|have|do|done)|"
    r"what(?:'s| is) (?:logged|left|missing)|how much (?:protein|water|sleep|did i)|"
    r"how many (?:calories|kcal|steps)|show me|what are my|did i log)",
    re.IGNORECASE,
)

_SMALLTALK = re.compile(
    r"^(?:hi|hey|hello|thanks|thank you|thx|ok|okay|cool|great|good (?:morning|evening|night))[\s!.]*$",
    re.IGNORECASE,
)

#: Past this, a message is doing more than one simple thing.
_LONG = 220


def rules(message, feature='general'):
    """A `Route` the rules are sure of, or None when they cannot tell.

    Ordered from most to least specific. Tags first, because a tag is the
    client telling us exactly what the message is; then the things that must
    never be cheap (corrections, deletes, planning); then the things that are
    clearly cheap.
    """
    text = (message or '').strip()

    if _TAP_HEAVY.search(text):
        if config.SOL_ENABLED:
            return Route('sol', 'rule:heavy_generation', 'generate')
        return Route('terra', 'rule:generation_tap', 'generate')
    if _TAP_GENERATE.search(text):
        return Route('terra', 'rule:generation_tap', 'generate')
    if _TAP_LUNA.search(text):
        return Route('luna', 'rule:card_tap', 'log')
    if '[[' in text:
        # A tag this version does not recognise. Do not guess.
        return Route('terra', 'rule:unknown_tag', 'conversation')

    if feature == 'today':
        # The guided check-in decides what to ask next from a ranked plan and
        # reads several answers out of one sentence. Judgement, every turn.
        return Route('terra', 'rule:checkin', 'checkin')

    if len(text) > _LONG or text.count('?') > 1:
        return Route('terra', 'rule:long', 'conversation')
    if _CORRECTION.search(text):
        return Route('terra', 'rule:correction', 'correction')
    if _JUDGEMENT.search(text):
        return Route('terra', 'rule:judgement', 'judgement')
    if _SMALLTALK.match(text):
        return Route('luna', 'rule:smalltalk', 'conversation')
    if _READ.search(text):
        return Route('luna', 'rule:simple_read', 'read')
    if '?' not in text and (_LOG_VERB.search(text) or _PORTION.search(text)):
        return Route('luna', 'rule:simple_log', 'log')
    return None


# --- when the rules cannot tell -------------------------------------------------

#: Fixed text, so the classifier's own prefix caches too.
CLASSIFIER_PROMPT = """\
You route messages for Pulse, a personal tracking assistant. Decide which \
model should handle the message.

simple: a single plain log of food, sleep, water, steps, mood, study or a \
workout with the details given; a direct read of what is already logged; a \
short reply such as "yes", "no" or a number answering the question just asked.
complex: anything else - corrections, deletions, plans, advice, feedback, \
recipes, goals, several things at once, or anything unclear.

When unsure, answer complex."""

_CLASSIFIER_FORMAT = {
    'format': {
        'type': 'json_schema',
        'name': 'route',
        'strict': True,
        'schema': {
            'type': 'object',
            'properties': {'route': {'type': 'string', 'enum': ['simple', 'complex']}},
            'required': ['route'],
            'additionalProperties': False,
        },
    },
}


def classify(client, message, last_assistant=None, *, record=None):
    """Ask luna whether a message is simple. Returns a Route, never raises.

    `record(model, response_or_None, error)` is called once so the request is
    metered like every other; the agent passes a closure over usage.record.
    Any failure is terra: an outage in the router must not make Pulse dumber.
    """
    model = config.MODEL_TIERS['luna']
    content = message.strip()
    if last_assistant:
        # A bare "yes" means nothing without the question it answers.
        content = f'Pulse just said: {last_assistant.strip()[:400]}\n\nThey replied: {content}'
    try:
        response = client.responses.create(
            model=model,
            instructions=CLASSIFIER_PROMPT,
            input=[{'role': 'user', 'content': content[:1200]}],
            text=_CLASSIFIER_FORMAT,
            # Reasoning tokens count against this, so it is not 5 even though
            # the answer is one word.
            max_output_tokens=200,
            reasoning={'effort': 'low'},
            store=False,
            prompt_cache_key=f'{config.PROMPT_CACHE_KEY}-router',
        )
    except Exception as error:  # noqa: BLE001 - provider errors are not a fixed class
        if record:
            record(model, None, error)
        return Route('terra', 'classify:failed', 'conversation')

    if record:
        record(model, response, None)
    try:
        verdict = json.loads((getattr(response, 'output_text', '') or '').strip())['route']
    except (ValueError, KeyError, TypeError):
        return Route('terra', 'classify:unparsed', 'conversation')
    if verdict == 'simple':
        return Route('luna', 'classify:simple', 'simple')
    return Route('terra', 'classify:complex', 'conversation')


def route(message, feature='general', *, client=None, last_assistant=None, record=None):
    """The decision for one turn.

    With the router switched off, everything is terra - the behaviour before
    this module existed. With classification off, or no client to classify
    with, a message the rules cannot place is terra too.
    """
    if not config.ROUTER_ENABLED:
        return Route('terra', 'router:off', 'conversation')
    decided = rules(message, feature)
    if decided is not None:
        return decided
    if config.ROUTER_CLASSIFY and client is not None:
        return classify(client, message, last_assistant, record=record)
    return Route('terra', 'default', 'conversation')
