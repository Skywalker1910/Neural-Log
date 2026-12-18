-- One row per Pulse turn: what it ran on, what it did, how long it took and
-- what it cost.
--
-- ai_usage already records every model request, and that answers "what did
-- this month cost". It cannot answer "why was that turn slow" or "do simple
-- logs really run on the cheap model", because a turn is several requests and
-- nothing groups them. This table is the grouping, plus the things only the
-- turn knows: the route the router chose and why, the tools in the order they
-- ran, and how the turn ended.
--
-- It deliberately holds no content. Tool names, timings and counts, never the
-- message, the arguments or the reply - those stay in ai_messages, which goes
-- with the account. Like ai_usage, this is an operational ledger.
CREATE TABLE IF NOT EXISTS ai_traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    conversation_id INTEGER,
    -- 'general' or 'today', matching ai_usage.feature for the same turn.
    feature TEXT NOT NULL,
    -- luna | terra | sol: the tier the turn finished on.
    tier TEXT,
    -- Every distinct model the turn used, in first-use order, comma separated.
    models TEXT,
    -- Why: "rule:simple_log", "classify:complex+escalated:tool_error".
    route_reason TEXT,
    -- What was attached up front instead of costing a round trip ("get_day").
    prefetched TEXT,
    -- JSON: [{"name", "ms", "ok", "writes"}] in the order they ran.
    tool_calls TEXT NOT NULL DEFAULT '[]',
    -- JSON: [{"model", "ms", "input", "output", "cached", "cost", "ok"}].
    model_calls TEXT NOT NULL DEFAULT '[]',
    calls INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cached_input_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    -- Time to the first streamed character, when the reply streamed.
    first_text_ms INTEGER,
    -- reply | card | queued | max_steps | error:provider | budget | ...
    outcome TEXT NOT NULL,
    -- Thumbs on the reply: 1 up, -1 down, NULL not rated.
    feedback INTEGER,
    feedback_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ai_traces_time ON ai_traces (created_at);
CREATE INDEX IF NOT EXISTS idx_ai_traces_user ON ai_traces (user_id, created_at);
