"""The inventory and dishes: what you keep at home, and what you make from it.

The rules worth pinning down:

- every account starts with the staples, whether it existed before the
  inventory did or was created after;
- a staple can be hidden and restored but never removed, and a hidden one
  stays hidden when the list is reseeded;
- nobody can see or touch anyone else's inventory or dishes;
- a dish's per-serving numbers are its ingredients' sum divided honestly;
- logging an inventory item or a dish is the same food_entries row as ever,
  and the older /api/foods and /api/recipes keep working.
"""
import json
from datetime import date

import pytest

import pantry
from conftest import register

TODAY = date.today().isoformat()


@pytest.fixture()
def alice(client):
    register(client, username='alice')
    return client


def _inventory(client, **params):
    query = '&'.join(f'{key}={value}' for key, value in params.items())
    response = client.get(f'/api/inventory{"?" + query if query else ""}')
    assert response.status_code == 200
    return response.get_json()


def _item(client, name):
    return next(item for item in _inventory(client)['items'] if item['food']['name'] == name)


def _library_id(client, name):
    foods = client.get(f'/api/foods?q={name}').get_json()['foods']
    return next(food['id'] for food in foods if food['name'] == name)


# --- the staples -----------------------------------------------------------------

def test_every_staple_is_a_real_library_food():
    """A typo in the list would silently leave a hole in everyone's kitchen."""
    library = {food['slug'] for food in json.loads(
        (pantry.DEFAULTS_PATH.parent / 'foods.json').read_text(encoding='utf-8'))['foods']}
    _, slugs = pantry.load_defaults()
    assert 55 <= len(slugs) <= 70
    assert [slug for slug in slugs if slug not in library] == []


def test_a_new_account_starts_with_the_staples(alice):
    data = _inventory(alice)
    names = {item['food']['name'] for item in data['items']}
    _, slugs = pantry.load_defaults()

    assert len(data['items']) == len(slugs)
    assert all(item['is_default'] for item in data['items'])
    for name in ('Onion', 'Tomato', 'Cabbage', 'Lettuce', 'Bell Pepper', 'Apple', 'Orange',
                 'Banana', 'Milk, whole', 'Milk, low-fat (1%)', 'Milk, skimmed', 'Cheddar Cheese'):
        assert name in names, name
    categories = [entry['category'] for entry in data['categories']]
    assert categories[:3] == ['vegetable', 'fruit', 'dairy']


def test_accounts_that_predate_the_inventory_are_seeded_on_startup(app_module, alice):
    """The migration path: an account with no pantry rows and no seed record,
    exactly what every existing account looks like after 034 runs."""
    conn = app_module.get_db_connection()
    conn.execute('DELETE FROM pantry_items')
    conn.execute('DELETE FROM pantry_seeded')
    conn.commit()
    conn.close()
    assert _inventory(alice)['items'] == []

    app_module.init_db()

    assert len(_inventory(alice)['items']) == len(pantry.load_defaults()[1])


def test_reseeding_is_a_no_op(app_module, alice):
    conn = app_module.get_db_connection()
    assert pantry.seed_defaults(conn) == 0
    assert pantry.seed_defaults(conn, 1) == 0
    conn.close()


def test_a_longer_list_reaches_existing_accounts_but_hidden_stays_hidden(app_module, alice, tmp_path):
    onion = _item(alice, 'Onion')
    alice.put(f'/api/inventory/{onion["id"]}', json={'hidden': True})

    longer = tmp_path / 'defaults.json'
    longer.write_text(json.dumps({'version': 99, 'staples': {'all': ['onion', 'kale']}}))
    conn = app_module.get_db_connection()
    added = pantry.seed_defaults(conn, path=longer)
    conn.commit()
    conn.close()

    assert added == 1
    names = {item['food']['name'] for item in _inventory(alice)['items']}
    assert 'Kale' in names
    assert 'Onion' not in names, 'a staple somebody hid must not come back by itself'


# --- hide, restore, add, remove ----------------------------------------------------------

def test_a_default_can_be_hidden_and_restored_but_not_removed(alice):
    onion = _item(alice, 'Onion')

    refused = alice.delete(f'/api/inventory/{onion["id"]}')
    assert refused.status_code == 400
    assert 'hidden' in refused.get_json()['error']

    assert alice.put(f'/api/inventory/{onion["id"]}', json={'hidden': True}).get_json()['hidden'] is True
    data = _inventory(alice)
    assert 'Onion' not in {item['food']['name'] for item in data['items']}
    assert data['hidden_count'] == 1
    hidden = [item for item in _inventory(alice, include_hidden=1)['items'] if item['hidden']]
    assert [item['food']['name'] for item in hidden] == ['Onion']

    restored = alice.put(f'/api/inventory/{onion["id"]}', json={'hidden': False}).get_json()
    assert restored['hidden'] is False
    assert 'Onion' in {item['food']['name'] for item in _inventory(alice)['items']}


def test_adding_a_library_food_and_tagging_it(alice):
    kale = _library_id(alice, 'Kale')
    created = alice.post('/api/inventory', json={'food_id': kale, 'cuisine': 'italian', 'note': 'for soup'})
    assert created.status_code == 201
    item = created.get_json()
    assert item['is_default'] is False and item['cuisine'] == 'italian'

    again = alice.post('/api/inventory', json={'food_id': kale})
    assert again.status_code == 200, 'adding twice is the same row, not a duplicate'
    assert again.get_json()['id'] == item['id']

    assert [i['food']['name'] for i in _inventory(alice, q='italian')['items']] == ['Kale']
    assert alice.delete(f'/api/inventory/{item["id"]}').status_code == 200
    assert 'Kale' not in {i['food']['name'] for i in _inventory(alice)['items']}


def test_adding_a_hidden_staple_unhides_it(alice):
    onion = _item(alice, 'Onion')
    alice.put(f'/api/inventory/{onion["id"]}', json={'hidden': True})
    response = alice.post('/api/inventory', json={'food_id': onion['food_id']})
    assert response.status_code == 200
    assert response.get_json()['hidden'] is False


def test_a_typed_in_food_joins_the_inventory(alice):
    response = alice.post('/api/inventory', json={
        'food': {'name': 'Overnight oats', 'category': 'grain', 'kcal_per_100g': 150,
                 'protein_per_100g': 6, 'serving_name': '1 jar', 'serving_grams': 250,
                 'is_countable': True},
        'cuisine': None,
    })
    assert response.status_code == 201
    item = response.get_json()
    assert item['food']['is_custom'] is True
    assert item['food']['serving_grams'] == 250 and item['food']['is_countable'] is True


def test_creating_a_custom_food_or_scanning_a_label_adds_it_to_the_inventory(alice):
    """The label scanner saves through POST /api/foods, so this covers both."""
    created = alice.post('/api/foods', json={
        'name': 'Shin Ramyun', 'kcal_per_100g': 420, 'serving_name': '1 pack',
        'serving_grams': 120, 'is_countable': True, 'category': 'grain', 'cuisine': 'korean',
    })
    assert created.status_code == 201
    assert created.get_json()['origin'] == 'inventory'
    item = _item(alice, 'Shin Ramyun')
    assert item['cuisine'] == 'korean' and item['is_default'] is False


def test_removing_your_own_food_archives_it_but_keeps_logged_meals(alice):
    food = alice.post('/api/foods', json={'name': 'Protein bar X', 'kcal_per_100g': 380,
                                          'serving_grams': 60}).get_json()
    alice.post(f'/api/nutrition/{TODAY}/entries', json={'food_id': food['id'], 'servings': 1, 'meal': 'snack'})

    item = _item(alice, 'Protein bar X')
    assert alice.delete(f'/api/inventory/{item["id"]}').status_code == 200

    names = [f['name'] for f in alice.get('/api/foods?q=Protein bar X').get_json()['foods']]
    assert names == []
    day = alice.get(f'/api/nutrition/{TODAY}').get_json()
    assert day['totals']['calories'] == pytest.approx(228)


def test_food_validation(alice):
    assert alice.post('/api/inventory', json={}).status_code == 400
    assert alice.post('/api/inventory', json={'food': {'name': 'X'}}).status_code == 400
    assert alice.post('/api/inventory', json={'food': {'name': 'X', 'kcal_per_100g': 5000}}).status_code == 400
    assert alice.post('/api/inventory', json={'food_id': 999999}).status_code == 404
    onion = _item(alice, 'Onion')
    assert alice.put(f'/api/inventory/{onion["id"]}', json={'cuisine': 'x' * 31}).status_code == 400


# --- isolation ----------------------------------------------------------------------------

def test_alice_cannot_see_or_change_mallorys_inventory_or_dishes(client):
    register(client, username='mallory')
    secret = client.post('/api/foods', json={'name': 'Mallory secret sauce', 'kcal_per_100g': 99}).get_json()
    item = _item(client, 'Mallory secret sauce')
    onion = _item(client, 'Onion')
    dish = client.post('/api/dishes', json={
        'name': 'Mallory stew', 'servings': 2,
        'ingredients': [{'food_id': secret['id'], 'grams': 200}]}).get_json()
    client.post('/logout')

    register(client, username='alice')
    names = {i['food']['name'] for i in _inventory(client, include_hidden=1)['items']}
    assert 'Mallory secret sauce' not in names
    for path in (f'/api/inventory/{item["id"]}', f'/api/inventory/{onion["id"]}'):
        assert client.get(path).status_code == 404
        assert client.put(path, json={'hidden': True}).status_code == 404
        assert client.delete(path).status_code == 404
    assert client.post('/api/inventory', json={'food_id': secret['id']}).status_code == 404
    assert client.get('/api/dishes').get_json()['dishes'] == []
    assert client.get(f'/api/dishes/{dish["id"]}').status_code == 404
    assert client.put(f'/api/dishes/{dish["id"]}', json={'name': 'mine now'}).status_code == 404
    assert client.delete(f'/api/dishes/{dish["id"]}').status_code == 404
    borrowed = client.post('/api/dishes', json={'name': 'Borrowed', 'ingredients': [
        {'food_id': secret['id'], 'grams': 100}]})
    assert borrowed.status_code == 400, "a dish cannot be built from somebody else's food"

    client.post('/logout')
    from conftest import login
    login(client, username='mallory')
    assert client.get(f'/api/inventory/{onion["id"]}').get_json()['hidden'] is False


# --- dishes -------------------------------------------------------------------------------

def test_a_dish_reports_nutrition_per_serving_and_per_100g(alice):
    """300 g rice (130/100) + 200 g dal (116/100... whatever the library says),
    cooked for four: per serving is a quarter of the pot."""
    rice = _item(alice, 'White Rice, cooked')['food']
    dal = _item(alice, 'Toor Dal, cooked')['food']
    response = alice.post('/api/dishes', json={
        'name': 'Dal chawal', 'servings': 4, 'cuisine': 'indian',
        'ingredients': [{'food_id': rice['id'], 'grams': 300}, {'food_id': dal['id'], 'grams': 200}],
    })
    assert response.status_code == 201
    dish = response.get_json()

    total_kcal = rice['kcal_per_100g'] * 3 + dal['kcal_per_100g'] * 2
    assert dish['cuisine'] == 'indian'
    assert dish['per_serving']['grams'] == 125
    assert dish['per_serving']['kcal'] == pytest.approx(total_kcal / 4, abs=0.2)
    assert dish['per_100g']['kcal'] == pytest.approx(total_kcal / 5, abs=0.2)
    assert all(ingredient['in_inventory'] for ingredient in dish['ingredients'])

    # The cooked weight changes the density, not the portion's calories.
    updated = alice.put(f'/api/dishes/{dish["id"]}', json={'total_grams': 1000}).get_json()
    assert updated['per_serving']['grams'] == 250
    assert updated['per_serving']['kcal'] == pytest.approx(total_kcal / 4, abs=0.3)
    assert updated['per_100g']['kcal'] == pytest.approx(total_kcal / 10, abs=0.2)


def test_dishes_and_recipes_are_one_store(alice):
    apple = _item(alice, 'Apple')['food']
    dish = alice.post('/api/dishes', json={'name': 'Apple slices', 'ingredients': [
        {'food_id': apple['id'], 'grams': 180}]}).get_json()

    recipes = alice.get('/api/recipes').get_json()['recipes']
    assert [r['id'] for r in recipes] == [dish['id']]
    assert alice.get(f'/api/recipes/{dish["id"]}').get_json()['name'] == 'Apple slices'
    assert alice.delete(f'/api/dishes/{dish["id"]}').status_code == 200
    assert alice.get('/api/recipes').get_json()['recipes'] == []


def test_dish_validation(alice):
    apple = _item(alice, 'Apple')['food']
    body = {'name': 'X', 'ingredients': [{'food_id': apple['id'], 'grams': 100}]}
    assert alice.post('/api/dishes', json={**body, 'servings': 0}).status_code == 201, '0 means 1'
    assert alice.post('/api/dishes', json={**body, 'servings': 500}).status_code == 400
    assert alice.post('/api/dishes', json={**body, 'cuisine': 'y' * 40}).status_code == 400
    assert alice.post('/api/dishes', json={'name': 'Y', 'ingredients': []}).status_code == 400


# --- logging ------------------------------------------------------------------------------

def test_an_inventory_item_is_logged_by_its_serving(alice):
    apple = _item(alice, 'Apple')['food']
    response = alice.post(f'/api/nutrition/{TODAY}/entries',
                          json={'food_id': apple['id'], 'servings': 2, 'meal': 'snack'})
    assert response.status_code == 201
    entry = alice.get(f'/api/nutrition/{TODAY}').get_json()['by_meal']['snack'][0]
    assert entry['grams'] == apple['serving_grams'] * 2


def test_a_dish_is_logged_by_servings_or_grams_to_a_meal(alice):
    rice = _item(alice, 'White Rice, cooked')['food']
    dish = alice.post('/api/dishes', json={'name': 'Rice pot', 'servings': 4, 'ingredients': [
        {'food_id': rice['id'], 'grams': 800}]}).get_json()

    alice.post(f'/api/nutrition/{TODAY}/entries', json={'food_id': dish['food_id'], 'servings': 1, 'meal': 'lunch'})
    alice.post(f'/api/nutrition/{TODAY}/entries', json={'food_id': dish['food_id'], 'grams': 50, 'meal': 'dinner'})
    day = alice.get(f'/api/nutrition/{TODAY}').get_json()

    assert day['by_meal']['lunch'][0]['grams'] == 200
    assert day['by_meal']['dinner'][0]['grams'] == 50
    assert day['totals']['calories'] == pytest.approx(rice['kcal_per_100g'] * 2.5, abs=0.5)


def test_logging_needs_a_known_meal_and_a_serving_to_count(alice):
    salt = _item(alice, 'Olive Oil')['food']
    assert alice.post(f'/api/nutrition/{TODAY}/entries',
                      json={'food_id': salt['id'], 'grams': 10, 'meal': 'brunch'}).status_code == 400
    no_serving = alice.post('/api/foods', json={'name': 'Loose thing', 'kcal_per_100g': 100}).get_json()
    assert alice.post(f'/api/nutrition/{TODAY}/entries',
                      json={'food_id': no_serving['id'], 'servings': 1}).status_code == 400


# --- the picker and the old endpoints -----------------------------------------------------

def test_the_food_list_puts_inventory_and_dishes_first_and_labels_them(alice):
    rice = _item(alice, 'White Rice, cooked')['food']
    alice.post('/api/dishes', json={'name': 'Rice bowl', 'ingredients': [{'food_id': rice['id'], 'grams': 300}]})

    foods = alice.get('/api/foods?q=rice').get_json()['foods']
    origins = [food['origin'] for food in foods]
    assert origins == sorted(origins, key={'inventory': 0, 'dish': 1, 'custom': 2, 'library': 3}.get)
    assert origins[0] == 'inventory' and 'dish' in origins and 'library' in origins
    by_name = {food['name']: food['origin'] for food in foods}
    assert by_name['Rice bowl'] == 'dish'
    assert by_name['Brown Rice, cooked'] == 'library'


def test_the_old_endpoints_still_answer_the_old_way(alice):
    foods = alice.get('/api/foods').get_json()['foods']
    assert len(foods) > 200 and {'id', 'name', 'kcal_per_100g', 'is_custom'} <= set(foods[0])
    created = alice.post('/api/foods', json={'name': 'Plain custom', 'kcal_per_100g': 100})
    assert created.status_code == 201 and created.get_json()['is_custom'] is True
    rice = _library_id(alice, 'White Rice, cooked')
    recipe = alice.post('/api/recipes', json={'name': 'Old style', 'servings': 2, 'ingredients': [
        {'food_id': rice, 'grams': 400}]})
    assert recipe.status_code == 201
    assert 'recipes' in alice.get('/api/recipes').get_json()
    assert alice.post(f'/api/nutrition/{TODAY}/entries',
                      json={'food_id': rice, 'grams': 150, 'meal': 'lunch'}).status_code == 201


def test_deleting_an_account_takes_its_inventory(app_module, client):
    register(client, username='admin')
    client.post('/logout')
    register(client, username='leaver')
    client.post('/logout')
    from conftest import login
    login(client, username='admin')
    conn = app_module.get_db_connection()
    leaver = conn.execute("SELECT id FROM users WHERE username = 'leaver'").fetchone()['id']
    assert conn.execute('SELECT COUNT(*) AS n FROM pantry_items WHERE user_id = ?', (leaver,)).fetchone()['n'] > 0
    conn.close()

    assert client.delete(f'/api/admin/users/{leaver}').status_code == 200
    conn = app_module.get_db_connection()
    for table in ('pantry_items', 'pantry_seeded'):
        assert conn.execute(f'SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?', (leaver,)).fetchone()['n'] == 0
    conn.close()
