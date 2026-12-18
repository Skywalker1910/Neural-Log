"""A photo of a plate, turned into a meal to check and save.

Logging a plate of food item by item is the slowest thing in the app: search
rice, guess the grams, search dal, guess again. A photo can do the naming and
the first guess at portions in one go, and leave the person to correct numbers
rather than type them.

## The division of labour

The same rule as the label scanner, one step further.

**The model names what is on the plate and estimates how much of each.** That
is judgement - plate size, depth of a bowl, how a portion of rice usually
looks - which is why this call uses the chat model by default rather than the
cheap extraction one (`OPENAI_VISION_MODEL` overrides it).

**The code decides what each item is and what it contains.** Names are matched
to the person's own dishes first, then their inventory, then the catalogue, by
the same strict matcher recipe suggestions use: "rice" must not become "rice
cakes". Nutrition always comes from the matched food row. The model is never
asked for calories, so it cannot invent them.

**The person decides what is saved.** The result is an ordinary pending
proposal holding one meal action, so it shows on the same card Pulse uses:
every portion editable, an item that matched nothing listed for them to pick a
food for, and nothing written until Save - after which Undo works as always.

## What is not stored

The photograph. It lives in memory for one request, goes to the provider with
`store=False`, and is never written to disk or to the database.
"""
import json
import os
from datetime import datetime

import locks
import pantry

from . import config, recipes, tools, usage

#: Judgement, not transcription, so the chat model unless told otherwise.
OPENAI_VISION_MODEL = (os.environ.get('OPENAI_VISION_MODEL') or config.CHAT_MODEL).strip()

MEALS = ('breakfast', 'lunch', 'dinner', 'snack')
MAX_ITEMS = 12

PLATE_TOOL = {
    'type': 'function',
    'name': 'record_plate',
    'description': 'Report the foods visible in the photograph and how much of each.',
    'strict': True,
    'parameters': {
        'type': 'object',
        'properties': {
            'is_food': {
                'type': 'boolean',
                'description': 'False if the photograph does not show food or drink to be eaten.',
            },
            'items': {
                'type': 'array',
                'description': 'One entry per distinct food or drink, largest portion first.',
                'items': {
                    'type': 'object',
                    'properties': {
                        'name': {
                            'type': 'string',
                            'description': (
                                'A plain catalogue-style name: "Basmati rice, cooked", '
                                '"Chicken curry", "Naan", "Apple", "Black coffee".'
                            ),
                        },
                        'estimated_grams': {
                            'type': 'number',
                            'description': 'Your estimate of the portion as served, in grams (ml for drinks).',
                        },
                        'confidence': {
                            'type': 'string',
                            'enum': ['high', 'medium', 'low'],
                            'description': 'How sure you are of the identity and the amount together.',
                        },
                    },
                    'required': ['name', 'estimated_grams', 'confidence'],
                    'additionalProperties': False,
                },
            },
        },
        'required': ['is_food', 'items'],
        'additionalProperties': False,
    },
}

INSTRUCTIONS = """\
You are looking at a photograph of a meal: a plate, a bowl, a snack or a drink.

List each distinct food or drink you can see, and estimate the portion of each \
in grams as served (millilitres for drinks). Use the plate, bowl, cutlery and \
hands for scale. A mixed dish that is clearly one thing (a curry, a lasagne, a \
salad) is one item; separate things on the plate (rice beside dal) are separate \
items.

Name each item the way a food catalogue would, in plain words: "Basmati rice, \
cooked", "Dal tadka", "Grilled chicken breast", "Green salad". No brand names \
unless printed on the packet. Never report calories or macros: they are \
looked up elsewhere from what you name.

If you cannot tell what something is, give your best plain guess and mark it \
low confidence rather than leaving it out. If the photograph is not of food, \
set is_food false and return no items.
"""


class MealPhotoError(Exception):
    """The photograph could not be turned into a meal, worded for the person."""


def _default_meal(now=None):
    hour = (now or datetime.now()).hour
    if hour < 11:
        return 'breakfast'
    if hour < 16:
        return 'lunch'
    if hour < 21:
        return 'dinner'
    return 'snack'


# --- matching ------------------------------------------------------------------------

def _dish_match(conn, user_id, name):
    """One of their own dishes whose name is the item's name, near enough."""
    wanted = {word for word in recipes._words(name) if word not in recipes._PREP}
    if not wanted:
        return None
    best, best_score = None, None
    for row in conn.execute(
            'SELECT r.name, f.id, f.name AS food_name FROM recipes r JOIN foods f ON f.id = r.food_id '
            'WHERE r.user_id = ? AND r.archived = 0 AND f.archived = 0', (user_id,)):
        have = {word for word in recipes._words(row['name']) if word not in recipes._PREP}
        if not have or not (have <= wanted or wanted <= have):
            continue
        score = len(have ^ wanted)
        if best_score is None or score < best_score:
            best, best_score = row, score
    return best


def match_item(conn, user_id, name, inventory_ids=None):
    """`(food_id, food_name, origin)` for a named item, or None.

    Their dishes first (someone who saved "Mum's rajma" and photographs it means
    that), then the catalogue with their inventory preferred - see
    recipes.match_food for why the catalogue match is strict.
    """
    dish = _dish_match(conn, user_id, name)
    if dish is not None:
        return dish['id'], dish['food_name'], 'dish'
    if inventory_ids is None:
        inventory_ids = pantry.inventory_food_ids(conn, user_id)
    food = recipes.match_food(conn, user_id, name, prefer=inventory_ids)
    if food is None:
        return None
    return food['id'], food['name'], 'inventory' if food['id'] in inventory_ids else 'library'


def suggestions(conn, user_id, name, inventory_ids, limit=4):
    """A few loose candidates for an item that matched nothing, to tap instead of search."""
    words = [word for word in recipes._words(name) if word not in recipes._PREP and len(word) > 2]
    if not words:
        return []
    clauses = ' OR '.join('name LIKE ?' for _ in words)
    rows = conn.execute(
        f'SELECT id, name, source FROM foods WHERE (user_id IS NULL OR user_id = ?) AND archived = 0 '
        f'AND ({clauses}) LIMIT 60',
        (user_id, *[f'%{word[:-1] if len(word) > 4 else word}%' for word in words]),
    ).fetchall()

    def origin(row):
        if row['source'] == 'recipe':
            return 'dish'
        return 'inventory' if row['id'] in inventory_ids else 'library'

    def rank(row):
        hits = sum(1 for word in words if word in set(recipes._words(row['name'])))
        return (0 if origin(row) != 'library' else 1, -hits, len(row['name']))

    return [{'food_id': row['id'], 'name': row['name'], 'origin': origin(row)}
            for row in sorted(rows, key=rank)[:limit]]


# --- the call -----------------------------------------------------------------------

def _read_plate(conn, user_id, image_bytes, media_type, client):
    allowed, refusal = usage.check_budget(conn, user_id)
    if not allowed:
        raise MealPhotoError(refusal)
    if usage.rate_limited(conn, user_id):
        raise MealPhotoError('That is a lot of photos at once - give it a few seconds.')

    if client is None:
        from . import agent
        try:
            client = agent.build_client()
        except agent.AssistantUnavailable as error:
            raise MealPhotoError(str(error)) from error

    from .label import _data_url
    model = OPENAI_VISION_MODEL
    try:
        response = client.responses.create(
            model=model,
            instructions=INSTRUCTIONS,
            input=[{
                'role': 'user',
                'content': [
                    {'type': 'input_text', 'text': 'What is on this plate, and how much?'},
                    {'type': 'input_image', 'image_url': _data_url(image_bytes, media_type)},
                ],
            }],
            tools=[PLATE_TOOL],
            tool_choice='required',
            max_output_tokens=500,
            store=False,
        )
    except Exception as error:  # noqa: BLE001 - provider errors are not a fixed class
        usage.record(conn, user_id, 'meal_photo', model, ok=False, error=error)
        raise MealPhotoError('The photo reader is unreachable right now. Try again shortly.') from error

    from .agent import _usage_from
    usage.record(conn, user_id, 'meal_photo', model, _usage_from(response))

    call = next((item for item in (getattr(response, 'output', None) or [])
                 if getattr(item, 'type', None) == 'function_call'), None)
    if call is None:
        raise MealPhotoError('Could not make out that photo. Try again in better light.')
    try:
        return json.loads(getattr(call, 'arguments', '') or '{}')
    except ValueError as error:
        raise MealPhotoError('The photo reader returned something unreadable. Try again.') from error


def _queue_proposal(conn, user_id, action):
    """A pending proposal holding this one meal, replacing any other pending card.

    Its own row rather than merged into a conversation's: the photo is not part
    of a chat. Any other pending card is superseded, which keeps the rule that
    there is never more than one live Save button.
    """
    conn.execute(
        "UPDATE ai_proposals SET status = 'superseded', resolved_at = CURRENT_TIMESTAMP "
        "WHERE user_id = ? AND status = 'pending'", (user_id,))
    cursor = conn.execute('INSERT INTO ai_proposals (conversation_id, user_id, actions) VALUES (NULL, ?, ?)',
                          (user_id, json.dumps([action])))
    conn.commit()
    return cursor.lastrowid


def read_plate(conn, user_id, image_bytes, media_type, meal=None, date=None, today=None, client=None):
    """One vision call, then matching in code. Returns the proposal and the items.

    Raises MealPhotoError with something the person can act on.
    """
    meal = meal if meal in MEALS else _default_meal()
    ctx = tools.ToolContext(conn, user_id, today=today)
    try:
        day = tools._date_or_today(ctx, date)
    except tools.ToolError as error:
        raise MealPhotoError(str(error)) from error

    extracted = _read_plate(conn, user_id, image_bytes, media_type, client)
    raw_items = [item for item in (extracted.get('items') or []) if isinstance(item, dict)][:MAX_ITEMS]
    if not extracted.get('is_food') or not raw_items:
        raise MealPhotoError('No food found in that photo. Try again with the plate filling the frame.')

    inventory_ids = pantry.inventory_food_ids(conn, user_id)
    items, matched = [], []
    for raw in raw_items:
        name = str(raw.get('name') or '').strip()[:80]
        try:
            grams = float(raw.get('estimated_grams') or 0)
        except (TypeError, ValueError):
            grams = 0
        if not name or grams <= 0:
            continue
        grams = round(min(grams, 2000.0))
        confidence = raw.get('confidence') if raw.get('confidence') in ('high', 'medium', 'low') else 'low'
        found = match_item(conn, user_id, name, inventory_ids)
        entry = {'name': name, 'estimated_grams': grams, 'confidence': confidence,
                 'food': None, 'suggestions': []}
        if found:
            food_id, food_name, origin = found
            entry['food'] = {'id': food_id, 'name': food_name, 'origin': origin}
            matched.append({'food_id': food_id, 'name': food_name, 'grams': grams})
        else:
            entry['suggestions'] = suggestions(conn, user_id, name, inventory_ids)
        items.append(entry)
    if not items:
        raise MealPhotoError('No food found in that photo. Try again with the plate filling the frame.')

    if matched:
        try:
            tools.propose_meal(ctx, date=day, meal=meal, items=matched)
        except tools.ToolError as error:
            raise MealPhotoError(str(error)) from error
        action = ctx.queued[0]
        action['summary'] = f'From your photo: {action["summary"]}'
    else:
        # Nothing matched, so the card starts empty and fills from the picks.
        if locks.is_locked(day, ctx.today):
            raise MealPhotoError(str(locks.EntryLocked(day)))
        action = {'type': 'meal', 'date': day, 'meal': meal, 'items': [],
                  'summary': f'From your photo: {meal.title()} on {day}'}
    action['source'] = 'meal_photo'

    proposal_id = _queue_proposal(conn, user_id, action)
    unmatched = [item for item in items if item['food'] is None]
    return {
        'proposal': {'id': proposal_id, 'actions': [action]},
        'items': items,
        'unmatched': unmatched,
        'meal': meal,
        'date': day,
    }
