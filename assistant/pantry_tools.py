"""Pulse and the kitchen: reading the inventory, adding to it, saving a dish.

Registered on the same `@tool` registry as everything else, and imported by one
line at the bottom of tools.py, so this module can change without touching that
file's 2,400 lines.

The same split as every other tool. `get_inventory` reads and runs.
`propose_inventory_item` and `propose_dish` validate, describe and queue; the
change applies when the turn ends, through an applier registered here, and it
comes with Undo like any other.

## Why a food Pulse creates needs the person's numbers

`propose_inventory_item` can add a library food by id, or create a food of the
person's own. The second needs calories per 100 g, and the tool description
says where they come from: what the person said or a label they read out. A
model's guess at the macros of "my usual protein bar" would become part of
every meal it is logged in, with nothing on screen to show it was a guess. If
the numbers are not known, the answer is the label scanner.
"""
import nutrition_api
import pantry

from .tools import ToolError, _APPLIERS, _obj, _queue, tool

CATEGORIES = sorted(pantry.FOOD_CATEGORIES)


@tool(
    name='get_inventory',
    description=(
        'What this person keeps at home - their inventory of foods, staples and '
        'their own items, grouped by category - plus the dishes they have saved. '
        'Use it for "what can I cook", for building a dish, and before suggesting '
        'what to eat. Ids here work with propose_meal and propose_dish.'
    ),
    parameters=_obj(
        {
            'category': {'type': ['string', 'null'], 'enum': [*CATEGORIES, None]},
            'query': {'type': ['string', 'null'], 'description': 'Part of a name or a cuisine, e.g. "dal" or "indian".'},
        },
        ['category', 'query'],
    ),
)
def get_inventory(ctx, category=None, query=None):
    items = pantry.list_items(ctx.conn, ctx.user_id, query=(query or '').strip() or None,
                              category=category or None, limit=200)
    grouped = {}
    for item in items:
        food = item['food']
        if food['origin'] == 'dish':
            continue
        grouped.setdefault(food['category'], []).append({
            'food_id': food['id'], 'name': food['name'], 'unit': food['unit'],
            'kcal_per_100': food['kcal_per_100g'],
            'serving': food['serving_name'], 'serving_grams': food['serving_grams'],
            'countable': food['is_countable'],
            **({'cuisine': item['cuisine']} if item['cuisine'] else {}),
            **({'own': True} if food['is_custom'] else {}),
        })

    dishes = ctx.conn.execute(
        'SELECT r.id, r.name, r.servings, r.cuisine, f.id AS food_id, f.kcal_per_100g, f.serving_grams '
        'FROM recipes r JOIN foods f ON f.id = r.food_id '
        'WHERE r.user_id = ? AND r.archived = 0 ORDER BY r.name LIMIT 60',
        (ctx.user_id,),
    ).fetchall()
    return {
        'inventory': grouped,
        'dishes': [
            {'dish_id': row['id'], 'food_id': row['food_id'], 'name': row['name'],
             'servings': row['servings'], 'cuisine': row['cuisine'],
             'serving_grams': row['serving_grams'],
             'kcal_per_serving': round((row['kcal_per_100g'] or 0) * (row['serving_grams'] or 0) / 100)}
            for row in dishes
        ],
    }


@tool(
    name='propose_inventory_item',
    description=(
        'Add something to their inventory. For a food in the catalogue, give its '
        'food_id from search_foods and null for the numbers. For their own product '
        'that the catalogue lacks, give food_id null, a name, a category and the '
        'numbers per 100 g that they told you or read off the label - never '
        'estimate them; if they do not know, suggest scanning the label in '
        'Nutrition instead.'
    ),
    parameters=_obj(
        {
            'food_id': {'type': ['integer', 'null']},
            'name': {'type': ['string', 'null']},
            'category': {'type': ['string', 'null'], 'enum': [*CATEGORIES, None]},
            'kcal_per_100g': {'type': ['number', 'null']},
            'protein_per_100g': {'type': ['number', 'null']},
            'carbs_per_100g': {'type': ['number', 'null']},
            'fat_per_100g': {'type': ['number', 'null']},
            'serving_name': {'type': ['string', 'null'], 'description': 'e.g. "1 pack", "1 bar".'},
            'serving_grams': {'type': ['number', 'null']},
            'cuisine': {'type': ['string', 'null'], 'description': 'For cooking items, e.g. "indian".'},
        },
        ['food_id', 'name', 'category', 'kcal_per_100g', 'protein_per_100g', 'carbs_per_100g',
         'fat_per_100g', 'serving_name', 'serving_grams', 'cuisine'],
    ),
    writes=True,
)
def propose_inventory_item(ctx, food_id=None, name=None, category=None, kcal_per_100g=None,
                           protein_per_100g=None, carbs_per_100g=None, fat_per_100g=None,
                           serving_name=None, serving_grams=None, cuisine=None):
    cuisine = (cuisine or '').strip()[:pantry.MAX_CUISINE] or None
    if food_id:
        row = ctx.conn.execute(
            'SELECT * FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?) AND archived = 0',
            (food_id, ctx.user_id),
        ).fetchone()
        if row is None:
            raise ToolError(f'No food with id {food_id}. Use search_foods and take the id from it.')
        return _queue(ctx, {'type': 'inventory_item', 'food_id': row['id'], 'name': row['name'],
                            'cuisine': cuisine, 'food': None},
                      f'Add {row["name"]} to your inventory')

    name = (name or '').strip()
    if not name:
        raise ToolError('Give a food_id from search_foods, or a name for their own food.')
    if kcal_per_100g is None:
        raise ToolError('Calories per 100 g are needed for their own food. Ask, or suggest scanning the label.')
    food = {
        'name': name[:120], 'category': category or 'prepared',
        'kcal_per_100g': kcal_per_100g, 'protein_per_100g': protein_per_100g,
        'carbs_per_100g': carbs_per_100g, 'fat_per_100g': fat_per_100g,
        'serving_name': serving_name, 'serving_grams': serving_grams,
        'is_countable': bool(serving_name and serving_grams),
    }
    # Validated now, so a bad number is the model's to fix this turn rather
    # than a failure when the change applies.
    try:
        pantry.clean_food(food)
    except pantry.PantryError as error:
        raise ToolError(str(error)) from error
    return _queue(ctx, {'type': 'inventory_item', 'food_id': None, 'name': food['name'],
                        'cuisine': cuisine, 'food': food},
                  f'Add {food["name"]} ({kcal_per_100g:g} kcal/100 g) to your inventory')


def _apply_inventory_item(ctx, action, recompute):
    created = {}
    try:
        if action.get('food_id'):
            food_id = action['food_id']
        else:
            food = dict(action.get('food') or {})
            # The card may have corrected the name.
            food['name'] = action.get('name') or food.get('name')
            food_id = pantry.create_custom_food(ctx.conn, ctx.user_id, food)
            created['foods'] = [food_id]
        pantry_id, was_new, before = pantry.add_item(ctx.conn, ctx.user_id, food_id, action.get('cuisine'))
    except pantry.PantryError as error:
        ctx.conn.rollback()
        raise ToolError(str(error)) from error
    ctx.conn.commit()
    if was_new:
        created['pantry_items'] = [pantry_id]
    effect = {'created': created} if created else {}
    if before:
        effect['before'] = {'pantry_items': [before]}
    ctx.effect = effect
    return f'Added {action.get("name") or "that"} to the inventory.'


@tool(
    name='propose_dish',
    description=(
        'Save a dish they make, built from foods - their inventory first (see '
        'get_inventory), then search_foods. Give each ingredient its food_id and '
        'grams for the whole pot, how many servings it makes, and the cooked '
        'weight if they know it. The app works out the nutrition per serving. A '
        'dish is saved for logging later; this does not log a meal.'
    ),
    parameters=_obj(
        {
            'name': {'type': 'string'},
            'servings': {'type': 'number'},
            'total_grams': {'type': ['number', 'null'], 'description': 'Cooked weight, if weighed.'},
            'cuisine': {'type': ['string', 'null']},
            'items': {
                'type': 'array',
                'items': _obj(
                    {'food_id': {'type': 'integer'}, 'name': {'type': 'string'}, 'grams': {'type': 'number'}},
                    ['food_id', 'name', 'grams'],
                ),
            },
            'steps': {'type': 'array', 'items': {'type': 'string'}},
        },
        ['name', 'servings', 'total_grams', 'cuisine', 'items', 'steps'],
    ),
    writes=True,
)
def propose_dish(ctx, name='', servings=1, total_grams=None, cuisine=None, items=None, steps=None):
    name = (name or '').strip()[:80]
    if not name:
        raise ToolError('A dish needs a name.')
    if not 0 < float(servings or 0) <= 100:
        raise ToolError('Servings is between 1 and 100.')
    if total_grams is not None and not 0 < float(total_grams) <= 20000:
        raise ToolError(f'{total_grams} g is not a plausible cooked weight.')
    clean = []
    for item in (items or [])[:30]:
        grams = float(item.get('grams') or 0)
        if not 0 < grams <= 5000:
            raise ToolError(f'{item.get("name")}: {grams:g} g is not a plausible amount.')
        row = ctx.conn.execute(
            'SELECT id, name FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?) AND archived = 0',
            (item.get('food_id'), ctx.user_id),
        ).fetchone()
        if row is None:
            raise ToolError(f'No food with id {item.get("food_id")}. Use get_inventory or search_foods.')
        clean.append({'food_id': row['id'], 'name': row['name'], 'grams': round(grams, 1)})
    if not clean:
        raise ToolError('A dish needs at least one ingredient.')
    steps = [step.strip()[:500] for step in (steps or []) if isinstance(step, str) and step.strip()][:40]

    ingredients = nutrition_api._load_ingredients(ctx.conn, clean, ctx.user_id)
    from scoring import nutrition as nut
    per_100g = nut.recipe_per_100g(ingredients, total_grams)
    portion = (per_100g['total_grams'] / float(servings)) if per_100g else 0
    kcal = round(per_100g['kcal_per_100g'] * portion / 100) if per_100g else 0
    return _queue(
        ctx,
        {'type': 'dish', 'name': name, 'servings': float(servings), 'total_grams': total_grams,
         'cuisine': (cuisine or '').strip()[:pantry.MAX_CUISINE] or None, 'items': clean, 'steps': steps},
        f'Save the dish {name}: {len(clean)} ingredient(s), {servings:g} serving(s), about {kcal} kcal each',
    )


def _apply_dish(ctx, action, recompute):
    ingredients = nutrition_api._load_ingredients(
        ctx.conn, [{'food_id': item.get('food_id'), 'grams': item.get('grams')}
                   for item in action.get('items') or []], ctx.user_id)
    if not ingredients:
        raise ToolError('None of those ingredients are foods you can use.')
    try:
        servings = nutrition_api._servings(action.get('servings'))
        cuisine = nutrition_api._cuisine(action.get('cuisine'))
        steps = nutrition_api._recipe_instructions(action.get('steps') or [])
    except ValueError as error:
        raise ToolError(str(error)) from error
    name = (action.get('name') or '').strip()[:80] or 'Dish'
    recipe_id = nutrition_api.create_recipe(ctx.conn, ctx.user_id, name, ingredients,
                                            action.get('total_grams'), servings, None, steps, cuisine)
    ctx.conn.commit()
    ctx.effect = {'created': {'recipes': [recipe_id]}}
    return f'Saved the dish {name}.'


_APPLIERS['inventory_item'] = _apply_inventory_item
_APPLIERS['dish'] = _apply_dish

