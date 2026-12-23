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
cakes". A matched item's nutrition always comes from its food row.

**Something the app has never heard of is added, not dropped.** A plate is
rarely all catalogue foods - a dressing, a garnish, a brand of noodles. The
model also gives a per-100 g estimate for every item, and it is used for one
thing only: an item that matched nothing becomes a new food in the person's
inventory, marked as estimated on the card, so it can be corrected later.
Dropping it would log a 700 kcal bowl as 270.

**A dish is logged as a dish.** When the photo is one composed thing (a rice
bowl, a salad, a curry with toppings) the model names it, and the card offers to
log it as that one dish - its ingredients saved as a recipe, one line in the
meal - or as separate items. After saving, Pulse asks whether it should go in
the recipe book; until then the dish is kept out of the book and the food list.

**The person decides what is saved.** The result is an ordinary pending
proposal, so nothing is written until Save - every portion editable, items
removable, more ingredients addable - and Undo works as always.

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
MAX_ITEMS = 16

#: Names the model uses that the catalogue spells differently.
ALIASES = {
    'cilantro': 'coriander leaves', 'scallion': 'spring onion', 'scallions': 'spring onion',
    'green onion': 'spring onion', 'green onions': 'spring onion', 'edamame beans': 'edamame',
'jalapeno': 'jalapeño pepper', 'jalapenos': 'jalapeño pepper',
    'jalapeño': 'jalapeño pepper', 'jalapeños': 'jalapeño pepper', 'prawns': 'prawns, cooked',
    'sriracha mayo': 'spicy mayo', 'sriracha mayonnaise': 'spicy mayo',
}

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
            'dish_name': {
                'type': ['string', 'null'],
                'description': (
                    'If everything shown is one composed dish served together (a bowl, a salad, '
                    'a curry with its rice), its everyday name, e.g. "Spicy shrimp rice bowl". '
                    'Null for separate foods (an apple and a coffee).'
                ),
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
                        'category': {
                            'type': 'string',
                            'enum': sorted(pantry.FOOD_CATEGORIES),
                            'description': 'What kind of food it is.',
                        },
                        'per_100g': {
                            'type': 'object',
                            'description': (
                                'Typical nutrition per 100 g of this item as served. Used only when '
                                'the app does not know the food, and shown as an estimate.'
                            ),
                            'properties': {
                                'kcal': {'type': 'number'},
                                'protein_g': {'type': 'number'},
                                'carbs_g': {'type': 'number'},
                                'fat_g': {'type': 'number'},
                            },
                            'required': ['kcal', 'protein_g', 'carbs_g', 'fat_g'],
                            'additionalProperties': False,
                        },
                    },
                    'required': ['name', 'estimated_grams', 'confidence', 'category', 'per_100g'],
                    'additionalProperties': False,
                },
            },
        },
        'required': ['is_food', 'dish_name', 'items'],
        'additionalProperties': False,
    },
}

INSTRUCTIONS = """\
You are looking at a photograph of a meal: a plate, a bowl, a snack or a drink.

List every component you can see and estimate the portion of each in grams as \
served (millilitres for drinks): the main foods, and also the smaller things - \
sauces and dressings, herbs, sliced chillies, seeds, nuts, garnishes. A drizzle \
of dressing is still an item (about 15-30 g); a sprinkle of sesame is about \
3-5 g. Use the plate, bowl, cutlery and hands for scale. Something blended so \
its parts cannot be seen (a curry sauce, a smoothie) is one item.

If it is all one composed dish (a rice bowl, a poke bowl, a salad, a curry with \
its rice), give dish_name, and still list its components as items.

Name each item the way a food catalogue would, in plain words: "White rice, \
cooked", "Shrimp, cooked", "Edamame", "Cucumber", "Spicy mayo". No \
brand names unless printed on the packet. For each, give typical nutrition per \
100 g as served; it is only used for foods the app does not already know.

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
    name = ALIASES.get(name.strip().lower(), name)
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
            max_output_tokens=1400,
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
    items, logged = [], []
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
                 'food': None, 'suggestions': [], 'new': False}
        if found:
            food_id, food_name, origin = found
            entry['food'] = {'id': food_id, 'name': food_name, 'origin': origin}
            logged.append({'food_id': food_id, 'name': food_name, 'grams': grams,
                           'origin': origin, 'confidence': confidence, 'new_food': None})
        else:
            new_food = _new_food(name, raw)
            if new_food is not None:
                # Not known yet: it becomes theirs, with the model's estimate.
                entry['new'] = True
                logged.append({'food_id': None, 'name': new_food['name'], 'grams': grams,
                               'origin': 'new', 'confidence': confidence, 'new_food': new_food})
            else:
                entry['suggestions'] = suggestions(conn, user_id, name, inventory_ids)
        items.append(entry)
    if not items:
        raise MealPhotoError('No food found in that photo. Try again with the plate filling the frame.')
    if locks.is_locked(day, ctx.today):
        raise MealPhotoError(str(locks.EntryLocked(day)))
    if day > ctx.today:
        raise MealPhotoError(f'{day} has not happened yet. A meal is logged on today or an earlier day.')

    dish_name = str(extracted.get('dish_name') or '').strip()[:80] or None
    as_dish = bool(dish_name) and len(logged) >= 2
    action = {
        'type': 'photo_meal', 'date': day, 'meal': meal, 'as_dish': as_dish,
        'name': dish_name or '', 'items': logged, 'source': 'meal_photo',
    }
    action['summary'] = summarise(conn, user_id, action)

    proposal_id = _queue_proposal(conn, user_id, action)
    unmatched = [item for item in items if item['food'] is None and not item['new']]
    return {
        'proposal': {'id': proposal_id, 'actions': [action]},
        'items': items,
        'unmatched': unmatched,
        'dish_name': dish_name,
        'meal': meal,
        'date': day,
    }


def _new_food(name, raw):
    """A food of their own from the model's estimate, or None if it is not usable."""
    per = raw.get('per_100g') if isinstance(raw.get('per_100g'), dict) else {}
    data = {
        'name': name[:1].upper() + name[1:],
        'category': raw.get('category') or 'prepared',
        'kcal_per_100g': per.get('kcal'),
        'protein_per_100g': per.get('protein_g'),
        'carbs_per_100g': per.get('carbs_g'),
        'fat_per_100g': per.get('fat_g'),
    }
    try:
        return pantry.clean_food(data)
    except pantry.PantryError:
        return None


def _per_100g(conn, user_id, item):
    if item.get('food_id'):
        row = conn.execute(
            'SELECT kcal_per_100g FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
            (item['food_id'], user_id)).fetchone()
        return row['kcal_per_100g'] if row else 0
    return float((item.get('new_food') or {}).get('kcal_per_100g') or 0)


def summarise(conn, user_id, action):
    """One line for the card and the action log, with the rough calories."""
    items = action.get('items') or []
    kcal = round(sum(_per_100g(conn, user_id, item) * float(item.get('grams') or 0) / 100 for item in items))
    meal = str(action.get('meal') or 'meal').title()
    if action.get('as_dish') and action.get('name'):
        return f'{meal}: {action["name"]} ({len(items)} ingredients, about {kcal} kcal)'
    names = ', '.join(f'{item.get("name")} {float(item.get("grams") or 0):g} g' for item in items)
    return f'{meal}: {names} (about {kcal} kcal)'


# --- saving ------------------------------------------------------------------------

def _apply_photo_meal(ctx, action, recompute):
    """New foods into the inventory, then the meal - as one dish or as items.

    The action may be the person's edited copy (store._reconcile keeps only its
    type), so every value is checked again here: food ids must be theirs or the
    library's, a new food passes the same rules as any food they add by hand,
    and the date lock was checked before this runs (DATED_ACTIONS).
    """
    import nutrition_api

    meal = action.get('meal') if action.get('meal') in MEALS else 'snack'
    raw = [item for item in (action.get('items') or []) if isinstance(item, dict)][:30]
    if not raw:
        raise tools.ToolError('Nothing to log: every item was taken out.')

    created_foods, created_pantry, resolved = [], [], []
    try:
        for item in raw:
            try:
                grams = float(item.get('grams') or 0)
            except (TypeError, ValueError):
                grams = 0
            if not 0 < grams <= 3000:
                raise tools.ToolError(f'{item.get("name") or "An item"}: {grams:g} g is not a plausible portion.')
            if item.get('food_id'):
                food_id = tools._own_food(ctx, item['food_id'])
                name = ctx.conn.execute('SELECT name FROM foods WHERE id = ?', (food_id,)).fetchone()['name']
            else:
                data = dict(item.get('new_food') or {})
                data['name'] = (item.get('name') or data.get('name') or '').strip()
                food_id = pantry.create_custom_food(ctx.conn, ctx.user_id, data)
                created_foods.append(food_id)
                pantry_id, was_new, _ = pantry.add_item(ctx.conn, ctx.user_id, food_id)
                if was_new:
                    created_pantry.append(pantry_id)
                name = data['name']
            resolved.append({'food_id': food_id, 'name': name, 'grams': round(grams, 1)})
    except pantry.PantryError as error:
        ctx.conn.rollback()
        raise tools.ToolError(str(error)) from error

    dish_name = str(action.get('name') or '').strip()[:80]
    recipe_id = dish_food = None
    if action.get('as_dish') and dish_name:
        ingredients = nutrition_api._load_ingredients(
            ctx.conn, [{'food_id': item['food_id'], 'grams': item['grams']} for item in resolved], ctx.user_id)
        if not ingredients:
            ctx.conn.rollback()
            raise tools.ToolError('None of those ingredients are foods you can use.')
        recipe_id = nutrition_api.create_recipe(ctx.conn, ctx.user_id, dish_name, ingredients,
                                                None, 1, None, [], None)
        dish_food = ctx.conn.execute('SELECT food_id FROM recipes WHERE id = ?', (recipe_id,)).fetchone()['food_id']
        entries = [{'food_id': dish_food, 'name': dish_name,
                    'grams': round(sum(item['grams'] for item in resolved), 1)}]
    else:
        entries = resolved

    tools._apply_meal(ctx, {'type': 'meal', 'date': action['date'], 'meal': meal, 'items': entries}, recompute)
    effect = ctx.effect or {'created': {}}
    created = effect.setdefault('created', {})
    if created_foods:
        created['foods'] = created_foods
    if created_pantry:
        created['pantry_items'] = created_pantry
    if recipe_id:
        created['recipes'] = [recipe_id]
        # Out of the recipe book and the food list until they say keep it - a
        # one-off lunch is not a recipe. The logged meal still points at it.
        ctx.conn.execute('UPDATE recipes SET archived = 1 WHERE id = ?', (recipe_id,))
        ctx.conn.execute('UPDATE foods SET archived = 1 WHERE id = ?', (dish_food,))
        ctx.conn.commit()
        effect['offer'] = {'kind': 'recipe_book', 'recipe_id': recipe_id, 'name': dish_name}
    ctx.effect = effect

    added = f' {len(created_foods)} new item(s) added to your inventory.' if created_foods else ''
    if recipe_id:
        return f'Logged {dish_name} to {meal} on {action["date"]}.{added}'
    return f'Logged {len(entries)} item(s) to {meal} on {action["date"]}.{added}'


tools._APPLIERS['photo_meal'] = _apply_photo_meal
