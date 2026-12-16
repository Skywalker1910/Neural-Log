-- What the assistant changed, one row per applied action.
--
-- ai_proposals already keeps the change-set and its result as text. That is
-- enough to read back what happened, and not enough to do anything with it:
-- it cannot say which rows a "Logged 2 items" summary refers to, so it can
-- neither undo them nor notice when the person later corrected them.
--
-- So every applied action gets a row here, and every row it created or
-- changed is linked in ai_action_entities. That link does three jobs:
--   * Undo deletes what was created and restores what was overwritten,
--     using the snapshot in `effect`.
--   * An edit to a linked row, by hand or through the assistant, counts as a
--     correction. The correction rate per action type is the measure of
--     where the assistant guesses wrong, which is what the log is for.
--   * Lists can mark a row as entered through the assistant.
CREATE TABLE IF NOT EXISTS ai_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    proposal_id INTEGER,
    conversation_id INTEGER,
    action_type TEXT NOT NULL,
    summary TEXT,
    -- The action exactly as it was applied, after any edits on the card.
    payload TEXT NOT NULL,
    -- {"created": {table: [ids]}, "before": {table: [row, ...]}}. NULL means
    -- the action cannot be undone (a check-in goes through the scoring path
    -- and awards XP, which is not something to unwind by hand).
    effect TEXT,
    result TEXT,
    -- applied | undone
    status TEXT NOT NULL DEFAULT 'applied',
    corrections INTEGER NOT NULL DEFAULT 0,
    -- manual | assistant: who made the most recent correction.
    last_correction_source TEXT,
    corrected_at TIMESTAMP,
    undone_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX IF NOT EXISTS idx_ai_actions_user ON ai_actions (user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_actions_type ON ai_actions (action_type, created_at);

CREATE TABLE IF NOT EXISTS ai_action_entities (
    action_id INTEGER NOT NULL,
    entity_table TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    PRIMARY KEY (action_id, entity_table, entity_id),
    FOREIGN KEY (action_id) REFERENCES ai_actions (id)
);

CREATE INDEX IF NOT EXISTS idx_ai_action_entities_target
    ON ai_action_entities (entity_table, entity_id);
