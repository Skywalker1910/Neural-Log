-- What Pulse remembers about a person, and a search index over their journal.
--
-- Pulse forgot everything between chats: the usual breakfast, that someone is
-- vegetarian, that they train before work. Each new conversation started from
-- nothing and asked again. Memory here is a table, not a model feature, and
-- every row carries user_id so it is scoped exactly like every other table in
-- the app. There is no shared memory, no embedding space and nothing kept on
-- the provider's side.
--
-- See docs/ASSISTANT.md, "What Pulse remembers".
CREATE TABLE IF NOT EXISTS ai_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    -- preference | routine | fact | goal_context | dislike
    kind TEXT NOT NULL DEFAULT 'fact',
    text TEXT NOT NULL,
    -- said (they told Pulse) | inferred (Pulse noticed) | manual (typed on the
    -- memory page)
    source TEXT NOT NULL DEFAULT 'said',
    -- Where an inferred memory came from: a quote, or the logged days a
    -- pattern was found on. Shown on the memory page so a suggestion can be
    -- judged rather than taken on trust.
    evidence TEXT,
    -- 0-1. Informational; only confirmed memories are ever used.
    confidence REAL,
    -- confirmed (used in conversation) | suggested (waiting for a keep or a
    -- dismiss) | dismissed (kept only so the same suggestion is not made again)
    status TEXT NOT NULL DEFAULT 'confirmed',
    pinned INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    -- What a suggestion is "about", so a dismissed one is never re-proposed:
    -- 'meal:breakfast:food:12' for a pattern, the normalised text otherwise.
    fingerprint TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_used_at TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX IF NOT EXISTS idx_ai_memories_user
    ON ai_memories (user_id, status, archived, pinned);
CREATE INDEX IF NOT EXISTS idx_ai_memories_fingerprint
    ON ai_memories (user_id, fingerprint);

-- Which conversations have already been read for memories, so a conversation
-- is paid for once however many times the sweep passes over it.
CREATE TABLE IF NOT EXISTS ai_memory_scans (
    conversation_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    -- How many suggestions the scan made; 0 for a skipped or empty one.
    proposed INTEGER NOT NULL DEFAULT 0,
    scanned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ai_memory_scans_user ON ai_memory_scans (user_id);

-- "What did I write about stress in October?" is text search, and SQLite's
-- built-in FTS5 answers it with no embeddings and no extra service.
--
-- A content-holding index rather than an external-content one. External
-- content is half the size, but an index that drifts from its table (a row
-- written by a path that skipped a trigger) then fails on delete; at ten
-- people's journals the space is nothing and this one cannot corrupt. The
-- rowid is lifestyle_days.id, and searches still join back to lifestyle_days
-- on id and user_id, so a stale row can never surface someone else's text.
CREATE VIRTUAL TABLE IF NOT EXISTS journal_fts USING fts5(
    journal,
    user_id UNINDEXED,
    date UNINDEXED,
    tokenize = 'porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS journal_fts_insert AFTER INSERT ON lifestyle_days
WHEN TRIM(COALESCE(new.journal, '')) != ''
BEGIN
    INSERT INTO journal_fts (rowid, journal, user_id, date)
    VALUES (new.id, new.journal, new.user_id, new.date);
END;

CREATE TRIGGER IF NOT EXISTS journal_fts_update AFTER UPDATE ON lifestyle_days
BEGIN
    DELETE FROM journal_fts WHERE rowid = old.id;
    INSERT INTO journal_fts (rowid, journal, user_id, date)
    SELECT new.id, new.journal, new.user_id, new.date
    WHERE TRIM(COALESCE(new.journal, '')) != '';
END;

CREATE TRIGGER IF NOT EXISTS journal_fts_delete AFTER DELETE ON lifestyle_days
BEGIN
    DELETE FROM journal_fts WHERE rowid = old.id;
END;

-- Journals written before this migration.
INSERT INTO journal_fts (rowid, journal, user_id, date)
SELECT id, journal, user_id, date FROM lifestyle_days
WHERE TRIM(COALESCE(journal, '')) != ''
  AND id NOT IN (SELECT rowid FROM journal_fts);
