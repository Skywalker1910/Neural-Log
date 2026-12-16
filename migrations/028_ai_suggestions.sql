-- Recipes the assistant suggested, kept until the person picks one.
--
-- A suggestion card offers three recipes, each with ingredients matched to the
-- food catalogue and a method. Picking one, and then adding it to the recipe
-- book, are taps that come back as messages; carrying the whole recipe in
-- those messages would mean trusting the browser to send it back unchanged.
-- So the recipe stays here and the tap carries only its id.
--
-- saved_recipe_id is set when it was added to the recipe book, which is also
-- the measure of how often a suggestion is good enough to keep.
CREATE TABLE IF NOT EXISTS ai_suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'recipe',
    payload TEXT NOT NULL,
    saved_recipe_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX IF NOT EXISTS idx_ai_suggestions_user ON ai_suggestions (user_id, created_at);
