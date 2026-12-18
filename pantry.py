"""The inventory: what a person keeps at home, and the staples it starts with.

The food catalogue answers "what exists". The inventory answers "what do I
have", which is the question both logging and cooking actually start from: an
apple eaten as it is, a pack of noodles from the supermarket, the onions and
toor dal that go into tonight's dish.

This module holds the parts that are not HTTP, so the Nutrition endpoints and
Pulse's tools share one implementation:

- seeding the default staples (data/pantry_defaults.json), at registration and
  on startup for accounts that predate the current list;
- listing, adding, hiding and removing inventory items;
- writing a person's own food, which joins their inventory as it is created.

Every function takes the user id explicitly and scopes every query by it. An
inventory row can only ever point at a library food or one of its owner's own.
"""
import json
from pathlib import Path

DEFAULTS_PATH = Path(__file__).resolve().parent / 'data' / 'pantry_defaults.json'

#: The categories foods carry, in the order the inventory lists them. Kept here
#: rather than in the client so Pulse and the page group things the same way.
CATEGORY_ORDER = ('vegetable', 'fruit', 'dairy', 'grain', 'legume', 'protein',
                  'nut-seed', 'fat', 'condiment', 'beverage', 'sweet', 'prepared')

#: Plenty for a tag, short enough that it stays a tag.
MAX_CUISINE = 30
MAX_NOTE = 200


class PantryError(ValueError):
    """A request the inventory cannot honour, worded for the person."""


def load_defaults(path=None):
    """`(version, [slug, ...])` from the defaults file."""
    data = json.loads(Path(path or DEFAULTS_PATH).read_text(encoding='utf-8'))
    slugs = []
    for group in data.get('staples', {}).values():
        for slug in group:
            if slug not in slugs:
                slugs.append(slug)
    return int(data.get('version') or 1), slugs


def seed_defaults(conn, user_id=None, path=None):
    """Give accounts the staples they have not had yet. Returns rows added.

    With a user id, seeds that account (registration). Without, seeds every
    account whose recorded version is older than the file's (startup). Either
    way it is INSERT OR IGNORE against the (user_id, food_id) unique index, so
    a staple somebody hid stays exactly as they left it. No commit.
    """
    version, slugs = load_defaults(path)
    if not slugs:
        return 0

    if user_id is None:
        pending = [row['id'] for row in conn.execute(
            'SELECT u.id FROM users u LEFT JOIN pantry_seeded s ON s.user_id = u.id '
            'WHERE s.version IS NULL OR s.version < ?', (version,))]
    else:
        pending = [user_id]
    if not pending:
        return 0

    marks = ','.join('?' for _ in slugs)
    food_ids = [row['id'] for row in conn.execute(
        f'SELECT id FROM foods WHERE user_id IS NULL AND archived = 0 AND slug IN ({marks})',
        slugs)]

    added = 0
    for account in pending:
        for food_id in food_ids:
            added += conn.execute(
                'INSERT OR IGNORE INTO pantry_items (user_id, food_id, is_default) VALUES (?, ?, 1)',
                (account, food_id),
            ).rowcount
        conn.execute(
            'INSERT INTO pantry_seeded (user_id, version) VALUES (?, ?) '
            'ON CONFLICT(user_id) DO UPDATE SET version = excluded.version, '
            'seeded_at = CURRENT_TIMESTAMP',
            (account, version),
        )
    return added


# --- reading -------------------------------------------------------------------

def item_payload(row):
    """One inventory row joined to its food, in the shape the API returns."""
    from nutrition_api import _food_row
    food = _food_row(row)
    food['origin'] = 'dish' if row['source'] == 'recipe' else 'inventory'
    return {
        'id': row['pantry_id'],
        'food_id': row['id'],
        'is_default': bool(row['is_default']),
        'hidden': bool(row['hidden']),
        'cuisine': row['cuisine'],
        'note': row['note'],
        'added_at': row['added_at'],
        'food': food,
    }


_SELECT = (
    'SELECT f.*, p.id AS pantry_id, p.is_default, p.hidden, p.cuisine, p.note, p.added_at '
    'FROM pantry_items p JOIN foods f ON f.id = p.food_id '
    'WHERE p.user_id = ? AND (f.user_id IS NULL OR f.user_id = p.user_id) AND f.archived = 0'
)


def list_items(conn, user_id, query=None, category=None, include_hidden=False, limit=500):
    clauses, params = [], [user_id]
    if not include_hidden:
        clauses.append('p.hidden = 0')
    if category:
        clauses.append('f.category = ?')
        params.append(category)
    if query:
        clauses.append('(f.name LIKE ? OR p.cuisine LIKE ? OR p.note LIKE ?)')
        params += [f'%{query}%'] * 3
    where = ''.join(f' AND {clause}' for clause in clauses)
    rows = conn.execute(f'{_SELECT}{where} ORDER BY f.name LIMIT ?', (*params, limit)).fetchall()
    items = [item_payload(row) for row in rows]
    rank = {name: index for index, name in enumerate(CATEGORY_ORDER)}
    items.sort(key=lambda item: (rank.get(item['food']['category'], len(rank)), item['food']['name'].lower()))
    return items


def get_item(conn, user_id, pantry_id):
    row = conn.execute(f'{_SELECT} AND p.id = ?', (user_id, pantry_id)).fetchone()
    return item_payload(row) if row else None


def inventory_food_ids(conn, user_id):
    """Food ids in this person's visible inventory, for ranking searches."""
    return {row['food_id'] for row in conn.execute(
        'SELECT food_id FROM pantry_items WHERE user_id = ? AND hidden = 0', (user_id,))}


# --- writing ---------------------------------------------------------------------

def _clean_text(value, limit):
    if value is None:
        return None
    if not isinstance(value, str):
        raise PantryError('Cuisine and note are text.')
    value = value.strip()
    if len(value) > limit:
        raise PantryError(f'Keep that to {limit} characters.')
    return value or None


def add_item(conn, user_id, food_id, cuisine=None, note=None):
    """Put a food in the inventory. Returns `(pantry_id, created, before)`.

    `before` is the row as it was when the food was already there (hidden, or
    with another tag), so an undo can put it back. A food that is neither in the
    library nor the person's own is refused. No commit.
    """
    food = conn.execute(
        'SELECT id FROM foods WHERE id = ? AND (user_id IS NULL OR user_id = ?) AND archived = 0',
        (food_id, user_id),
    ).fetchone()
    if food is None:
        raise PantryError('No such food.')
    cuisine = _clean_text(cuisine, MAX_CUISINE)
    note = _clean_text(note, MAX_NOTE)

    existing = conn.execute('SELECT * FROM pantry_items WHERE user_id = ? AND food_id = ?',
                            (user_id, food_id)).fetchone()
    if existing is not None:
        before = dict(existing)
        conn.execute(
            'UPDATE pantry_items SET hidden = 0, cuisine = COALESCE(?, cuisine), '
            'note = COALESCE(?, note) WHERE id = ?',
            (cuisine, note, existing['id']),
        )
        return existing['id'], False, before

    cursor = conn.execute(
        'INSERT INTO pantry_items (user_id, food_id, is_default, cuisine, note) VALUES (?, ?, 0, ?, ?)',
        (user_id, food_id, cuisine, note),
    )
    return cursor.lastrowid, True, None


def update_item(conn, user_id, pantry_id, changes):
    """Hide, unhide, retag. Returns the row as it was, or None if not theirs."""
    row = conn.execute('SELECT * FROM pantry_items WHERE id = ? AND user_id = ?',
                       (pantry_id, user_id)).fetchone()
    if row is None:
        return None
    hidden = row['hidden']
    if 'hidden' in changes:
        hidden = 1 if changes['hidden'] else 0
    cuisine = _clean_text(changes['cuisine'], MAX_CUISINE) if 'cuisine' in changes else row['cuisine']
    note = _clean_text(changes['note'], MAX_NOTE) if 'note' in changes else row['note']
    conn.execute('UPDATE pantry_items SET hidden = ?, cuisine = ?, note = ? WHERE id = ?',
                 (hidden, cuisine, note, pantry_id))
    return dict(row)


def remove_item(conn, user_id, pantry_id):
    """Take something the person added out of the inventory.

    A staple is refused: it can be hidden and brought back, never removed (see
    migrations/034_pantry.sql). Removing your own custom food archives the food
    as well, the way a deleted dish is archived, so meals already logged with it
    keep their numbers. A library food simply leaves the inventory.
    """
    row = conn.execute(
        'SELECT p.*, f.user_id AS owner, f.source FROM pantry_items p '
        'JOIN foods f ON f.id = p.food_id WHERE p.id = ? AND p.user_id = ?',
        (pantry_id, user_id),
    ).fetchone()
    if row is None:
        return None
    if row['is_default']:
        raise PantryError('A starter item can be hidden, not removed, so it can come back.')
    conn.execute('DELETE FROM pantry_items WHERE id = ?', (pantry_id,))
    if row['owner'] == user_id and row['source'] == 'custom':
        conn.execute('UPDATE foods SET archived = 1 WHERE id = ? AND user_id = ?',
                     (row['food_id'], user_id))
    return row


# --- a person's own food ------------------------------------------------------------

FOOD_CATEGORIES = frozenset(CATEGORY_ORDER)


def _slugify(name, prefix=''):
    cleaned = ''.join(c.lower() if c.isalnum() else '-' for c in (name or '').strip())
    while '--' in cleaned:
        cleaned = cleaned.replace('--', '-')
    return f'{prefix}{cleaned.strip("-") or "item"}'


def _number(data, key, required=False, upper=None):
    raw = data.get(key)
    if raw is None or raw == '':
        if required:
            raise PantryError(f'{key} is required')
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError) as error:
        raise PantryError(f'{key} must be a number') from error
    if value < 0 or (upper is not None and value > upper):
        raise PantryError(f'{key} is out of range')
    return value


def clean_food(data):
    """Validate one of a person's own foods. Returns the values to store.

    The same rules for the Nutrition page, the label scanner and Pulse: macros
    per 100 g within physical limits (nothing has more than 900 kcal or 100 g of
    a macro per 100 g), a known category, and a plausible serving weight.
    """
    name = (data.get('name') or '').strip()
    if not name:
        raise PantryError('name and kcal_per_100g are required')
    if len(name) > 120:
        raise PantryError('Keep the name to 120 characters.')
    kcal = _number(data, 'kcal_per_100g', required=True, upper=900)
    macros = {key: _number(data, key, upper=100) or 0.0
              for key in ('protein_per_100g', 'carbs_per_100g', 'fat_per_100g', 'fibre_per_100g')}
    serving_grams = _number(data, 'serving_grams', upper=5000)
    category = data.get('category') or 'prepared'
    if category not in FOOD_CATEGORIES:
        category = 'prepared'
    serving_name = data.get('serving_name')
    serving_name = serving_name.strip()[:60] if isinstance(serving_name, str) and serving_name.strip() else None
    return {
        'name': name, 'category': category, 'kcal_per_100g': kcal, **macros,
        'serving_name': serving_name, 'serving_grams': serving_grams,
        # A scanned drink has to read in millilitres or every portion the person
        # enters is off by whatever they mentally converted.
        'unit': 'ml' if data.get('unit') == 'ml' else 'g',
        'is_countable': 1 if data.get('is_countable') and serving_grams else 0,
    }


def create_custom_food(conn, user_id, data):
    """Write one of the person's own foods. Returns its id. No commit."""
    food = clean_food(data)
    slug = _slugify(food['name'], 'custom-')
    existing = {r['slug'] for r in conn.execute('SELECT slug FROM foods WHERE user_id = ?', (user_id,))}
    candidate, suffix = slug, 2
    while candidate in existing:
        candidate, suffix = f'{slug}-{suffix}', suffix + 1

    cursor = conn.execute(
        "INSERT INTO foods (user_id, slug, source, name, category, kcal_per_100g, "
        'protein_per_100g, carbs_per_100g, fat_per_100g, fibre_per_100g, '
        'serving_name, serving_grams, unit, is_countable) '
        "VALUES (?, ?, 'custom', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, candidate, food['name'], food['category'], food['kcal_per_100g'],
         food['protein_per_100g'], food['carbs_per_100g'], food['fat_per_100g'],
         food['fibre_per_100g'], food['serving_name'], food['serving_grams'],
         food['unit'], food['is_countable']),
    )
    return cursor.lastrowid
