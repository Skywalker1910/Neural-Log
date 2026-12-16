"""Suggesting a recipe in taps, and keeping it in the recipe book.

The bug this started from: "suggest a new protein rich meal" got a recipe in
text and then the meal-logging picker, because the word "meal" set off the
logging fallback. Someone asking for ideas is about to cook. These pin the
flow that replaces it - meal, diet, cuisine, three ideas, the one they pick,
and the recipe book - and that no logging card appears anywhere in it.
"""
import json

import assistant.recipes as recipes
import assistant.tools as tools
from conftest import register
from test_assistant_api import call, sse, turn, use_fake

IDEAS = {
    'title': 'Three high-protein dinners',
    'recipes': [
        {'name': 'Chicken rice bowl', 'summary': 'Quick and filling', 'servings': 2, 'minutes': 25,
         'ingredients': [{'name': 'Chicken breast', 'grams': 300}, {'name': 'Rice', 'grams': 300},
                         {'name': 'Unobtainium sauce', 'grams': 30}],
         'steps': ['Cook the rice.', 'Grill the chicken.', 'Serve together.']},
        {'name': 'Egg fried oats', 'summary': 'Savoury', 'servings': 1, 'minutes': 10,
         'ingredients': [{'name': 'Egg', 'grams': 100}, {'name': 'Oats', 'grams': 50}],
         'steps': ['Fry it all.']},
    ],
}


def chat(client, message):
    return sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))


def card_of(events):
    return next((e['card'] for e in events if e['type'] == 'input_card'), None)


def tap(card, label):
    return next(o['value'] for o in card['options'] if o['label'] == label)


def test_asking_for_a_meal_idea_never_brings_the_logging_picker(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='Try a chicken burrito bowl.'))
    assert card_of(chat(client, 'suggest a new protein rich meal')) is None


def test_the_questions_are_answered_without_the_model(client, monkeypatch):
    register(client)
    fake = use_fake(monkeypatch,
                    turn(calls=[call('start_recipe', {'meal': None, 'diet': None, 'cuisine': None,
                                                      'wish': 'high protein'})]),
                    turn(text='Which meal?'))

    meal_card = card_of(chat(client, 'suggest a protein rich meal'))
    assert meal_card['id'] == 'recipe-meal'
    calls = fake.calls

    diet_card = card_of(chat(client, tap(meal_card, 'Dinner')))
    cuisine_card = card_of(chat(client, tap(diet_card, 'Non-veg')))

    assert diet_card['id'] == 'recipe-diet' and cuisine_card['id'] == 'recipe-cuisine'
    assert fake.calls == calls, 'a fixed next question should not cost a model turn'
    last = tap(cuisine_card, 'Mexican')
    assert recipes.parse(last) == {'wish': 'high-protein', 'meal': 'dinner', 'diet': 'non-veg',
                                   'cuisine': 'mexican'}


def test_start_recipe_with_everything_known_goes_straight_to_ideas(client, app_module):
    register(client)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1)
    result = tools.start_recipe(ctx, meal='lunch', diet='vegan', cuisine='Indian', wish=None)
    assert result['ready'] is True and ctx.card is None
    assert result['for'] == 'a vegan Indian lunch'


def test_ideas_are_matched_to_the_catalogue_with_numbers_per_serving(client, app_module):
    register(client)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1)

    tools.present_recipe_options(ctx, **IDEAS)

    card = ctx.card
    assert card['layout'] == 'list' and len(card['options']) == 2
    assert 'kcal' in card['options'][0]['detail'] and 'g protein' in card['options'][0]['detail']
    suggestion_id = int(card['options'][0]['value'].split('pick_recipe=')[1].rstrip(']'))
    _, saved = recipes.load(ctx.conn, 1, suggestion_id)
    matched = {item['name']: item['food_id'] for item in saved['ingredients']}
    assert matched['Chicken breast'] and matched['Rice']
    assert matched['Unobtainium sauce'] is None


def test_one_to_four_recipes_is_refused(client, app_module):
    register(client)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1)
    try:
        tools.present_recipe_options(ctx, title='x', recipes=IDEAS['recipes'][:1])
    except tools.ToolError:
        return
    raise AssertionError('one recipe was accepted')


def suggest(client, monkeypatch):
    use_fake(monkeypatch, turn(calls=[call('present_recipe_options', IDEAS)]), turn(text='Pick one.'))
    return card_of(chat(client, 'Mexican [[recipe meal=dinner diet=non-veg cuisine=mexican]]'))


def test_picking_shows_the_recipe_and_saving_it_fills_the_book(client, app_module, monkeypatch):
    register(client)
    options = suggest(client, monkeypatch)
    assert options['id'].startswith('recipe-options-')

    detail = card_of(chat(client, tap(options, 'Chicken rice bowl')))
    assert detail['title'] == 'Chicken rice bowl'
    headings = [section['heading'] for section in detail['sections']]
    assert headings == ['Ingredients · 2 servings', 'Method']
    assert any('(not counted)' in item for item in detail['sections'][0]['items'])

    events = chat(client, tap(detail, 'Add to my recipe book'))

    applied = next(e for e in events if e['type'] == 'applied')
    action = applied['actions'][0]
    assert action['type'] == 'recipe' and action['target']['path'].startswith('/nutrition/book')
    # They are cooking: nothing asks them to log a meal.
    assert card_of(events) is None
    book = client.get('/api/recipes').get_json()['recipes']
    assert [recipe['name'] for recipe in book] == ['Chicken rice bowl']
    assert book[0]['servings'] == 2 and len(book[0]['ingredients']) == 2
    assert book[0]['instructions'] == ['Cook the rice.', 'Grill the chicken.', 'Serve together.']
    assert 'Unobtainium sauce' in book[0]['notes']

    again = chat(client, tap(detail, 'Add to my recipe book'))
    assert 'already in your recipe book' in next(e for e in again if e['type'] == 'done')['reply']

    # Undo takes it out of the book (archived, the way the page removes one).
    assert client.post(f'/api/assistant/actions/{action["id"]}/undo').status_code == 200
    assert client.get('/api/recipes').get_json()['recipes'] == []


def test_not_now_ends_the_flow_quietly(client, monkeypatch):
    register(client)
    options = suggest(client, monkeypatch)
    detail = card_of(chat(client, tap(options, 'Egg fried oats')))
    events = chat(client, tap(detail, 'Not now'))
    assert next(e for e in events if e['type'] == 'done')['reply'] == 'No problem. Enjoy cooking!'
    assert card_of(events) is None


def test_someone_elses_suggestion_cannot_be_opened_or_saved(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    other = conn.execute("INSERT INTO ai_suggestions (user_id, payload) VALUES (99, ?)",
                         (json.dumps({'name': 'Theirs'}),)).lastrowid
    conn.commit()
    for verb in ('pick', 'save'):
        answer = recipes.handle(conn, 1, f'x [[{verb}_recipe={other}]]')
        assert answer['card'] is None and answer['queued'] == []


def test_editing_a_saved_recipe_counts_as_a_correction(client, app_module, monkeypatch):
    register(client)
    options = suggest(client, monkeypatch)
    detail = card_of(chat(client, tap(options, 'Chicken rice bowl')))
    action = next(e for e in chat(client, tap(detail, 'Add to my recipe book'))
                  if e['type'] == 'applied')['actions'][0]
    recipe_id = client.get('/api/recipes').get_json()['recipes'][0]['id']

    client.put(f'/api/recipes/{recipe_id}', json={'name': 'My rice bowl'})

    row = app_module.get_db_connection().execute(
        'SELECT corrections FROM ai_actions WHERE id = ?', (action['id'],)).fetchone()
    assert row['corrections'] == 1
