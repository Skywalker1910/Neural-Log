"""Pulse and the kitchen: get_inventory, propose_inventory_item, propose_dish,
and search_foods preferring what you keep.

Proposals go through the real store and the real undo, so these cover the
whole propose / apply / Undo path and its ownership checks, not just the tool
functions.
"""
import pytest

import assistant.actions as action_log
import assistant.store as store
import assistant.tools as tools
from conftest import register


def _user(client, app_module, username):
    register(client, username=username)
    conn = app_module.get_db_connection()
    user_id = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    client.post('/logout')
    return conn, user_id


def _apply(conn, user_id, ctx):
    proposal_id = store.create_proposal(conn, user_id, None, ctx.queued)
    return store.apply(conn, user_id, proposal_id)


def _food_id(conn, name):
    return conn.execute('SELECT id FROM foods WHERE user_id IS NULL AND name = ?', (name,)).fetchone()['id']


def test_get_inventory_lists_the_kitchen_and_the_dishes(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    ctx = tools.ToolContext(conn, alice)
    result = tools.TOOLS['get_inventory']['handler'](ctx, category=None, query=None)
    assert 'Onion' in [food['name'] for food in result['inventory']['vegetable']]
    assert result['dishes'] == []

    dal = tools.TOOLS['get_inventory']['handler'](ctx, category='legume', query='dal')
    assert set(dal['inventory']) == {'legume'}
    assert all('Dal' in food['name'] for food in dal['inventory']['legume'])


def test_search_foods_puts_the_inventory_first(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    ctx = tools.ToolContext(conn, alice)
    found = tools.search_foods(ctx, 'rice')['foods']
    assert found[0]['origin'] == 'inventory'
    origins = [food['origin'] for food in found]
    assert origins.index('library') > max(i for i, o in enumerate(origins) if o == 'inventory')


def test_adding_a_library_food_applies_and_undoes(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    ctx = tools.ToolContext(conn, alice)
    kale = _food_id(conn, 'Kale')
    tools.TOOLS['propose_inventory_item']['handler'](
        ctx, food_id=kale, name=None, category=None, kcal_per_100g=None, protein_per_100g=None,
        carbs_per_100g=None, fat_per_100g=None, serving_name=None, serving_grams=None, cuisine='italian')
    result = _apply(conn, alice, ctx)
    assert result['failed'] is None
    action = result['actions'][0]
    assert action['target']['path'].startswith('/nutrition?view=inventory')
    row = conn.execute('SELECT * FROM pantry_items WHERE user_id = ? AND food_id = ?', (alice, kale)).fetchone()
    assert row['cuisine'] == 'italian'

    action_log.undo(conn, alice, action['id'])
    assert conn.execute('SELECT 1 FROM pantry_items WHERE user_id = ? AND food_id = ?',
                        (alice, kale)).fetchone() is None


def test_their_own_food_needs_their_numbers(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    ctx = tools.ToolContext(conn, alice)
    handler = tools.TOOLS['propose_inventory_item']['handler']
    base = dict(food_id=None, category='grain', protein_per_100g=None, carbs_per_100g=None,
                fat_per_100g=None, serving_name='1 pack', serving_grams=85, cuisine='japanese')
    with pytest.raises(tools.ToolError, match='Calories'):
        handler(ctx, name='Udon pack', kcal_per_100g=None, **base)
    with pytest.raises(tools.ToolError):
        handler(ctx, name='Udon pack', kcal_per_100g=5000, **base)
    assert ctx.queued == []
    assert conn.execute("SELECT 1 FROM foods WHERE name = 'Udon pack'").fetchone() is None, \
        'validating a proposal must not write'

    handler(ctx, name='Udon pack', kcal_per_100g=130, **base)
    result = _apply(conn, alice, ctx)
    food = conn.execute("SELECT * FROM foods WHERE name = 'Udon pack'").fetchone()
    assert food['user_id'] == alice and food['source'] == 'custom' and food['is_countable'] == 1
    assert conn.execute('SELECT cuisine FROM pantry_items WHERE food_id = ?', (food['id'],)).fetchone()['cuisine'] == 'japanese'

    action_log.undo(conn, alice, result['actions'][0]['id'])
    assert conn.execute('SELECT archived FROM foods WHERE id = ?', (food['id'],)).fetchone()['archived'] == 1
    assert conn.execute('SELECT 1 FROM pantry_items WHERE food_id = ?', (food['id'],)).fetchone() is None


def test_re_adding_a_hidden_staple_undoes_back_to_hidden(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    onion = _food_id(conn, 'Onion')
    conn.execute('UPDATE pantry_items SET hidden = 1 WHERE user_id = ? AND food_id = ?', (alice, onion))
    conn.commit()
    ctx = tools.ToolContext(conn, alice)
    tools.TOOLS['propose_inventory_item']['handler'](
        ctx, food_id=onion, name=None, category=None, kcal_per_100g=None, protein_per_100g=None,
        carbs_per_100g=None, fat_per_100g=None, serving_name=None, serving_grams=None, cuisine=None)
    result = _apply(conn, alice, ctx)
    hidden = 'SELECT hidden FROM pantry_items WHERE user_id = ? AND food_id = ?'
    assert conn.execute(hidden, (alice, onion)).fetchone()['hidden'] == 0
    action_log.undo(conn, alice, result['actions'][0]['id'])
    assert conn.execute(hidden, (alice, onion)).fetchone()['hidden'] == 1


def test_propose_dish_saves_a_dish_with_honest_numbers_and_undoes(client, app_module):
    conn, alice = _user(client, app_module, 'alice')
    ctx = tools.ToolContext(conn, alice)
    rice, dal = _food_id(conn, 'White Rice, cooked'), _food_id(conn, 'Toor Dal, cooked')
    queued = tools.TOOLS['propose_dish']['handler'](
        ctx, name='Dal chawal', servings=2, total_grams=None, cuisine='indian',
        items=[{'food_id': rice, 'name': 'rice', 'grams': 300}, {'food_id': dal, 'name': 'dal', 'grams': 200}],
        steps=['Cook the dal.', 'Serve on rice.'])
    assert 'kcal each' in queued['summary']
    assert ctx.queued[0]['items'][0]['name'] == 'White Rice, cooked', 'the card shows the real food'

    result = _apply(conn, alice, ctx)
    action = result['actions'][0]
    assert action['target']['path'].startswith('/nutrition?view=dishes')
    recipe = conn.execute('SELECT * FROM recipes WHERE user_id = ?', (alice,)).fetchone()
    assert recipe['cuisine'] == 'indian' and recipe['servings'] == 2
    food = conn.execute('SELECT * FROM foods WHERE id = ?', (recipe['food_id'],)).fetchone()
    assert food['serving_grams'] == 250

    action_log.undo(conn, alice, action['id'])
    assert conn.execute('SELECT archived FROM recipes WHERE id = ?', (recipe['id'],)).fetchone()['archived'] == 1


def test_proposals_refuse_someone_elses_foods(client, app_module):
    conn, mallory = _user(client, app_module, 'mallory')
    conn.execute("INSERT INTO foods (user_id, slug, source, name, kcal_per_100g) "
                 "VALUES (?, 'custom-secret', 'custom', 'Secret', 100)", (mallory,))
    conn.commit()
    secret = conn.execute("SELECT id FROM foods WHERE slug = 'custom-secret'").fetchone()['id']
    _, alice = _user(client, app_module, 'alice')

    ctx = tools.ToolContext(conn, alice)
    with pytest.raises(tools.ToolError):
        tools.TOOLS['propose_inventory_item']['handler'](
            ctx, food_id=secret, name=None, category=None, kcal_per_100g=None, protein_per_100g=None,
            carbs_per_100g=None, fat_per_100g=None, serving_name=None, serving_grams=None, cuisine=None)
    with pytest.raises(tools.ToolError):
        tools.TOOLS['propose_dish']['handler'](
            ctx, name='Stolen', servings=1, total_grams=None, cuisine=None,
            items=[{'food_id': secret, 'name': 'x', 'grams': 100}], steps=[])

    # An edited card cannot smuggle the id in either: the applier checks again.
    rice = _food_id(conn, 'White Rice, cooked')
    tools.TOOLS['propose_dish']['handler'](
        ctx, name='Mine', servings=1, total_grams=None, cuisine=None,
        items=[{'food_id': rice, 'name': 'rice', 'grams': 100}], steps=[])
    proposal_id = store.create_proposal(conn, alice, None, ctx.queued)
    edited = [{**ctx.queued[0], 'items': [{'food_id': secret, 'name': 'x', 'grams': 100}]}]
    result = store.apply(conn, alice, proposal_id, submitted_actions=edited)
    assert result['failed'] is not None
    assert conn.execute('SELECT 1 FROM recipes WHERE user_id = ?', (alice,)).fetchone() is None
    assert conn.execute('SELECT 1 FROM pantry_items WHERE user_id = ? AND food_id = ?',
                        (alice, secret)).fetchone() is None
