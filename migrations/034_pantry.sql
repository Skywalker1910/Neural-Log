-- The inventory: the foods a person keeps at home.
--
-- The food list was one undifferentiated catalogue: 250 shipped foods, anything
-- you added, and every dish you cooked, all side by side. Nothing said which of
-- those you actually buy. So the picker opened on "Almond Butter" for someone
-- who has never bought it, and a dish looked like any other food.
--
-- `pantry_items` is that missing fact, and nothing more. It points at a `foods`
-- row; the food itself (its macros, its serving size) stays where it was, so
-- logging an inventory item, a library food and a dish is still the same insert
-- into food_entries and nothing downstream changes.
--
-- ## Defaults are hidden, never deleted
--
-- Every account starts with about sixty staples (onions, milk, rice, dal...).
-- A staple you never use can be hidden, which keeps the row and sets `hidden`.
-- Deleting it would make it indistinguishable from "never seeded", and the next
-- start would seed it straight back. Hidden is a decision the seeder respects.
--
-- ## Why the staples are not inserted here
--
-- The list lives in data/pantry_defaults.json, read by pantry.py. A migration
-- runs before the food library is synced on startup, so a staple that is new to
-- the library in the same release would not exist yet when this file runs. The
-- seeder runs after the sync instead: for every account on the first start
-- after this migration, and at registration for new ones. `pantry_seeded`
-- records which version of the list an account has had, so a later, longer list
-- reaches existing accounts without re-adding what they hid.

CREATE TABLE IF NOT EXISTS pantry_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    food_id INTEGER NOT NULL,
    -- Seeded staple (1) or something the person added (0). Only the second
    -- kind can be removed outright.
    is_default INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    -- Free text, mostly for cooking items: "indian", "japanese", "italian".
    cuisine TEXT,
    note TEXT,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (food_id) REFERENCES foods (id)
);

-- One row per food per person: adding something already there un-hides it.
CREATE UNIQUE INDEX IF NOT EXISTS idx_pantry_user_food ON pantry_items (user_id, food_id);
CREATE INDEX IF NOT EXISTS idx_pantry_user_hidden ON pantry_items (user_id, hidden);

CREATE TABLE IF NOT EXISTS pantry_seeded (
    user_id INTEGER PRIMARY KEY,
    version INTEGER NOT NULL,
    seeded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- A dish's cuisine, for the same reason an inventory item has one: "my Indian
-- dishes" is how people look for what to cook.
ALTER TABLE recipes ADD COLUMN cuisine TEXT;
