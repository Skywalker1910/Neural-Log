# Security architecture

Neural Log holds the most personal record most people keep: what they ate, how
they slept, how they felt, what they studied, and a chat history with an
assistant that can write to all of it. It runs on a public domain for a handful
of friends, and the repository is public too. So the design question is not
"is there a login page" but "where does trust change hands, and what is checked
at each of those points".

This folder answers that question at three depths:

| Document | What it is for |
|---|---|
| **README.md** (this page) | The shape of the system: trust boundaries, what a write passes through, and where each control lives in the code |
| [SECURITY.md](SECURITY.md) | Each control in turn, the reasoning behind it, and what is still not done |
| [SECURITY_REVIEW.md](SECURITY_REVIEW.md) | The December 2026 review and penetration test, finding by finding |

## Trust boundaries

Four parties, and only one of them is fully trusted. The browser is the
person's, and anything it sends can be forged. Caddy is ours, but it only
terminates TLS and forwards. Flask is where every decision is made. SQLite sits
behind Flask and is never reachable from outside the instance. The OpenAI API is
a third party: it sees what Pulse sends it, and nothing it returns is trusted
to be safe or correct.

```mermaid
flowchart LR
    subgraph Device["Untrusted: the person's device"]
        SPA["React SPA<br/>[frontend/src/api/client.ts]"]
        Cookies["Cookies<br/>session: HttpOnly, signed<br/>csrf_token: readable by JS"]
        SPA --- Cookies
    end

    subgraph Instance["AWS Lightsail instance (Docker Compose)"]
        subgraph Edge["Edge: TLS only"]
            Caddy["Caddy<br/>[Caddyfile]<br/>TLS, HSTS, X-Forwarded-For"]
        end
        subgraph App["Trusted: every decision is made here"]
            Security["Session, CSRF, lockout, headers<br/>[security.py]"]
            Auth["login_required / admin_required<br/>session_version check<br/>[app.py]"]
            Owns["Ownership on every id<br/>[api_support.py]"]
            Locks["7-day edit lock<br/>[locks.py]"]
            Pulse["Pulse: proposals, appliers, budgets<br/>[assistant/store.py]<br/>[assistant/tools.py]<br/>[assistant/usage.py]"]
        end
        subgraph Data["Never exposed outside the instance"]
            DB[("SQLite<br/>[neural_log.db]")]
        end
    end

    subgraph External["External: third party, output untrusted"]
        OpenAI["OpenAI API<br/>store=False"]
    end

    SPA -- "HTTPS + X-CSRF-Token header" --> Caddy
    Caddy -- "HTTP on the compose network" --> Security
    Security --> Auth --> Owns --> Locks --> DB
    Auth --> Pulse
    Pulse -- "within per-account budget" --> OpenAI
    OpenAI -- "tool calls, validated before use" --> Pulse
    Pulse -- "same ownership and lock checks" --> DB
```

What crosses each line, and what the receiving side assumes:

- **Browser to Caddy.** HTTPS only; Caddy redirects port 80 and sets HSTS. The
  browser holds two cookies: the signed session cookie, which JavaScript cannot
  read, and the CSRF token, which it must read.
- **Caddy to Flask.** Plain HTTP on the compose network, which never leaves the
  instance. Caddy writes `X-Forwarded-For` and `X-Forwarded-Proto`, and
  `ProxyFix` in `security.py` trusts exactly one hop, so a client cannot forge
  the address the login limiter counts.
- **Flask to SQLite.** Every value is bound as a parameter. Where SQL is built
  with an f-string, it interpolates a table or column name from a server-side
  constant, never request text.
- **Flask to OpenAI.** Requests go out with `store=False`, inside a per-account
  budget. What comes back is a set of tool calls, and each one is validated as
  if a stranger had typed it.

## An authenticated write, end to end

Every state-changing request passes the same four gates. CSRF is checked in a
`before_request` hook, before any route code runs; the session is checked by
the route's decorator, before any row is looked up; then the route checks that
every id it was given is the caller's, and that the date it touches is still
inside the edit window. Individual routes differ in their status codes, but not
in which checks they make.

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser [frontend/src/api/client.ts]
    participant C as Caddy [Caddyfile]
    participant S as CSRF hook [security.py]
    participant A as login_required [app.py]
    participant R as Route [e.g. nutrition_api.py]
    participant O as owns() [api_support.py]
    participant L as Lock [locks.py]
    participant D as SQLite

    B->>C: PUT /api/... with session cookie, csrf_token cookie, X-CSRF-Token header
    C->>S: forward over the compose network
    alt header missing or does not match the cookie
        S-->>B: 403 csrf_failed
    end
    S->>A: CSRF ok
    A->>D: SELECT is_active, session_version FROM users
    alt no session, account suspended, or session_version changed
        A-->>B: session cleared, redirect to sign-in
    end
    A->>R: request runs as session user_id
    R->>O: owns(table, id, user_id) for every id in the body
    alt id belongs to another account
        O-->>B: refused (4xx), nothing about the row revealed
    end
    R->>L: is the entry's date (the stored row's date for edits) within 7 days?
    alt older than the edit window
        L-->>B: 423 locked
    end
    R->>D: write, scoped by user_id, values bound
    D-->>R: ok
    R-->>B: 200 JSON, plus security headers
```

## The controls, and where they live

### Sessions and `session_version`

A session is a Flask cookie signed with `SECRET_KEY`. It is `HttpOnly`,
`SameSite=Lax`, `Secure` in production, and lasts 30 days. Production refuses
to boot without a real `SECRET_KEY` (`security.resolve_secret_key`), because a
published key would let anyone mint a cookie for any account.

A signed cookie has no server-side list to delete from, so revocation works by
version instead. Each cookie carries the `users.session_version` it was issued
under (migration 030), and `login_required` and `admin_required` in `app.py`
compare it on every request, in the same query that already loads the user. A
password change bumps the number and keeps the current session, so every other
device is signed out. An admin password reset bumps it too. A suspended account
fails the same check. Cookies from before the migration carry no version and
read as 0, the column default, so the upgrade signed nobody out.

### CSRF: a cookie and a header

Two layers. `SameSite=Lax` on the session cookie stops the browser attaching it
to a cross-site POST. Behind that, a double-submit token: the server sets a
`csrf_token` cookie, and every non-GET request must echo it in an
`X-CSRF-Token` header (`security.init_csrf`). Another origin can make the
browser send our cookies but cannot read them, so a matching header proves the
request came from a page on this origin. The comparison is constant-time, and
the check runs in every environment, so the whole test suite passes through it.

### Login lockout

Ten failures per username and thirty per source address in a sliding
fifteen-minute window (`security.login_retry_after`). The limit is checked
before the password, and the counters live in the `login_attempts` table rather
than in process memory, so two gunicorn workers cannot each allow the full
quota. A successful sign-in clears only that username's failures. An unknown
username is hashed against a dummy, so response time does not reveal whether an
account exists.

### Usernames and registration

A username is the one piece of one person's text shown to other accounts, so it
must match `^[A-Za-z0-9_-]{2,32}$` (`security.username_problem`). No renderer
has to be trusted to escape it. Passwords need at least six characters.
Registration is invite-only by default in production; a single-use invite code
is claimed in the same transaction as the new account, so two sign-ups racing on
one code cannot both succeed. No registration creates an admin: admins live in
the separate [admin center](../admin/ADMIN-CENTER.md).

### Ownership on every id

Every row a person can touch carries a `user_id`, and every lookup is scoped by
it. Where a request names another row by id (a topic for a study session, a goal
for a task, a food in a recipe, a routine for a workout), the route checks it
with `api_support.owns(conn, table, row_id, user_id)`. A missing optional id is
fine; an id that belongs to someone else is refused. The table name is always a
literal from the calling code. Foods are the one shared case: a food id must be
a library food or the person's own.

### Pulse: the model proposes, the code decides

Pulse is the part of the app where text from a third party turns into writes,
so it has the most layers. The principle is that nothing the model says is
trusted, and nothing the browser sends back about a proposal is trusted either.

- **Write tools do not write.** They validate their arguments, normalise them
  into an action and queue it as a proposal in `ai_proposals`
  (`assistant/tools.py`). Ordinary logs then apply straight away with Undo;
  deletions wait for a tap.
- **An edited proposal is reconciled against what was proposed.** The person
  can correct a card's numbers before saving, and that corrected copy comes from
  the browser. `store._reconcile` accepts it only if it has the same number of
  actions, of the same types, in the same order. Values are editable; shape is
  not. An edit is a correction to a number, not a new instruction.
- **Appliers re-validate at apply time.** Because every value in the edited
  copy is the person's to write, `tools.apply_action` checks it all again:
  food and exercise ids must be the library's or the person's own, and every
  dated action must carry a real `YYYY-MM-DD` date.
- **The 7-day lock holds.** Edits and deletions are checked against the stored
  row's own date, not the date on the card, so blanking or changing the date
  cannot skip the lock (`locks.ensure_editable`). Undo is held to the same lock.
- **Model numbers are not trusted for nutrition.** For a nutrition label, the
  model transcribes the printed values and which column they came from; the
  per-100 g arithmetic is done in code (`assistant/label.py`). For a plate photo,
  the model names items and estimates portions, but a matched item's nutrition
  always comes from its food row (`assistant/meal_photo.py`). A model estimate is
  used only for a food the app has never seen, and it is marked as estimated.
- **Photos are never stored.** A label or plate photo lives in memory for one
  request, is sent to the provider with `store=False`, and is never written to
  disk or the database. Every model call in `assistant/` sets `store=False`.
- **Per-account AI budgets.** Before every model call, `usage.check_budget`
  compares the account's recorded spend against a daily and a monthly cap, and
  `usage.rate_limited` against a per-minute limit. The defaults are set in
  `assistant/config.py` and can be changed by environment variable. When a cap
  is reached Pulse says so and the rest of the app keeps working. A single turn
  is also capped at a fixed number of model calls.
- **What the model can see.** Every read tool is scoped to the caller's rows
  and the shipped libraries, so no other account's text can reach the model.
  Pulse's memory is per account and visible in Settings, Memory, where it can be
  edited or wiped.

### Security headers

The app sets its own headers rather than relying on Caddy
(`security.init_security_headers`): `X-Frame-Options: DENY`,
`X-Content-Type-Options: nosniff`, `Referrer-Policy:
strict-origin-when-cross-origin`, and a narrow Content-Security-Policy
(`frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action
'self'`). Caddy adds HSTS in production. Request bodies are capped at 8 MB.
Unhandled errors return a fixed JSON message, with the traceback in the log.

### Account deletion

People delete their own accounts (Settings, `POST /api/account/delete` in
`account_api.py`), and the request is deliberately not the deletion. It needs
the current password, checked against the same per-username lockout as sign-in
so it cannot be used to guess one, and the username typed out. The last active
admin cannot delete themselves.

A request marks the account (`deletion_requested_at`, `purge_after`, migration
036), sets `is_active = 0`, bumps `session_version` so every browser is signed
out, and revokes every connected app with `mcp_auth.revoke_all`. Nothing is
copied and nothing is removed: the rows in place are the 30-day recovery
snapshot. Because the account is inactive, the leaderboard, the weekly letters,
Pulse notes and connected apps all skip it.

**Pending deletion is not suspension.** Both have `is_active = 0`; only an
account with `deletion_requested_at` set is pending deletion. During the 30
days, signing in with the right password gives a *recovery* cookie
(`recovery_user_id`, never `user_id`), so `login_required` still refuses every
page and endpoint. It opens only `/account/recovery` (restore, download, sign
out), its restore button, and the data export. An admin-suspended account gets
the ordinary refusal, whatever the password, and an admin's Restore only acts
on pending deletions. Restoring re-activates the account; connected apps stay
disconnected.

**The purge.** A thread in each Gunicorn worker (started in `post_fork`, like
the weekly reviews) checks hourly and takes the `account_purge` lease in
`job_leases`, so one worker does the work. Every account whose `purge_after` has
passed, still inactive and still pending, is deleted by `app.purge_account`,
the same function the admin's delete button calls. Each account is its own
transaction, and the condition is re-checked inside it, so an account restored
a moment earlier is never purged.

**What deletion removes.** `account_data.py` reads the schema: every table with
a `user_id` column, plus the child tables listed in `CHILD_TABLES` (a workout's
sets, a conversation's messages). A test fails if a table is in none of those
groups and not listed in `SHARED_TABLES`, so a new table is a decision rather
than a leak. Foreign keys are not enforced on these connections, so every table
is deleted explicitly. `ai_usage` (the spend ledger) is kept and `ai_traces` is
anonymised, since neither holds content. Leftover per-user files under
`artifacts/` from older installs go too.

### Download my data

`GET /api/account/export` returns a ZIP of everything the account owns, built by
`data_export.py` from the same table list deletion uses: `report.html` (an
offline, self-contained report with inline CSS and JS, a CSP meta tag, and no
external URLs), `report.pdf` (fpdf2 with built-in fonts; text outside Latin-1 is
folded or replaced so no character can fail an export), `data.json`, one CSV per
table, and `README.txt`.

- **Never exported:** any column that looks like a credential (`*_hash`,
  `secret`, `token`, `session_version`, `code_challenge`) and push endpoints and
  keys, the `oauth_tokens` and `oauth_codes` tables, and the shared food and
  exercise catalogues. Only the person's own custom foods and exercises are
  included.
- **Who can export:** a signed-in session, or a recovery cookie during the 30
  days.
- **Rate limit:** once every three minutes per account (`users.last_export_at`,
  claimed with one conditional UPDATE). A failed build gives the slot back.
- **Where it is built:** in a `SpooledTemporaryFile`, in memory up to 16 MB and
  then in the OS temp directory. Never under `/app`.
- **Inside the report:** user text sits in a `<script type="application/json">`
  with `<`, `>` and `&` escaped, and is only ever written with `textContent`.

### Connected apps

Claude and ChatGPT reach the app through `/mcp` with OAuth bearer tokens rather
than the session cookie. Neural Log is the authorization server
(`mcp_auth.py`). A token is issued only after the account's owner signs in
through the normal sign-in, with its lockout, and presses Allow on a consent
page that needs the CSRF token and can't be framed. Codes go only to Claude's
and OpenAI's domains or a loopback address. PKCE S256 is required. Codes,
tokens and secrets are stored hashed, and refresh tokens rotate with reuse
detection. Every call re-checks that the account is active and its
`session_version`, so a password change disconnects every app. The token
endpoints and `/mcp` never read the session, so they are exempt from CSRF
(`security.COOKIELESS_PATHS`). The full list is in
[MCP.md](../pulse/MCP.md#the-safety-model).

Two ledgers stay, with nothing personal in them. `ai_usage` is the spend
ledger. `ai_traces`, the per-turn timings, token counts and cost, is unlinked
by setting `user_id` to NULL, which is what its `ON DELETE SET NULL` would do if
foreign keys were enforced. Neither holds message content.

### The CI repository hygiene check

The repository is public and the app holds real people's data, so nothing a
person entered and nothing that unlocks the deployment may be tracked by git.
`scripts/check_repo_hygiene.py` runs in CI as **Repository hygiene** and fails
on any tracked database, backup, export, per-user artifact, env file or key, and
on any content shaped like a live credential. The container image job depends
on it, so a violation cannot reach production.

## How it is tested

- `tests/test_security.py` covers each control in `security.py` directly.
- `tests/test_security_review.py` replays every attack from the
  [December 2026 review](SECURITY_REVIEW.md), one test per attack, named for it.
- CSRF is a `before_request` hook, so every test in the suite passes through it.
  `conftest.CsrfClient` behaves like a browser that holds the cookie and echoes
  it back, which keeps the check on in tests rather than switched off.

## Related

- [ARCHITECTURE.md](../architecture/ARCHITECTURE.md) - how the app is put together
- [DATA-MODEL.md](../architecture/DATA-MODEL.md) - every table and its owner column
- [ASSISTANT.md](../pulse/ASSISTANT.md) - how Pulse works, beyond its safety model
- [HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md) - the 7-day edit window
- [DEPLOYMENT.md](../operations/DEPLOYMENT.md) and [CI.md](../operations/CI.md) - where it runs and how changes get there
