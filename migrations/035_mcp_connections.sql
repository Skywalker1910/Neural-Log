-- Connected apps: Claude and ChatGPT reading and logging over MCP.
--
-- Neural Log is its own OAuth 2.1 authorization server for this. An app never
-- sees a password: it sends the person to Neural Log's own sign-in, the person
-- approves the app on a consent page, and the app gets tokens that speak for
-- that one account and nothing else. See mcp_auth.py and docs/pulse/MCP.md.
--
-- ## Four tables, one idea
--
-- `oauth_clients` are the apps, registered by themselves (RFC 7591), so there
-- is nothing to configure per app. `oauth_codes` are the one-use tickets the
-- consent page hands back. `oauth_grants` are the connections a person sees in
-- Settings and can cut. `oauth_tokens` are the access and refresh tokens, each
-- under one grant.
--
-- ## Nothing secret is stored
--
-- Codes, tokens and client secrets are random and only their SHA-256 is kept,
-- so a copy of the database connects nothing. They are long enough random
-- values that a fast unsalted hash is the right tool, as with session ids.
--
-- ## Why a grant remembers the session_version
--
-- Changing your password signs every browser out (migration 030). It should
-- disconnect every app as well, and comparing the version a grant was made
-- under with the account's current one does that without touching these rows.

CREATE TABLE IF NOT EXISTS oauth_clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id TEXT NOT NULL UNIQUE,
    -- NULL for a public client (PKCE only), which is what Claude and ChatGPT
    -- register as.
    secret_hash TEXT,
    name TEXT NOT NULL,
    -- JSON array. Must match exactly at authorize and token time.
    redirect_uris TEXT NOT NULL,
    -- Who registered it, for the per-address registration limit.
    registered_ip TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oauth_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_hash TEXT NOT NULL UNIQUE,
    client_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    redirect_uri TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    scope TEXT NOT NULL,
    -- The account's session_version when Allow was pressed. A password change
    -- before the code is redeemed makes the code worthless.
    session_version INTEGER NOT NULL DEFAULT 0,
    -- The grant this code became. A second use of the same code revokes it:
    -- someone else has the code, so the connection it made cannot be trusted.
    grant_id INTEGER,
    expires_at TIMESTAMP NOT NULL,
    used_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oauth_grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    -- 'Claude', 'ChatGPT', or a local program's name: judged from the address
    -- this connection's code was actually sent to, never from the name the app
    -- registered under.
    app TEXT NOT NULL DEFAULT 'An app',
    -- 'log:read' or 'log:read log:write'.
    scope TEXT NOT NULL,
    session_version INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_used_at TIMESTAMP,
    revoked_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_oauth_grants_user ON oauth_grants(user_id, revoked_at);

CREATE TABLE IF NOT EXISTS oauth_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_hash TEXT NOT NULL UNIQUE,
    grant_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    -- 'access' or 'refresh'.
    kind TEXT NOT NULL,
    expires_at TIMESTAMP NOT NULL,
    -- Set on a refresh token when it is exchanged. Refresh tokens rotate, and
    -- one presented again after use means it was copied: the grant is revoked.
    used_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_oauth_tokens_grant ON oauth_tokens(grant_id);

-- Which app made a change, so the app can say "via Claude" next to it. NULL is
-- Pulse inside Neural Log.
ALTER TABLE ai_actions ADD COLUMN via TEXT;
