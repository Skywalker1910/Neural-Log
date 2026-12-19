# Connected apps: Neural Log in Claude and ChatGPT

Pulse lives inside Neural Log. But plenty of people already spend their day in
Claude or ChatGPT, and "log my oats and 40 minutes of reading" should work there
too, without opening another app. The tools Pulse uses already check ownership,
respect the 7-day lock and record every change with an Undo. So this feature
adds no new logic. It makes those tools reachable over the
[Model Context Protocol](https://modelcontextprotocol.io), behind a sign-in that
only the account's owner can complete.

Neural Log is invite-only, and connecting an app doesn't change that: an app can
only act for someone who already has an account and signs in with their own
password.

## Connecting

The connector address is `https://<your Neural Log>/mcp`. **Settings → Connected
apps** shows it with a Copy button.

- **Claude** (any plan, including Free, which allows one custom connector):
  Settings → Connectors → Add custom connector, then paste the address.
- **ChatGPT**: custom MCP servers are added by an admin of a Business or
  Enterprise/Edu workspace, on the web. Individual Plus and Pro accounts can't
  add one themselves.
- **A program on your own computer** (for example MCP Inspector) can connect
  through a loopback address, `http://localhost:<port>/...`.

Either way, the app opens Neural Log in your browser. You sign in if you
aren't already, and you see a consent page naming the app, the account and what
it may do: read, and (ticked by default, untick it for read-only) log and edit.
Nothing is shared until you press **Allow**.

## What an app can do

Every Pulse tool except the ones that draw cards inside Neural Log's own chat
(`present_*`, `start_*`, `get_plan_frame`): 34 tools, plus `undo_change`.

| Reads (`log:read`) | Writes (`log:write`) |
|---|---|
| A day, check-in questions and plan, foods, exercises, the inventory | Meals, sleep, water/steps/mood, study sessions, workouts, the check-in |
| Goals and tasks, study plans, recent changes | Tasks (add, tick off), goal progress, habits, routines, targets |
| Trends, period comparisons, correlations, personal bests | Inventory items, dishes, memories (remember, forget) |
| Memories and journal search | Edits and deletions of logged items; `undo_change` |

**Writes apply immediately.** Pulse holds a deletion until you tap. Here the
calling app does the holding: Claude and ChatGPT ask you before running any tool
not marked read-only, so a second confirmation would only ask twice. Every change
is recorded in `ai_actions` with `via` set to the app. It shows under **Recent
changes from apps** in Settings with an Undo button, and the app itself can call
`undo_change`.

**Nothing here calls OpenAI.** The connected app's own model does the thinking,
paid for by its subscription. Plate photos, label scans and weekly reviews stay
in Neural Log.

## How it's built

```mermaid
flowchart LR
    subgraph app["Claude or ChatGPT"]
        client["MCP client"]
        browser["Your browser"]
    end

    subgraph nl["Neural Log (one Flask app)"]
        subgraph oauth["Sign-in for apps [mcp_auth.py]"]
            meta["Discovery<br/>[/.well-known/oauth-*]"]
            reg["App registration<br/>[/oauth/register]"]
            authz["Consent<br/>[/oauth/authorize]<br/>[templates/oauth_consent.html]"]
            tok["Tokens<br/>[/oauth/token, /oauth/revoke]"]
        end
        login["Sign-in page<br/>[/login, templates/login.html]"]
        mcp["MCP endpoint<br/>[mcp_server.py: POST /mcp]"]
        registry["Pulse tool registry<br/>[assistant/tools.py]"]
        apply["Apply, read back, action log<br/>[assistant/store.py, actions.py]"]
        settings["Settings, Connected apps<br/>[/api/connections]"]
    end

    db[("SQLite<br/>oauth_clients, oauth_codes,<br/>oauth_grants, oauth_tokens,<br/>ai_actions.via")]

    client -->|"1 discover"| meta
    client -->|"2 register"| reg
    browser -->|"3 sign in"| login
    login -->|"back to"| authz
    browser -->|"4 Allow"| authz
    client -->|"5 code + PKCE"| tok
    client -->|"6 Bearer token"| mcp
    mcp --> registry --> apply
    oauth --> db
    mcp --> db
    apply --> db
    settings --> db
```

### The sign-in, step by step

```mermaid
sequenceDiagram
    participant C as Claude / ChatGPT
    participant B as Your browser
    participant N as Neural Log

    C->>N: POST /mcp (no token)
    N-->>C: 401, WWW-Authenticate: resource_metadata=...
    C->>N: GET /.well-known/oauth-protected-resource/mcp
    C->>N: GET /.well-known/oauth-authorization-server
    C->>N: POST /oauth/register (redirect_uris on claude.ai / chatgpt.com)
    N-->>C: client_id
    C->>B: open /oauth/authorize?...code_challenge (S256)
    B->>N: GET /oauth/authorize
    alt not signed in
        N-->>B: 302 /login?next=/oauth/authorize...
        B->>N: sign in (password, lockout, invite-only accounts)
        N-->>B: back to /oauth/authorize
    end
    N-->>B: consent page: app, account, read / log
    B->>N: POST Allow (CSRF token, account id)
    N-->>B: 302 to the app's registered address with a one-use code
    B->>C: code
    C->>N: POST /oauth/token (code + code_verifier)
    N-->>C: access token (1 h) + refresh token (60 d, rotating)
    C->>N: POST /mcp tools/call (Bearer)
    N-->>C: result, for this one account
```

### The MCP endpoint

`POST /mcp` speaks JSON-RPC as MCP's Streamable HTTP transport in its stateless
form. Each request gets one JSON response, and there is no session or server
stream (`GET /mcp` answers 405). That suits two gunicorn workers with no shared
memory. It handles `initialize` (protocol versions 2025-11-25, 2025-06-18 and
2025-03-26), `ping`, `tools/list` and `tools/call`, and answers empty lists for
resources and prompts.

- **Tool translation:** the registry's schemas are OpenAI-strict, with every key
  required and optional keys nullable. Over MCP only the non-nullable keys stay
  required, and missing ones are filled in as null before the handler runs.
- **Descriptions:** sentences about Neural Log's own cards are removed, and
  "Queue …" becomes "Log …", because the change is saved when the call succeeds.
- **Annotations:** each tool has a title ("Log a meal") and annotations:
  `readOnlyHint` for reads, and `destructiveHint` for edits, deletions, targets,
  the check-in and `forget`. Claude and ChatGPT decide when to ask you based on
  these.
- **Today:** taken from the time zone in your Pulse notes settings, so "today"
  over MCP is your date, not the server's UTC date. The model is also told to pass
  explicit dates.
- **Rate limit:** 120 tool calls a minute per connection, per worker.
- **Origin check:** a request with an `Origin` header from another site is
  refused (MCP's guard against DNS rebinding). Claude and ChatGPT call from their
  servers and send none.

## The safety model

**An app gets one account, only after its owner signs in and presses Allow.**

| Rule | Where |
|---|---|
| Codes are only ever sent to an `https` address on exactly `claude.ai`, `claude.com`, `chatgpt.com` or `platform.openai.com` (no subdomains, so an open redirect elsewhere on those domains can't collect codes), or to a loopback address. Addresses with backslashes, percent-escapes, whitespace or user info are refused before parsing, because Python and browsers read them differently. Registration refuses anything else, so a look-alike app named "Claude" can't receive a code. | `redirect_uri_allowed` |
| The consent page names the app by the one address this code goes to, not by the name it registered with or by another address it also registered. | `app_label` |
| Authorize checks the client and the exact registered redirect before anything else. Errors before that point show a page and are never redirected. | `authorize` |
| PKCE S256 is required. Codes last 10 minutes and work once; a replayed code revokes the connection it made. A code also carries the `session_version` it was approved under, so a password change before it is redeemed makes it worthless. | `authorize`, `token` |
| The consent form needs the CSRF token, carries the signed-in account id, and the page can't be framed. | `oauth_consent.html`, CSP |
| `/login?next=` only ever returns to `/oauth/authorize?…`, so sign-in can't be used as an open redirect. | `app.safe_next` |
| Codes, tokens and client secrets are stored only as SHA-256 hashes. | migration 035 |
| Access tokens last 1 hour. Refresh tokens rotate, and a used one presented again revokes the connection. Within 30 seconds it is refused without revoking, since that is a client retrying. | `token` |
| Every call re-checks that the account is active and that the grant was made under the account's current `session_version`. Changing your password or deleting the account disconnects every app. Suspension revokes every connection outright, so reactivating doesn't bring them back. | `principal`, `revoke_all` |
| Read-only connections can't write, including `undo_change`. | `call_tool` |
| Tools take the user id from the token, never from arguments, and the registry's ownership checks apply to every id passed in. | `assistant/tools.py` |
| The token endpoints and `/mcp` never read the session cookie, so they are exempt from CSRF and set no cookies. | `security.COOKIELESS_PATHS` |
| Registration is limited to 20 new apps an hour per address, with a site-wide ceiling far above real use. Apps that never connected anyone are pruned after a day, so nobody can use up registration for everyone else. | `register_client` |

**Prompt injection.** A connected app's model also reads content from elsewhere,
such as web pages and documents. Such content could ask it to log or delete
things. Two things limit this. The app asks you before each write, unless you
have told it not to. And every write here is undoable and can't reach days
older than a week.

## Data

Migration 035 adds four tables and one column. See
[DATA-MODEL.md](../architecture/DATA-MODEL.md).

| Table | Holds |
|---|---|
| `oauth_clients` | Apps, self-registered: `client_id`, hashed secret (if any), name, redirect URIs |
| `oauth_codes` | One-use codes: hash, client, user, redirect, PKCE challenge, scope, expiry, use |
| `oauth_grants` | Connections: user, client, scope, the `session_version` it was made under, last used, revoked |
| `oauth_tokens` | Access and refresh tokens: hash, grant, kind, expiry, use |
| `ai_actions.via` | Which app made a change; NULL for Pulse |

Deleting an account removes its grants, tokens and codes.

## Endpoints

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /.well-known/oauth-protected-resource[/mcp]` | none | RFC 9728: where to sign in for `/mcp` |
| `GET /.well-known/oauth-authorization-server` | none | RFC 8414: endpoints, PKCE, scopes |
| `POST /oauth/register` | none | RFC 7591 dynamic registration |
| `GET, POST /oauth/authorize` | session | Sign-in hand-off and consent |
| `POST /oauth/token` | client | Code and refresh exchanges |
| `POST /oauth/revoke` | client | RFC 7009 |
| `POST /mcp` | Bearer | JSON-RPC: initialize, tools/list, tools/call, ping |
| `GET /api/connections` | session | Settings: connections, recent app changes, the connector address |
| `DELETE /api/connections/<id>` | session | Disconnect one app |

## Configuration

No settings are required beyond what the deployment already has. Two
environment variables:

- `PUBLIC_URL` pins the site's address, used in metadata, the resource check,
  the Origin check and the `WWW-Authenticate` header. `docker-compose.yml` sets it
  from `NEURAL_LOG_DOMAIN`, so production never takes it from a Host header.
- `MCP_REDIRECT_HOSTS`, comma-separated, adds domains an app may receive codes
  on. Only add a client you trust, because codes go there.

## Testing

`tests/test_mcp.py` covers:
- discovery and registration rules, including the redirect-address tricks;
- sign-in first, with the return to consent;
- PKCE, code replay, refresh rotation and reuse;
- that tokens are stored hashed;
- password change (before and after the code is redeemed), suspension and disconnect;
- the per-address registration limit, and the consent page naming the address in use;
- read-only scope and the lock;
- that one user can't reach another;
- the rate limit, and account deletion;
- logging a meal, answering the check-in, and Undo.

None of it calls an outside service.
