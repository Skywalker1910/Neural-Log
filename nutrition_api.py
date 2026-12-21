"""Nutrition and Lifestyle workspace endpoints.

Its own blueprint for the same reasons training_api.py is one: app.py is already
~1,960 lines, and the auth decorator and database helper are injected at
registration rather than imported, so this module never imports app. The test
suite swaps modules per test, and importing app here would bind to whichever copy
happened to load first.
"""
import json
from datetime import date as _date

from flask import Blueprint, jsonify, request, session

import locks
import pantry
from assistant import actions as action_log
import scoring
from scoring import nutrition as nut
from scoring.units import normalise_unit
from api_support import deferred

nutrition_bp = Blueprint('nutrition', __name__)

_get_db = None
_login_required = None
_recompute = None


def init_nutrition(app, get_db_connection, login_required, recompute):
    global _get_db, _login_required, _recompute
    _get_db = get_db_connection
    _login_required = login_required
    _recompute = recompute
    app.register_blueprint(nutrition_bp)


_auth = deferred(lambda: _login_required)


def _slugify(name, prefix=''):
    cleaned = ''.join(c.lower() if c.isalnum() else '-' for c in (name or '').strip())
    while '--' in cleaned:
        cleaned = cleaned.replace('--', '-')
    return f'{prefix}{cleaned.strip("-") or "item"}'


def _food_row(row):
    return {
        'id': row['id'],
        'slug': row['slug'],
        'name': row['name'],
        'category': row['category'],
        'source': row['source'],
        'kcal_per_100g': row['kcal_per_100g'],
        'protein_per_100g': row['protein_per_100g'],
        'carbs_per_100g': row['carbs_per_100g'],
        'fat_per_100g': row['fat_per_100g'],
        'fibre_per_100g': row['fibre_per_100g'],
        'serving_name': row['serving_name'],
        'serving_grams': row['serving_grams'],
        # Display unit only - storage and all the macro maths stay in grams.
        'unit': row['unit'] if 'unit' in row.keys() else 'g',
        # Set only where a standard cup measure genuinely exists - a cup is a
        # volume and grams a mass, so the factor depends on what is in the cup.
        # None means the UI must not offer cups for this food.
        'grams_per_cup': row['grams_per_cup'] if 'grams_per_cup' in row.keys() else None,
        # Things you count rather than weigh. serving_grams says what one weighs.
        'is_countable': bool(row['is_countable']) if 'is_countable' in row.keys() else False,
        'is_custom': row['user_id'] is not None,
    }


def _profile_and_targets(conn, user_id, on_date):
    """The profile plus the targets that apply on a date.

    Body weight comes from `body_measurements`, which R3 already fills - a second
    copy on the profile would drift from the first.
    """
    row = conn.execute('SELECT * FROM user_profile WHERE user_id = ?',
                       (user_id,)).fetchone()
    profile = dict(row) if row else {}
    # Not every account has a profile row yet, but every account has a unit:
    # the column is NOT NULL and has always defaulted to kilograms. Reporting
    # nothing would make the client invent the same default.
    profile.setdefault('weight_unit', 'kg')

    weight_row = conn.execute(
        "SELECT value FROM body_measurements WHERE user_id = ? AND metric = 'weight' "
        'AND date <= ? ORDER BY date DESC LIMIT 1',
        (user_id, on_date),
    ).fetchone()
    if weight_row is None:
        weight_row = conn.execute(
            "SELECT value FROM body_measurements WHERE user_id = ? AND metric = 'weight' "
            'ORDER BY date LIMIT 1', (user_id,),
        ).fetchone()

    weight = weight_row['value'] if weight_row else None
    targets = nut.resolve_targets(profile, weight, _date.fromisoformat(on_date))
    return profile, targets, weight


# --- foods ------------------------------------------------------------------

def _origin(row, in_inventory):
    """Where a food sits for this person: their inventory, a dish, or the catalogue.

    The picker labels and orders results by this, inventory first. A food that is
    in the inventory but hidden reads as the library again, which is what hiding
    it was for.
    """
    if row['source'] == 'recipe':
        return 'dish'
    if row['id'] in in_inventory:
        return 'inventory'
    return 'library' if row['user_id'] is None else 'custom'


_ORIGIN_RANK = {'inventory': 0, 'dish': 1, 'custom': 2, 'library': 3}


@nutrition_bp.route('/api/foods')
@_auth
def list_foods():
    """The library plus this user's own foods and recipes.

    Filtering happens here rather than in the client so a search is one indexed
    query instead of shipping 250 rows and refiltering them on every keystroke.
    Results come back inventory first, then dishes, then everything else, each
    marked with its `origin`, so the picker can say where a result came from.
    """
    user_id = session.get('user_id')
    conn = _get_db()

    clauses = ['(user_id IS NULL OR user_id = ?)', 'archived = 0']
    params = [user_id]

    category = request.args.get('category')
    if category:
        clauses.append('category = ?')
        params.append(category)

    source = request.args.get('source')
    if source:
        clauses.append('source = ?')
        params.append(source)

    search = (request.args.get('q') or '').strip()
    if search:
        clauses.append('name LIKE ?')
        params.append(f'%{search}%')

    limit = min(int(request.args.get('limit', 300)), 500)
    rows = conn.execute(
        f"SELECT * FROM foods WHERE {' AND '.join(clauses)} ORDER BY (user_id IS NULL), name",
        params,
    ).fetchall()
    in_inventory = pantry.inventory_food_ids(conn, user_id)
    conn.close()

    foods = []
    for row in rows:
        food = _food_row(row)
        food['origin'] = _origin(row, in_inventory)
        foods.append(food)
    # Stable, so each group keeps the alphabetical order the query gave it.
    foods.sort(key=lambda food: _ORIGIN_RANK[food['origin']])
    return jsonify({'foods': foods[:limit]})


@nutrition_bp.route('/api/foods', methods=['POST'])
@_auth
def create_food():
    """A custom food - something the shipped library does not carry.

    It joins the person's inventory as it is created: typing in or scanning a
    pack of noodles is how somebody says they have it.
    """
    user_id = session.get('user_id')
    data = request.json or {}
    conn = _get_db()
    try:
        food_id = pantry.create_custom_food(conn, user_id, data)
        pantry_id, _, _ = pantry.add_item(conn, user_id, food_id, data.get('cuisine'), data.get('note'))
    except pantry.PantryError as error:
        conn.rollback()
        conn.close()
        return jsonify({'error': str(error)}), 400
    conn.commit()
    row = conn.execute('SELECT * FROM foods WHERE id = ?', (food_id,)).fetchone()
    payload = _food_row(row)
    payload['origin'] = 'inventory'
    payload['inventory_id'] = pantry_id
    conn.close()
    return jsonify(payload), 201


# --- recipes ----------------------------------------------------------------

def _recipe_payload(conn, row):
    ingredients = conn.execute(
        '''
        SELECT ri.id, ri.food_id, ri.grams, ri.position, f.name, f.category,
               f.kcal_per_100g, f.protein_per_100g, f.carbs_per_100g,
               f.fat_per_100g, f.fibre_per_100g
        FROM recipe_ingredients ri
        JOIN foods f ON f.id = ri.food_id
        WHERE ri.recipe_id = ? ORDER BY ri.position
        ''',
        (row['id'],),
    ).fetchall()
    food = conn.execute('SELECT * FROM foods WHERE id = ?', (row['food_id'],)).fetchone()
    in_inventory = pantry.inventory_food_ids(conn, row['user_id'])

    return {
        'id': row['id'],
        'food_id': row['food_id'],
        'name': row['name'],
        'servings': row['servings'],
        'total_grams': row['total_grams'],
        'notes': row['notes'],
        'cuisine': row['cuisine'] if 'cuisine' in row.keys() else None,
        'instructions': json.loads(row['instructions'] or '[]'),
        'ingredients': [{**dict(i), 'in_inventory': i['food_id'] in in_inventory} for i in ingredients],
        'food': _food_row(food) if food else None,
        **dish_nutrition(food),
    }


def dish_nutrition(food):
    """Per 100 g and per serving, from the food row the dish produces.

    Read off the stored row rather than re-summed from the ingredients, so the
    numbers shown are exactly the ones a logged portion will be charged.
    """
    if food is None:
        return {'per_100g': None, 'per_serving': None}
    per_100g = {
        'kcal': round(food['kcal_per_100g'] or 0, 1),
        'protein_g': round(food['protein_per_100g'] or 0, 1),
        'carbs_g': round(food['carbs_per_100g'] or 0, 1),
        'fat_g': round(food['fat_per_100g'] or 0, 1),
        'fibre_g': round(food['fibre_per_100g'] or 0, 1),
    }
    grams = food['serving_grams']
    per_serving = None
    if grams:
        per_serving = {key: round(value * grams / 100, 1) for key, value in per_100g.items()}
        per_serving['grams'] = grams
    return {'per_100g': per_100g, 'per_serving': per_serving}


def _write_recipe_food(conn, food_id, name, ingredients, total_grams, servings=1):
    """Recompute the `foods` row a recipe produces.

    The recipe's macros are always derived, never typed - so correcting an
    ingredient corrects every dish that uses it.

    `servings` is what makes the dish loggable. It used to write the WHOLE dish's
    weight as serving_grams while labelling it "1 serving", so picking a curry
    you had cooked for four defaulted to eating all four portions. One serving is
    the total divided by how many the recipe makes.
    """
    per_100g = nut.recipe_per_100g(ingredients, total_grams)
    if per_100g is None:
        return None

    portions = max(1.0, float(servings or 1))
    serving_grams = round(per_100g['total_grams'] / portions, 1)

    conn.execute(
        'UPDATE foods SET name = ?, kcal_per_100g = ?, protein_per_100g = ?, '
        'carbs_per_100g = ?, fat_per_100g = ?, fibre_per_100g = ?, '
        'serving_name = ?, serving_grams = ? WHERE id = ?',
        (name, per_100g['kcal_per_100g'], per_100g['protein_per_100g'],
         per_100g['carbs_per_100g'], per_100g['fat_per_100g'],
         per_100g['fibre_per_100g'], '1 serving', serving_grams, food_id),
    )
    return per_100g


def _load_ingredients(conn, entries, user_id):
    """Attach per-100g values to the {food_id, grams} pairs a client sends.

    Only the library and `user_id`'s own foods resolve. Looking ids up across
    every account let a recipe borrow somebody else's custom food, and the
    recipe then echoed that food's name and macros back to the borrower - so
    walking the ids listed everyone's private foods and dishes.
    """
    resolved = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        food_id = entry.get('food_id')
        grams = entry.get('grams')
        if not food_id or not grams:
            continue
        food = conn.execute(
            'SELECT * FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
            (food_id, user_id),
        ).fetchone()
        if food is None:
            continue
        resolved.append({
            'food_id': food_id,
            'grams': float(grams),
            'kcal_per_100g': food['kcal_per_100g'],
            'protein_per_100g': food['protein_per_100g'],
            'carbs_per_100g': food['carbs_per_100g'],
            'fat_per_100g': food['fat_per_100g'],
            'fibre_per_100g': food['fibre_per_100g'],
        })
    return resolved


def _recipe_instructions(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 40:
        raise ValueError('instructions must be a list of up to 40 steps')
    if any(not isinstance(step, str) for step in value):
        raise ValueError('each instruction must be text')
    steps = [step.strip() for step in value if step.strip()]
    if any(len(step) > 500 for step in steps):
        raise ValueError('each instruction must be 500 characters or fewer')
    return steps


def create_recipe(conn, user_id, name, ingredients, total_grams, servings, notes, instructions,
                  cuisine=None):
    """Write a recipe and the food it produces. Returns the recipe id; no commit.

    Shared by the recipe page and the assistant, so a recipe added from chat is
    the same two rows - the recipe, and the food it is logged as - as one
    typed in by hand. `ingredients` come from _load_ingredients.
    """
    slug = _slugify(name, 'recipe-')
    existing = {r['slug'] for r in conn.execute(
        'SELECT slug FROM foods WHERE user_id = ?', (user_id,))}
    candidate, suffix = slug, 2
    while candidate in existing:
        candidate, suffix = f'{slug}-{suffix}', suffix + 1

    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO foods (user_id, slug, source, name, category, kcal_per_100g) "
        "VALUES (?, ?, 'recipe', ?, 'prepared', 0)",
        (user_id, candidate, name),
    )
    food_id = cursor.lastrowid
    _write_recipe_food(conn, food_id, name, ingredients, total_grams, servings)

    cursor.execute(
        'INSERT INTO recipes (user_id, food_id, name, servings, total_grams, notes, instructions, cuisine) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (user_id, food_id, name, servings, total_grams, notes, json.dumps(instructions), cuisine),
    )
    recipe_id = cursor.lastrowid
    for position, ingredient in enumerate(ingredients):
        conn.execute(
            'INSERT INTO recipe_ingredients (recipe_id, food_id, grams, position) '
            'VALUES (?, ?, ?, ?)',
            (recipe_id, ingredient['food_id'], ingredient['grams'], position),
        )
    return recipe_id


def _cuisine(value):
    """A dish's cuisine tag: short free text, or None."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > pantry.MAX_CUISINE:
        raise ValueError(f'cuisine must be text of {pantry.MAX_CUISINE} characters or fewer')
    return value.strip() or None


def _list_key():
    # /api/dishes and /api/recipes are one store: a dish is a recipe. The newer
    # name gets the newer key; the old one keeps answering the way it always did.
    return 'dishes' if request.path.startswith('/api/dishes') else 'recipes'


@nutrition_bp.route('/api/recipes', methods=['GET', 'POST'])
@nutrition_bp.route('/api/dishes', methods=['GET', 'POST'])
@_auth
def recipes():
    """Dishes: something made from inventory items, logged like any food.

    Stored as they always were - a recipe row plus the food row it produces - so
    logging a dish is the same food_entries insert as logging an apple.
    """
    user_id = session.get('user_id')
    conn = _get_db()

    if request.method == 'POST':
        data = request.json or {}
        name = (data.get('name') or '').strip()
        if not name:
            conn.close()
            return jsonify({'error': 'name is required'}), 400

        try:
            instructions = _recipe_instructions(data.get('instructions'))
            cuisine = _cuisine(data.get('cuisine'))
            servings = _servings(data.get('servings'))
        except ValueError as error:
            conn.close()
            return jsonify({'error': str(error)}), 400

        ingredients = _load_ingredients(conn, data.get('ingredients'), user_id)
        if not ingredients:
            conn.close()
            return jsonify({'error': 'a recipe needs at least one ingredient'}), 400

        recipe_id = create_recipe(conn, user_id, name, ingredients, data.get('total_grams'),
                                  servings, data.get('notes'), instructions, cuisine)
        conn.commit()

        row = conn.execute('SELECT * FROM recipes WHERE id = ?', (recipe_id,)).fetchone()
        payload = _recipe_payload(conn, row)
        conn.close()
        return jsonify(payload), 201

    rows = conn.execute(
        'SELECT * FROM recipes WHERE user_id = ? AND archived = 0 ORDER BY name',
        (user_id,),
    ).fetchall()
    payload = [_recipe_payload(conn, row) for row in rows]
    conn.close()
    return jsonify({_list_key(): payload})


def _servings(value):
    try:
        servings = float(value or 1)
    except (TypeError, ValueError) as error:
        raise ValueError('servings must be a number') from error
    if not 0 < servings <= 100:
        raise ValueError('servings must be between 1 and 100')
    return servings


@nutrition_bp.route('/api/dishes/<int:recipe_id>/keep', methods=['POST'])
@_auth
def keep_dish(recipe_id):
    """Put a dish logged from a photo into the recipe book and the food list.

    A dish logged from a photo is saved out of sight (archived) so a one-off
    lunch does not become a recipe nobody asked for; this is the "yes, keep it"
    that Pulse offers after saving. Only the owner's own recipe is touched.
    """
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        row = conn.execute('SELECT id, name, food_id FROM recipes WHERE id = ? AND user_id = ?',
                           (recipe_id, user_id)).fetchone()
        if row is None:
            return jsonify({'success': False, 'message': 'Dish not found.'}), 404
        conn.execute('UPDATE recipes SET archived = 0 WHERE id = ?', (recipe_id,))
        conn.execute('UPDATE foods SET archived = 0 WHERE id = ? AND user_id = ?', (row['food_id'], user_id))
        conn.commit()
    finally:
        conn.close()
    return jsonify({'success': True, 'recipe': {'id': row['id'], 'name': row['name']}})


@nutrition_bp.route('/api/recipes/<int:recipe_id>', methods=['GET', 'PUT', 'DELETE'])
@nutrition_bp.route('/api/dishes/<int:recipe_id>', methods=['GET', 'PUT', 'DELETE'])
@_auth
def recipe_detail(recipe_id):
    user_id = session.get('user_id')
    conn = _get_db()

    row = conn.execute('SELECT * FROM recipes WHERE id = ? AND user_id = ?',
                       (recipe_id, user_id)).fetchone()
    if row is None:
        conn.close()
        return jsonify({'error': 'not found'}), 404

    if request.method == 'DELETE':
        # Archived, not deleted: food_entries point at the food this recipe
        # produced, and removing it would rewrite past calorie totals.
        conn.execute('UPDATE recipes SET archived = 1 WHERE id = ?', (recipe_id,))
        conn.execute('UPDATE foods SET archived = 1 WHERE id = ?', (row['food_id'],))
        action_log.note_change(conn, user_id, 'recipes', recipe_id)
        conn.commit()
        conn.close()
        return jsonify({'success': True})

    if request.method == 'PUT':
        action_log.note_change(conn, user_id, 'recipes', recipe_id)
        data = request.json or {}
        name = (data.get('name') or row['name']).strip()
        total_grams = data.get('total_grams', row['total_grams'])
        try:
            instructions = _recipe_instructions(
                data['instructions'] if 'instructions' in data else json.loads(row['instructions'] or '[]')
            )
            cuisine = _cuisine(data['cuisine']) if 'cuisine' in data else row['cuisine']
            servings = _servings(data.get('servings') or row['servings'])
        except ValueError as error:
            conn.close()
            return jsonify({'error': str(error)}), 400

        if 'ingredients' in data:
            ingredients = _load_ingredients(conn, data['ingredients'], user_id)
            if not ingredients:
                conn.close()
                return jsonify({'error': 'a recipe needs at least one ingredient'}), 400
            conn.execute('DELETE FROM recipe_ingredients WHERE recipe_id = ?', (recipe_id,))
            for position, ingredient in enumerate(ingredients):
                conn.execute(
                    'INSERT INTO recipe_ingredients (recipe_id, food_id, grams, position) '
                    'VALUES (?, ?, ?, ?)',
                    (recipe_id, ingredient['food_id'], ingredient['grams'], position),
                )
        else:
            ingredients = _load_ingredients(conn, [
                {'food_id': r['food_id'], 'grams': r['grams']}
                for r in conn.execute(
                    'SELECT food_id, grams FROM recipe_ingredients WHERE recipe_id = ? '
                    'ORDER BY position', (recipe_id,))
            ], user_id)

        _write_recipe_food(conn, row['food_id'], name, ingredients, total_grams, servings)
        conn.execute(
            'UPDATE recipes SET name = ?, servings = ?, total_grams = ?, notes = ?, instructions = ?, '
            'cuisine = ? WHERE id = ?',
            (name, servings, total_grams, data.get('notes', row['notes']),
             json.dumps(instructions), cuisine, recipe_id),
        )
        conn.commit()

        # Editing a recipe changes the macros of every meal already logged with
        # it, so the scores derived from those meals have to move too.
        # No date: editing a recipe changes the macros of every meal ever
        # logged with it, so every day has to be rebuilt.
        _recompute(conn, user_id)
        conn.commit()

        row = conn.execute('SELECT * FROM recipes WHERE id = ?', (recipe_id,)).fetchone()

    payload = _recipe_payload(conn, row)
    conn.close()
    return jsonify(payload)


# --- the inventory ---------------------------------------------------------
#
# What a person keeps at home. See pantry.py for the rules (staples are hidden,
# never removed) and migrations/034_pantry.sql for why it is its own table.

MEALS = ('breakfast', 'lunch', 'dinner', 'snack')


@nutrition_bp.route('/api/inventory', methods=['GET', 'POST'])
@_auth
def inventory():
    """GET: the inventory, by category, searchable. POST: add a food to it.

    POST takes `food_id` (a library food or your own) or `food` (a new food of
    your own, typed in or read off a label), plus an optional cuisine and note.
    Adding something already there un-hides it rather than duplicating it.
    """
    user_id = session.get('user_id')
    conn = _get_db()

    if request.method in ('GET', 'HEAD'):
        query = (request.args.get('q') or '').strip() or None
        category = request.args.get('category') or None
        include_hidden = request.args.get('include_hidden') in ('1', 'true')
        items = pantry.list_items(conn, user_id, query=query, category=category,
                                  include_hidden=include_hidden)
        counts = {}
        for item in items:
            if not item['hidden']:
                counts[item['food']['category']] = counts.get(item['food']['category'], 0) + 1
        hidden = conn.execute('SELECT COUNT(*) AS n FROM pantry_items WHERE user_id = ? AND hidden = 1',
                              (user_id,)).fetchone()['n']
        conn.close()
        return jsonify({
            'items': items,
            'categories': [{'category': name, 'count': counts[name]}
                           for name in pantry.CATEGORY_ORDER if counts.get(name)],
            'hidden_count': hidden,
        })

    data = request.json or {}
    try:
        if isinstance(data.get('food'), dict):
            food_id = pantry.create_custom_food(conn, user_id, data['food'])
        else:
            food_id = data.get('food_id')
            if not isinstance(food_id, int):
                raise pantry.PantryError('food_id or food is required')
        pantry_id, created, _ = pantry.add_item(conn, user_id, food_id, data.get('cuisine'), data.get('note'))
    except pantry.PantryError as error:
        conn.rollback()
        conn.close()
        return jsonify({'error': str(error)}), 404 if str(error) == 'No such food.' else 400
    conn.commit()
    item = pantry.get_item(conn, user_id, pantry_id)
    conn.close()
    return jsonify(item), 201 if created else 200


@nutrition_bp.route('/api/inventory/<int:pantry_id>', methods=['GET', 'PUT', 'PATCH', 'DELETE'])
@_auth
def inventory_item(pantry_id):
    """Hide or restore, retag, or remove one item.

    A starter item cannot be removed, only hidden (and restored with
    `hidden: false`), so DELETE on one is refused with a 400 that says so.
    """
    user_id = session.get('user_id')
    conn = _get_db()
    try:
        if request.method in ('PUT', 'PATCH'):
            data = request.json or {}
            before = pantry.update_item(conn, user_id, pantry_id,
                                        {key: data[key] for key in ('hidden', 'cuisine', 'note') if key in data})
            if before is None:
                return jsonify({'error': 'not found'}), 404
            action_log.note_change(conn, user_id, 'pantry_items', pantry_id)
            conn.commit()
        elif request.method == 'DELETE':
            removed = pantry.remove_item(conn, user_id, pantry_id)
            if removed is None:
                return jsonify({'error': 'not found'}), 404
            action_log.note_change(conn, user_id, 'pantry_items', pantry_id)
            conn.commit()
            return jsonify({'success': True})

        item = pantry.get_item(conn, user_id, pantry_id)
        if item is None:
            return jsonify({'error': 'not found'}), 404
        return jsonify(item)
    except pantry.PantryError as error:
        conn.rollback()
        return jsonify({'error': str(error)}), 400
    finally:
        conn.close()


# --- the daily food log -----------------------------------------------------

def _entries_for(conn, user_id, day):
    rows = conn.execute(
        '''
        SELECT e.id, e.meal, e.grams, e.position, e.food_id,
               f.name, f.category, f.source, f.serving_name, f.serving_grams, f.unit,
               f.kcal_per_100g, f.protein_per_100g, f.carbs_per_100g,
               f.fat_per_100g, f.fibre_per_100g
        FROM food_entries e
        JOIN foods f ON f.id = e.food_id
        WHERE e.user_id = ? AND e.date = ?
        ORDER BY e.position, e.id
        ''',
        (user_id, day),
    ).fetchall()

    entries = []
    for row in rows:
        entry = dict(row)
        entry['macros'] = {
            key: round(value, 1)
            for key, value in nut.entry_macros(entry, entry['grams']).items()
        }
        entries.append(entry)
    return entries


@nutrition_bp.route('/api/nutrition/<date>')
@_auth
def nutrition_day(date):
    """One day's meals, totals and targets - everything the page needs at once."""
    user_id = session.get('user_id')
    conn = _get_db()

    entries = _entries_for(conn, user_id, date)
    # Marks rows entered through the assistant, so a page can say so.
    via = action_log.assistant_ids(conn, user_id, 'food_entries', [entry['id'] for entry in entries])
    for entry in entries:
        entry['via_assistant'] = entry['id'] in via
    totals = nut.total_macros([
        {**entry, 'grams': entry['grams']} for entry in entries
    ])
    _, targets, weight = _profile_and_targets(conn, user_id, date)

    by_meal = {}
    for entry in entries:
        by_meal.setdefault(entry['meal'], []).append(entry)

    conn.close()
    return jsonify({
        'date': date,
        'entries': entries,
        'by_meal': by_meal,
        'totals': {key: round(value, 1) for key, value in totals.items()},
        'targets': targets,
        'body_weight_kg': weight,
    })


@nutrition_bp.route('/api/nutrition/<date>/entries', methods=['POST'])
@_auth
def add_entry(date):
    """Log a food, an inventory item or a dish to one meal.

    The amount is `grams`, or `servings` of the food's own serving: "1 apple",
    "1 pack", "2 servings" of a dish cooked for four. Either way grams are what
    is stored, so totals never depend on how the portion was described.
    """
    user_id = session.get('user_id')
    data = request.json or {}
    food_id = data.get('food_id')
    grams = data.get('grams')
    servings = data.get('servings')
    if not food_id or not (grams or servings):
        return jsonify({'error': 'food_id and grams (or servings) are required'}), 400
    if data.get('meal', 'snack') not in MEALS:
        return jsonify({'error': f'meal must be one of {", ".join(MEALS)}'}), 400
    locked = locks.locked_response(date)
    if locked:
        return locked

    conn = _get_db()
    food = conn.execute(
        'SELECT id, serving_grams FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?)',
        (food_id, user_id),
    ).fetchone()
    if food is None:
        conn.close()
        return jsonify({'error': 'unknown food'}), 404
    if not grams:
        try:
            count = float(servings)
        except (TypeError, ValueError):
            count = 0
        if not food['serving_grams'] or not 0 < count <= 50:
            conn.close()
            return jsonify({'error': 'that food has no serving size; give grams instead'}), 400
        grams = round(count * food['serving_grams'], 1)

    position = conn.execute(
        'SELECT COALESCE(MAX(position), -1) + 1 AS p FROM food_entries '
        'WHERE user_id = ? AND date = ?', (user_id, date),
    ).fetchone()['p']

    conn.execute(
        'INSERT INTO food_entries (user_id, date, meal, food_id, grams, position) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (user_id, date, data.get('meal', 'snack'), food_id, float(grams), position),
    )
    conn.commit()
    _recompute(conn, user_id, date)
    conn.commit()
    conn.close()
    return jsonify({'success': True}), 201


@nutrition_bp.route('/api/nutrition/entries/<int:entry_id>', methods=['PUT', 'DELETE'])
@_auth
def entry_detail(entry_id):
    user_id = session.get('user_id')
    conn = _get_db()

    row = conn.execute('SELECT * FROM food_entries WHERE id = ? AND user_id = ?',
                       (entry_id, user_id)).fetchone()
    if row is None:
        conn.close()
        return jsonify({'error': 'not found'}), 404
    locked = locks.locked_response(row['date'])
    if locked:
        conn.close()
        return locked

    # A change to a row the assistant wrote counts as a correction of it.
    action_log.note_change(conn, user_id, 'food_entries', entry_id)
    if request.method == 'DELETE':
        conn.execute('DELETE FROM food_entries WHERE id = ?', (entry_id,))
    else:
        data = request.json or {}
        conn.execute(
            'UPDATE food_entries SET grams = ?, meal = ? WHERE id = ?',
            (float(data.get('grams') or row['grams']), data.get('meal', row['meal']),
             entry_id),
        )

    conn.commit()
    _recompute(conn, user_id, row['date'])
    conn.commit()
    conn.close()
    return jsonify({'success': True})


# --- sleep and lifestyle ----------------------------------------------------

def _duration_from_clock(bedtime, wake_time):
    """Minutes between two HH:MM times, assuming the night crosses midnight once.

    Returning None rather than a negative number when the input is unparseable
    keeps a malformed entry out of the score entirely.
    """
    from scoring.producers import _minutes_since_midnight

    start = _minutes_since_midnight(bedtime)
    end = _minutes_since_midnight(wake_time)
    if start is None or end is None:
        return None
    return (end - start) % 1440 or None


@nutrition_bp.route('/api/sleep', methods=['GET', 'POST'])
@_auth
def sleep():
    user_id = session.get('user_id')
    conn = _get_db()

    if request.method == 'POST':
        data = request.json or {}
        day = (data.get('date') or '').strip()
        if not day:
            conn.close()
            return jsonify({'error': 'date is required'}), 400
        locked = locks.locked_response(day)
        if locked:
            conn.close()
            return locked

        duration = data.get('duration_minutes')
        if duration is None:
            duration = _duration_from_clock(data.get('bedtime'), data.get('wake_time'))
        if not duration:
            conn.close()
            return jsonify({
                'error': 'duration_minutes, or a bedtime and wake_time, are required',
            }), 400

        existing = conn.execute('SELECT id FROM sleep_entries WHERE user_id = ? AND date = ?',
                                (user_id, day)).fetchone()
        if existing:
            action_log.note_change(conn, user_id, 'sleep_entries', existing['id'])
        conn.execute(
            'INSERT INTO sleep_entries (user_id, date, bedtime, wake_time, '
            'duration_minutes, quality, notes) VALUES (?, ?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(user_id, date) DO UPDATE SET '
            'bedtime = excluded.bedtime, wake_time = excluded.wake_time, '
            'duration_minutes = excluded.duration_minutes, '
            'quality = excluded.quality, notes = excluded.notes',
            (user_id, day, data.get('bedtime'), data.get('wake_time'),
             int(duration), data.get('quality'), data.get('notes')),
        )
        conn.commit()
        _recompute(conn, user_id, day)
        conn.commit()
        conn.close()
        return jsonify({'success': True}), 201

    limit = min(int(request.args.get('limit', 30)), 180)
    rows = conn.execute(
        'SELECT * FROM sleep_entries WHERE user_id = ? ORDER BY date DESC LIMIT ?',
        (user_id, limit),
    ).fetchall()
    conn.close()
    return jsonify({'sleep': [dict(row) for row in reversed(rows)]})


@nutrition_bp.route('/api/lifestyle/<date>', methods=['GET', 'PUT'])
@_auth
def lifestyle_day(date):
    user_id = session.get('user_id')
    conn = _get_db()

    if request.method == 'PUT':
        locked = locks.locked_response(date)
        if locked:
            conn.close()
            return locked
        data = request.json or {}
        fields = ('water_ml', 'steps', 'sunlight_minutes', 'mood', 'stress',
                  'energy', 'journal')
        current = conn.execute(
            'SELECT * FROM lifestyle_days WHERE user_id = ? AND date = ?',
            (user_id, date),
        ).fetchone()
        merged = {f: (data[f] if f in data else (current[f] if current else None))
                  for f in fields}
        # Only the fields the assistant writes count as correcting it; adding a
        # journal line to the same day is not.
        if current and any(merged[f] != current[f] for f in ('water_ml', 'steps', 'mood')):
            action_log.note_change(conn, user_id, 'lifestyle_days', current['id'])

        conn.execute(
            'INSERT INTO lifestyle_days (user_id, date, water_ml, steps, '
            'sunlight_minutes, mood, stress, energy, journal) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(user_id, date) DO UPDATE SET '
            'water_ml = excluded.water_ml, steps = excluded.steps, '
            'sunlight_minutes = excluded.sunlight_minutes, mood = excluded.mood, '
            'stress = excluded.stress, energy = excluded.energy, '
            'journal = excluded.journal',
            (user_id, date, merged['water_ml'], merged['steps'],
             merged['sunlight_minutes'], merged['mood'], merged['stress'],
             merged['energy'], merged['journal']),
        )
        conn.commit()
        _recompute(conn, user_id, date)
        conn.commit()

    row = conn.execute(
        'SELECT * FROM lifestyle_days WHERE user_id = ? AND date = ?',
        (user_id, date),
    ).fetchone()
    sleep_row = conn.execute(
        'SELECT * FROM sleep_entries WHERE user_id = ? AND date = ?',
        (user_id, date),
    ).fetchone()
    _, targets, _ = _profile_and_targets(conn, user_id, date)
    conn.close()

    return jsonify({
        'date': date,
        'lifestyle': dict(row) if row else None,
        'sleep': dict(sleep_row) if sleep_row else None,
        'targets': targets,
    })


@nutrition_bp.route('/api/lifestyle')
@_auth
def lifestyle_summary():
    """The Lifestyle dashboard: recent sleep, water, steps and mood, plus targets."""
    user_id = session.get('user_id')
    conn = _get_db()
    limit = min(int(request.args.get('days', 30)), 180)

    lifestyle = conn.execute(
        'SELECT * FROM lifestyle_days WHERE user_id = ? ORDER BY date DESC LIMIT ?',
        (user_id, limit),
    ).fetchall()
    sleep_rows = conn.execute(
        'SELECT * FROM sleep_entries WHERE user_id = ? ORDER BY date DESC LIMIT ?',
        (user_id, limit),
    ).fetchall()

    today = _date.today().isoformat()
    _, targets, _ = _profile_and_targets(conn, user_id, today)

    nights = [dict(row) for row in reversed(sleep_rows)]
    durations = [n['duration_minutes'] for n in nights if n['duration_minutes']]

    # Consistency is reported as the same number the scorer uses, not a second
    # definition of it - two ways to compute "how regular is your sleep" would
    # eventually disagree.
    consistency = None
    if nights:
        computed = scoring.producers.sleep_ratios(
            nights, [nights[-1]['date']],
            {nights[-1]['date']: targets.get('sleep_minutes')},
        )
        entry = computed.get(nights[-1]['date'], {}).get('Discipline')
        consistency = round(entry[0] * 100) if entry else None

    conn.close()
    return jsonify({
        'sleep': nights,
        'lifestyle': [dict(row) for row in reversed(lifestyle)],
        'targets': targets,
        'averages': {
            'sleep_minutes': round(sum(durations) / len(durations)) if durations else None,
            'schedule_consistency': consistency,
            'water_ml': _mean([r['water_ml'] for r in lifestyle]),
            'steps': _mean([r['steps'] for r in lifestyle]),
        },
    })


def _mean(values):
    present = [v for v in values if v]
    return round(sum(present) / len(present)) if present else None


# --- profile ----------------------------------------------------------------

@nutrition_bp.route('/api/profile', methods=['GET', 'PUT'])
@_auth
def profile():
    user_id = session.get('user_id')
    conn = _get_db()

    if request.method == 'PUT':
        data = request.json or {}
        fields = ('birth_year', 'sex', 'height_cm', 'activity_level', 'goal',
                  'calorie_target', 'protein_target_g', 'carb_target_g',
                  'fat_target_g', 'fibre_target_g', 'water_target_ml',
                  'step_target', 'sleep_target_minutes', 'weight_unit')
        current = conn.execute('SELECT * FROM user_profile WHERE user_id = ?',
                               (user_id,)).fetchone()
        merged = {f: (data[f] if f in data else (current[f] if current else None))
                  for f in fields}

        # activity_level and goal are NOT NULL with schema defaults, so a partial
        # PUT that omits them - "just set my calorie target" - would otherwise
        # fail against a profile row that does not exist yet.
        merged['activity_level'] = merged['activity_level'] or 'moderate'
        merged['goal'] = merged['goal'] or 'maintain'
        # Same reason, and one more: this one decides what a number typed into
        # the logging screen means, so an unrecognised value must not reach the
        # column. It is a default for new sets only - stored sets keep the unit
        # they were lifted in, and changing this never reinterprets history.
        merged['weight_unit'] = normalise_unit(merged['weight_unit'])

        assignments = ', '.join(f'{f} = excluded.{f}' for f in fields)
        conn.execute(
            f"INSERT INTO user_profile (user_id, {', '.join(fields)}) "
            f"VALUES (?{', ?' * len(fields)}) "
            f'ON CONFLICT(user_id) DO UPDATE SET {assignments}, '
            'updated_at = CURRENT_TIMESTAMP',
            (user_id, *(merged[f] for f in fields)),
        )
        conn.commit()

        # Targets feed the adherence signal, so changing them rescores history.
        # No date: targets feed the "hit your calorie target" rules, so
        # changing them re-judges every day.
        _recompute(conn, user_id)
        conn.commit()

    today = _date.today().isoformat()
    stored, targets, weight = _profile_and_targets(conn, user_id, today)
    conn.close()

    return jsonify({
        'profile': stored,
        'targets': targets,
        'body_weight_kg': weight,
    })
