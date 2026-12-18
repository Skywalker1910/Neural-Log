"""Suggesting a recipe, in taps: what it is for, what kind, three ideas, keep one.

## The flow

1. "Suggest a protein-rich meal." The model calls `start_recipe` with whatever
   the request already said. Anything missing is asked with a card, one at a
   time: which meal, then the diet, then the cuisine.
2. Those taps are answered here, without the model. There is nothing to
   decide - the next question is fixed - so a model turn would only add
   latency and cost. Each tap carries everything chosen so far in a
   `[[recipe ...]]` tag.
3. When the last answer is in, the model writes two or three recipes with
   `present_recipe_options`. Ingredients are matched to the food catalogue so
   each idea shows calories and protein per serving, and every recipe is kept
   in `ai_suggestions` so the next taps carry only its id.
4. Picking one shows the ingredients and the method, with "Add to my recipe
   book". Saving it writes the same recipe and food rows the recipe page does,
   as an applied action with Undo.

## Why no meal-logging card follows

Someone choosing a recipe is about to cook, not reporting what they ate. The
flow ends on the recipe, and logging waits until they say they have eaten.
"""
import json
import re

from .cardkit import choice_card, slug

MEALS = ('breakfast', 'lunch', 'dinner', 'snack')
DIETS = (
    ('Vegetarian', 'vegetarian', 'No meat or fish'),
    ('Non-veg', 'non-veg', 'Meat, fish or eggs'),
    ('Vegan', 'vegan', 'Nothing from animals'),
    ('Eggetarian', 'eggetarian', 'Vegetarian plus eggs'),
)
CUISINES = (
    ('Indian', 'indian'), ('Mediterranean', 'mediterranean'), ('Mexican', 'mexican'),
    ('East Asian', 'east-asian'), ('Italian', 'italian'), ('American', 'american'),
    ('Middle Eastern', 'middle-eastern'), ('Surprise me', 'any'),
)

_TAG = re.compile(r'\[\[recipe((?:\s+\w+=[\w-]*)*)\s*\]\]')


_slug = slug


def parse(message):
    """The choices a [[recipe ...]] tag carries, or None when there is no tag."""
    match = _TAG.search(message or '')
    if not match:
        return None
    return dict(re.findall(r'(\w+)=([\w-]*)', match.group(1)))


def tag(choices):
    parts = ' '.join(f'{key}={value}' for key, value in choices.items() if value)
    return f'[[recipe {parts}]]'


def describe(choices):
    """'a vegetarian Indian dinner, high-protein' - for the model and for titles."""
    diet = {'non-veg': 'non-vegetarian'}.get(choices.get('diet'), choices.get('diet') or '')
    cuisine = '' if choices.get('cuisine') in (None, 'any') else choices['cuisine'].replace('-', ' ').title()
    words = ' '.join(part for part in (diet, cuisine, choices.get('meal') or 'meal') if part)
    wish = (choices.get('wish') or '').replace('-', ' ')
    return f'a {words}' + (f', {wish}' if wish else '')


def _card(card_id, title, prompt, options, other=True):
    return choice_card(card_id, 'nutrition', 'Recipe ideas', title, prompt,
                       allow_other=other, options=options)


def next_question(choices):
    """The card for the first thing not chosen yet, or None when all are in."""
    if not choices.get('meal'):
        return _card('recipe-meal', 'Which meal is it for?', 'I will suggest a few to choose from.', [
            {'label': meal.title(), 'detail': None,
             'value': f'For {meal} {tag({**choices, "meal": meal})}'}
            for meal in MEALS
        ], other=False)
    if not choices.get('diet'):
        return _card('recipe-diet', 'What kind of food?', '', [
            {'label': label, 'detail': detail, 'value': f'{label} {tag({**choices, "diet": value})}'}
            for label, value, detail in DIETS
        ], other=False)
    if not choices.get('cuisine'):
        return _card('recipe-cuisine', 'Any cuisine in mind?', 'Or let me choose.', [
            {'label': label, 'detail': None, 'value': f'{label} {tag({**choices, "cuisine": value})}'}
            for label, value in CUISINES
        ], other=False)
    return None


# --- ingredients against the catalogue ---------------------------------------------

#: Words that describe preparation rather than the food. An ingredient may
#: carry them and still match a catalogue entry that does not.
PREP = frozenset( """
    boneless skinless fresh chopped diced sliced minced large small medium ripe
    lean extra virgin plain organic frozen canned tinned grated shredded toasted
    roasted boiled steamed grilled baked fried cooked raw dry dried uncooked whole
    finely roughly thinly peeled crushed low fat lowfat light skimmed reduced fillet
    free nonfat unsweetened
    """.split())


def _stem(word):
    """Plural to singular, near enough: oats -> oat, tomatoes -> tomato."""
    for suffix, replacement in (('ies', 'y'), ('oes', 'o'), ('ches', 'ch'), ('shes', 'sh'), ('s', '')):
        if word.endswith(suffix) and len(word) > len(suffix) + 2:
            return word[: -len(suffix)] + replacement
    return word


def _words(text):
    return [_stem(word) for word in re.findall(r'[a-z]+', text.lower())]


#: Compared after stemming, the same as the words they are checked against.
_PREP = frozenset(_stem(word) for word in PREP)


def match_food(conn, user_id, name, prefer=None):
    """The catalogue food an ingredient name means, or None when unsure.

    A recipe saved to the book needs real food ids for its macros. Asking the
    model to search for every ingredient of three recipes would be twenty tool
    calls, so names are matched here - strictly. "Rice" must not become "Rice
    Cakes", nor "Oats" "Oat Milk": the main noun (the last word before any
    comma) has to agree, and every word that is not preparation has to appear.
    An ingredient that matches nothing is shown as not counted, never swapped
    for something close.

    `prefer` is a set of food ids to choose first among equally good matches -
    the person's inventory, so "milk" is the milk they keep.
    """
    wanted = [word for word in _words(name or '') if word not in _PREP]
    if not wanted:
        return None
    head = wanted[-1]
    rows = conn.execute(
        'SELECT id, name, kcal_per_100g, protein_per_100g FROM foods '
        'WHERE name LIKE ? AND (user_id IS NULL OR user_id = ?) AND COALESCE(archived, 0) = 0 '
        "AND COALESCE(source, '') != 'recipe' LIMIT 300",
        (f'%{head[:-1] if len(head) > 4 else head}%', user_id),
    ).fetchall()

    best, best_score = None, None
    for row in rows:
        main, _, qualifier = row['name'].lower().partition(',')
        main_words = _words(main)
        if not main_words or main_words[-1] != head:
            continue
        everything = set(_words(row['name']))
        if any(word not in everything for word in wanted):
            continue
        extra = len([word for word in main_words if word not in wanted])
        # Same qualifier as asked ("cooked", "dry") wins; otherwise the plainest.
        asked = set(_words(name or '')) & _PREP
        qualifier_words = set(_words(qualifier))
        score = (0 if prefer and row['id'] in prefer else 1, extra,
                 0 if asked & qualifier_words else 1, len(row['name']))
        if best_score is None or score < best_score:
            best, best_score = row, score
    return best


def resolve(conn, user_id, recipe):
    """Attach catalogue foods and per-serving numbers to a model's recipe."""
    servings = max(1, min(12, int(recipe.get('servings') or 1)))
    ingredients, kcal, protein = [], 0.0, 0.0
    for item in (recipe.get('ingredients') or [])[:20]:
        grams = float(item.get('grams') or 0)
        if grams <= 0 or grams > 5000:
            continue
        food = match_food(conn, user_id, item.get('name'))
        ingredients.append({
            'name': (item.get('name') or '').strip()[:80],
            'grams': round(grams, 1),
            'food_id': food['id'] if food else None,
            'food_name': food['name'] if food else None,
        })
        if food:
            kcal += (food['kcal_per_100g'] or 0) * grams / 100
            protein += (food['protein_per_100g'] or 0) * grams / 100
    return {
        'name': (recipe.get('name') or 'Recipe').strip()[:80],
        'summary': (recipe.get('summary') or '').strip()[:200],
        'servings': servings,
        'minutes': recipe.get('minutes'),
        'ingredients': ingredients,
        'steps': [step.strip()[:500] for step in (recipe.get('steps') or []) if step and step.strip()][:20],
        'kcal_per_serving': round(kcal / servings),
        'protein_per_serving': round(protein / servings),
    }


def save_suggestions(conn, user_id, recipes):
    ids = []
    for recipe in recipes:
        cursor = conn.execute('INSERT INTO ai_suggestions (user_id, kind, payload) VALUES (?, ?, ?)',
                              (user_id, 'recipe', json.dumps(recipe)))
        ids.append(cursor.lastrowid)
    conn.commit()
    return ids


def load(conn, user_id, suggestion_id):
    row = conn.execute("SELECT * FROM ai_suggestions WHERE id = ? AND user_id = ? AND kind = 'recipe'",
                       (suggestion_id, user_id)).fetchone()
    return (row, json.loads(row['payload'])) if row else (None, None)


def _numbers(recipe):
    parts = []
    if recipe.get('minutes'):
        parts.append(f'{recipe["minutes"]} min')
    if recipe.get('kcal_per_serving'):
        parts.append(f'{recipe["kcal_per_serving"]} kcal')
    if recipe.get('protein_per_serving'):
        parts.append(f'{recipe["protein_per_serving"]} g protein')
    return ' · '.join(parts)


def options_card(recipes, ids, title):
    return {
        **_card('recipe-options-' + '-'.join(map(str, ids)), title,
                'Per serving. Tap one to see the ingredients and method.', [
                    {'label': recipe['name'],
                     'detail': ' — '.join(part for part in (recipe['summary'], _numbers(recipe)) if part) or None,
                     'value': f'Let\'s make {recipe["name"]} [[pick_recipe={suggestion_id}]]'}
                    for recipe, suggestion_id in zip(recipes, ids)
                ]),
        'layout': 'list',
    }


def detail_card(suggestion_id, recipe, saved=False):
    ingredients = [
        f'{item["name"]} · {item["grams"]:g} g' + ('' if item['food_id'] else ' (not counted)')
        for item in recipe['ingredients']
    ]
    serving = f'{recipe["servings"]} serving' + ('s' if recipe['servings'] != 1 else '')
    options = [] if saved else [
        {'label': 'Add to my recipe book', 'detail': 'Then you can log it as a dish',
         'value': f'Add {recipe["name"]} to my recipe book [[save_recipe={suggestion_id}]]'},
        {'label': 'Not now', 'detail': None, 'value': f'Not now [[skip_recipe={suggestion_id}]]'},
    ]
    return {
        **_card(f'recipe-{suggestion_id}', recipe['name'], ' — '.join(
            part for part in (recipe['summary'], _numbers(recipe) and f'{_numbers(recipe)} per serving') if part
        ), options, other=False),
        'sections': [
            {'heading': f'Ingredients · {serving}', 'items': ingredients, 'ordered': False},
            {'heading': 'Method', 'items': recipe['steps'], 'ordered': True},
        ],
    }


# --- taps answered without the model ------------------------------------------------

def handle(conn, user_id, message):
    """A tapped recipe card: return {'reply', 'card', 'queued'}, or None.

    None means the model is needed - either there is no recipe tag, or the
    choices are complete and it is time to write the recipes.
    """
    choices = parse(message)
    if choices is not None:
        card = next_question(choices)
        return {'reply': '', 'card': card, 'queued': []} if card else None

    picked = re.search(r'\[\[(pick|save|skip)_recipe=(\d+)\]\]', message or '')
    if not picked:
        return None
    verb, suggestion_id = picked.group(1), int(picked.group(2))
    row, recipe = load(conn, user_id, suggestion_id)
    if row is None:
        return {'reply': 'I cannot find that recipe any more. Ask me for a few new ideas.',
                'card': None, 'queued': []}
    if verb == 'pick':
        return {'reply': '', 'card': detail_card(suggestion_id, recipe, saved=bool(row['saved_recipe_id'])),
                'queued': []}
    if verb == 'skip':
        return {'reply': 'No problem. Enjoy cooking!', 'card': None, 'queued': []}
    if row['saved_recipe_id']:
        return {'reply': f'{recipe["name"]} is already in your recipe book.', 'card': None, 'queued': []}
    counted = [item for item in recipe['ingredients'] if item['food_id']]
    if not counted:
        return {'reply': 'None of the ingredients matched the food list, so it cannot be saved with '
                         'its numbers. You can add it on the recipe page by hand.',
                'card': None, 'queued': []}
    return {
        'reply': f'Adding {recipe["name"]} to your recipe book. Enjoy cooking!',
        'card': None,
        'queued': [{'type': 'recipe', 'suggestion_id': suggestion_id,
                    'summary': f'Added {recipe["name"]} to your recipe book'}],
    }
