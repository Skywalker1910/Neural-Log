# System architecture

This is the detailed map of how Neural Log is put together, for someone about to
change it. [ARCHITECTURE.md](ARCHITECTURE.md) is the shorter account of *why* it
is shaped this way, [DATA-MODEL.md](DATA-MODEL.md) covers the tables, and
[DESIGN-SYSTEM.md](DESIGN-SYSTEM.md) covers the frontend's visual layer. Where
this page and the code disagree, the code is right and this page is stale.

It describes v2.3.0 plus the unreleased UI work on this branch (inventory
category cards, Analytics in quadrants).

## Why one process, one file, one origin

A handful of people use Neural Log every day, and it runs on one small Lightsail
instance with 1 GB of RAM. At that scale every extra moving part costs more than
it returns. So there is one kind of server process (Gunicorn running Flask), one
database file (SQLite), and one origin. Flask serves the React app, the JSON API
and the two server-rendered pages, so the session cookie works everywhere and
there is no CORS, no token exchange, and no second service to keep in step.

The things that would normally need extra infrastructure, a scheduler or a job
queue, are handled inside the same processes, with SQLite as the coordinator.
That is covered under [Background work](#background-work).

## The whole system

```mermaid
flowchart LR
    subgraph client["Browser"]
        spa["React SPA<br/>[frontend/src]"]
        sw["Service worker<br/>[frontend/public/sw.js]"]
    end

    subgraph edge["Edge container"]
        caddy["Caddy: TLS, headers, gzip<br/>[Caddyfile]"]
    end

    subgraph appc["App container"]
        gunicorn["Gunicorn, 2 gthread workers<br/>[gunicorn.conf.py]"]
        flask["Flask app, auth, SPA serving<br/>[app.py]"]
        sec["CSRF, cookies, errors, headers<br/>[security.py]"]
        work["Workspace blueprints<br/>[training_api.py, nutrition_api.py, ...]"]
        pulseapi["Pulse blueprints<br/>[assistant_api.py, pulse_api.py, memory_api.py]"]
        feed["Weekly letter and journal<br/>[feed_api.py]"]
        domain["Scoring, XP, locks, pantry<br/>[scoring/, xp.py, locks.py, pantry.py]"]
        agent["Pulse tool loop<br/>[assistant/agent.py]"]
        weekly["Sunday reviews thread<br/>[weekly_reviews.py]"]
        notes["Pulse notes thread<br/>[assistant/proactive.py]"]
    end

    subgraph disk["Host volume ./data"]
        db[("SQLite, WAL<br/>[neural_log.db]")]
    end

    subgraph ext["Third parties"]
        openai["OpenAI Responses API"]
        webpush["Browser push services"]
    end

    spa -->|HTTPS| caddy
    caddy -->|HTTP app:8000| gunicorn
    gunicorn --> flask
    flask --> sec
    flask --> work
    flask --> pulseapi
    flask --> feed
    work --> domain
    pulseapi --> agent
    agent --> openai
    feed --> agent
    weekly --> feed
    notes --> openai
    notes --> webpush
    webpush --> sw
    domain --> db
    work --> db
    pulseapi --> db
    weekly --> db
    notes --> db
```

Two containers, defined in `docker-compose.yml`. Caddy is the only thing with
ports open (80 and 443); the app container only `expose`s 8000 on the compose
network, so Gunicorn cannot be reached without TLS in front of it. The database
lives on a host directory mounted at `/data`, which makes the container itself
disposable. How it gets there and how it is backed up is in
[DEPLOYMENT.md](../operations/DEPLOYMENT.md) and
[BACKUPS.md](../operations/BACKUPS.md).

## The request path

Every request takes the same route:

1. **Caddy** (`Caddyfile`) terminates TLS with an automatically renewed Let's
   Encrypt certificate, compresses responses, sets HSTS, `X-Frame-Options`,
   `nosniff`, `Referrer-Policy` and `Permissions-Policy`, and forwards to
   `app:8000` with `X-Forwarded-For` and `X-Forwarded-Proto`.
2. **Gunicorn** (`gunicorn.conf.py`) hands it to one of two workers, each with
   four threads. Two workers rather than the usual formula, because the work is
   I/O against a local file and each worker holds its own copy of the food and
   exercise libraries. `preload_app = True` imports `app.py` once in the master,
   which matters: `app.py` runs `init_db()` at import, and without preloading
   both workers would race to apply migrations.
3. **Flask** (`app.py`) runs `ProxyFix` (production only, exactly one trusted
   hop) so it sees the real client address and scheme. Then the
   `before_request` hooks from `security.py`: the CSRF check on any unsafe
   method, and marking the session permanent.
4. **The route.** A workspace route is wrapped in `login_required`, which
   re-reads the account on every request (see
   [Auth, sessions and CSRF](#auth-sessions-and-csrf)). The handler opens its
   own SQLite connection, does its work and closes it.
5. **After the response**, `security.py` sets the CSRF cookie if it changed and
   adds a narrow Content-Security-Policy and the same framing and sniffing
   headers Caddy sets, so a deployment without Caddy is not left bare.

Logging a meal, end to end:

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser<br/>[api/client.ts]
    participant C as Caddy<br/>[Caddyfile]
    participant G as Gunicorn worker<br/>[gunicorn.conf.py]
    participant S as Security hooks<br/>[security.py]
    participant A as login_required<br/>[app.py]
    participant N as Nutrition blueprint<br/>[nutrition_api.py]
    participant L as Edit window<br/>[locks.py]
    participant R as recompute_after_change<br/>[app.py, scoring/, xp.py]
    participant D as SQLite<br/>[neural_log.db]

    B->>C: POST /api/nutrition/2026-12-18/entries<br/>X-CSRF-Token + session cookie
    C->>G: HTTP, X-Forwarded-For / -Proto
    G->>S: before_request
    S-->>B: 403 csrf_failed (if header and cookie differ)
    S->>A: CSRF ok
    A->>D: SELECT is_active, session_version
    A-->>B: 302 to /login (if inactive or stale session)
    A->>N: add_entry(date)
    N->>L: locked_response(date)
    L-->>B: 423 (if older than 7 days)
    N->>D: INSERT INTO food_entries, COMMIT
    N->>R: rescore the day
    R->>D: attribute_scores, daily_scores, xp_transactions, daily_xp, user_badges
    N-->>B: 200 JSON
    B->>B: React Query invalidates the affected queries
```

## How the SPA is served

The React app is built into `frontend/dist` by the first stage of the
`Dockerfile` and copied into the runtime image; the instance never runs Node.
Flask serves it from the same origin with four routes in `app.py`:

| Route | What it serves | Auth |
|---|---|---|
| `/assets/<file>` | Hashed JS, CSS and font bundles | None: they hold no user data, and gating them would break the shell when a session expires mid-visit |
| `/favicon.ico`, `/manifest.webmanifest`, `/sw.js`, icons | Named one by one from `ROOT_FILES`. `sw.js` is never cached so a fix reaches every installed copy | None |
| `/` and any other path | `index.html`; React Router takes it from there | Redirect to `/login` without a session |

The catch-all checks `SERVER_PREFIXES` (`api/`, `static/`, `assets/`, `login`,
`logout`, `register`, `admin`, `healthz`) *before* the auth check, so a typo in
an API path is a 404 rather than a redirect to the sign-in page that `fetch()`
would follow and try to parse as JSON.

`/login` and `/logout` are the only server-rendered pages (`templates/`), with
`static/js/csrf.js` for their forms. `/classic` and `/app` are kept only as
redirects to `/` for old bookmarks. `/healthz` is unauthenticated and touches the
database, returning the `VERSION` and the commit the image was built from.

## Auth, sessions and CSRF

**Sessions** are Flask's signed cookies, keyed by `SECRET_KEY` (required in
production; the app refuses to boot without it). The cookie is `HttpOnly`,
`SameSite=Lax`, `Secure` in production, and lasts 30 days. There is no
server-side session store.

Because a signed cookie cannot be revoked by deleting it on the server, every
session carries the account's `session_version` from when it signed in.
`login_required` re-reads `is_active` and `session_version` on every request.
A password change or admin reset bumps the version, so every older cookie stops
working, and a deactivated account loses access on its next request. The admin
center does not use this session at all; it has its own
([ADMIN-CENTER.md](../admin/ADMIN-CENTER.md)).

**Registration** is open, invite-only or closed (`security.registration_mode()`).
Invite codes are single-use rows in `invite_codes`, created in the admin center's Access zone.

**Sign-in throttling** counts failures in `login_attempts`, per username and per
IP, in SQLite rather than in memory, so both workers see the same count.

**CSRF** is double-submit. The server sets a `csrf_token` cookie that JavaScript
can read; every unsafe request must echo it in `X-CSRF-Token`. The SPA does this
in its one `request()` function in `frontend/src/api/client.ts`, reading the
cookie fresh each time. This works because another origin can make the browser
send cookies but cannot read them. `SameSite=Lax` already blocks the cross-site
POST; the token is the second lock.

**Ownership.** Every query filters by the session's user id. `api_support.owns()`
is the shared "does this row belong to this user" check, and a row belonging to
someone else answers 404 rather than 403.

The full threat model is in [SECURITY.md](../security/SECURITY.md).

## The backend, module by module

### Why the blueprints never import `app.py`

Each workspace is a blueprint in its own module with an `init_*` function.
`app.py` calls each one at the bottom of the file, handing it
`get_db_connection`, `login_required` and, where logging changes scores,
`recompute_after_change`. The modules never import `app.py`, because the test
suite reloads modules per test and an import would bind to a stale copy.
`api_support.deferred()` is the decorator that looks the injected
`login_required` up at request time.

### Module map

| Module | Owns |
|---|---|
| `app.py` | Config, `get_db_connection` (WAL, 5 s busy timeout), migrations and `init_db`, sign-in and registration, `login_required` / `admin_required`, the daily check-in and its scoring, streaks, XP and badge evaluation, Home, leaderboard, Excel export, admin API, SPA serving, blueprint registration |
| `security.py` | Secret key, cookie flags, CSRF, login throttling, registration mode, JSON error shape, security headers, `ProxyFix` |
| `api_support.py` | `deferred()` and `owns()` |
| `training_api.py` | `/api/exercises`, `/api/routines`, `/api/workouts`, `/api/measurements`, `/api/training` |
| `nutrition_api.py` | `/api/foods`, `/api/recipes` and `/api/dishes`, `/api/inventory`, `/api/nutrition`, `/api/sleep`, `/api/lifestyle`, `/api/profile` |
| `learning_api.py` | `/api/learning/...`: areas, topics, sessions, study plans |
| `habits_api.py`, `habits.py` | `/api/habits`; the shared daily survey and per-habit completions |
| `goals_api.py` | `/api/goals`, `/api/milestones`, `/api/tasks` |
| `analytics_api.py` | `/api/analytics`: period stats, adherence calendar, attribute deltas, trends. Also imported by `assistant/insights.py` so Pulse uses the same arithmetic |
| `history_api.py` | `/api/history/<kind>`: the read-only "see all" lists |
| `onboarding_api.py`, `survey_api.py` | First-run setup and the shared survey |
| `feed_api.py` | `/api/feed/...` and `/api/journal/...`: the weekly letter and journal summaries |
| `assistant_api.py` | `/api/assistant/...`: chat (server-sent events), proposals, actions and Undo, label scan, meal photo, trace feedback; `/api/admin/ai-usage`, `ai-actions`, `pulse-traces` |
| `pulse_api.py` | `/api/pulse/...`: the notes inbox, note preferences, push subscribe and unsubscribe |
| `memory_api.py` | `/api/memories`: the "What Pulse remembers" page, plus the background memory sweep |
| `scoring/` | The eight attributes: `engine.py` (pure scoring), `producers.py` (signals from workouts, meals, sleep, study), `store.py` (writes scores), `library.py` and `foodlib.py` (sync `data/exercises.json` and `data/foods.json`), `nutrition.py`, `units.py` |
| `xp.py`, `xp_config.py` | The per-action XP ledger, rebuilt per day |
| `achievements.py` | The achievement catalogue and unlock rules |
| `locks.py` | The 7-day edit window, answered with HTTP 423 |
| `pantry.py` | The inventory: default staples from `data/pantry_defaults.json`, listing, adding, hiding. Shared by `nutrition_api.py` and Pulse's tools |
| `weekly_reviews.py`, `weekly_template.py` | The Sunday 8 AM (local) reviews, and the template used without AI |
| `assistant/` | Pulse. See below |

### Pulse, the assistant

Pulse calls the OpenAI Responses API directly with its own tool loop; there is
no agent framework. The package is split so the safety boundary is easy to find:

| Module | Role |
|---|---|
| `agent.py` | One turn as a generator: request, run read tools, queue write tools, repeat; streams reply text as events. `store=False`, so the provider keeps nothing |
| `router.py` | Picks the model tier (luna, terra, sol) per turn; a failed luna turn moves up, never down |
| `context.py` | The per-person first input message (date, memories), kept out of the instructions so the prompt cache is shared |
| `tools.py` | The tool registry. Read tools run; write tools only *queue* an action. `memory_tools.py`, `pantry_tools.py`, `insights.py` and `meal_photo.py` register more tools on the same registry |
| `store.py` | Conversations, and `apply`: the one place a queued action becomes a database write, validated again against the stored proposal |
| `actions.py`, `readback.py` | What was applied, the rows it touched (for Undo), and a read-back of what actually landed |
| `cards.py`, `cardkit.py`, `recipes.py`, `study.py`, `planning.py`, `checkin.py` | Tap-to-answer cards and the flows behind them |
| `label.py`, `meal_photo.py` | A nutrition label or a plate photo turned into foods to confirm |
| `memory.py` | What Pulse remembers, and journal search over `journal_fts` |
| `proactive.py`, `push.py` | Pulse notes and Web Push |
| `usage.py`, `traces.py`, `config.py` | Budget checks, the per-request cost ledger, the per-turn trace, and every tunable as an environment variable |

Deletions wait for a tap on a proposal card; other actions apply at once and
offer Undo. Both go through `store.apply`, which calls the same
`recompute_after_change` a typed entry would. The details are in
[ASSISTANT.md](../pulse/ASSISTANT.md) and [PULSE_NOTES.md](../pulse/PULSE_NOTES.md).

### Module dependencies

Arrows point from the importer (or the caller of an injected function) to what
it uses. The thing to notice is that nothing points back at `app.py`: it is the
root, and everything else receives what it needs.

```mermaid
flowchart TD
    subgraph root["Composition root"]
        app["App and auth<br/>[app.py]"]
        gconf["Worker hooks<br/>[gunicorn.conf.py]"]
    end

    subgraph bps["Blueprints"]
        work["Workspaces<br/>[training_api.py, learning_api.py, goals_api.py]"]
        nut["Nutrition<br/>[nutrition_api.py]"]
        ana["Analytics<br/>[analytics_api.py]"]
        asst["Assistant API<br/>[assistant_api.py]"]
        mem["Memory API<br/>[memory_api.py]"]
        pul["Pulse notes API<br/>[pulse_api.py]"]
        feed["Feed<br/>[feed_api.py]"]
    end

    subgraph dom["Domain"]
        scoring["Scoring<br/>[scoring/]"]
        xp["XP and achievements<br/>[xp.py, achievements.py]"]
        locks["Edit window<br/>[locks.py]"]
        pantry["Inventory<br/>[pantry.py]"]
        sup["Shared decorators<br/>[api_support.py]"]
    end

    subgraph pulse["Pulse package"]
        agent["Tool loop<br/>[assistant/agent.py]"]
        tools["Tools<br/>[assistant/tools.py + *_tools.py]"]
        store["Apply boundary<br/>[assistant/store.py]"]
        ins["Insights<br/>[assistant/insights.py]"]
        pro["Notes scheduler<br/>[assistant/proactive.py]"]
    end

    wr["Reviews scheduler<br/>[weekly_reviews.py]"]

    app -->|init_* with injected helpers| work
    app --> nut
    app --> ana
    app --> asst
    app --> mem
    app --> pul
    app --> feed
    app --> scoring
    app --> xp
    app --> pantry
    gconf --> wr
    gconf --> pro
    work --> locks
    nut --> locks
    nut --> pantry
    work & nut & ana & asst --> sup
    asst --> agent
    asst --> store
    asst --> mem
    agent --> tools
    store --> tools
    tools --> locks
    tools --> ins
    ins --> ana
    tools --> pantry
    pul --> pro
    feed --> agent
    wr --> feed
```

## Background work

There is no cron and no queue in the container. Two long-running jobs run as
daemon threads inside the Gunicorn workers, started from `post_fork` in
`gunicorn.conf.py`. They start there rather than at import because, with
`preload_app`, a thread started in the master does not survive the fork. They
never start under the dev server or the tests.

Both use the same pattern: every worker wakes once a minute, and a row in
`job_leases` decides which one does the work. The lease is an
`INSERT ... ON CONFLICT DO UPDATE ... WHERE expires_at < now OR holder = me`,
so it is atomic in SQLite and expires on its own if the holder dies or is
recycled by `max_requests`.

| Job | Module | Lease | What it does |
|---|---|---|---|
| Sunday reviews | `weekly_reviews.py` | `weekly_reviews`, 300 s | At 8 AM on Sunday in each account's own time zone (`users.time_zone`), writes that account's weekly review via `feed_api`. Tracks each account and week in `weekly_review_accounts` and the week in `weekly_review_runs`; retries failed accounts with backoff (15 min doubling to 6 h, at most 8 attempts). Weeks with under three recorded days use `weekly_template.py` without AI. Off with `NEURAL_LOG_WEEKLY_REVIEWS=0` |
| Pulse notes | `assistant/proactive.py` | `pulse_notes`, 150 s, held and renewed | Each minute, for each person in their own time zone, writes due notes: rule notes in plain SQL (streak, lunch, study, goal, task), and the morning brief and optional evening wrap-up with the cheap model or a template. At most three a day, never in quiet hours; notes expire with their day, and expired ones are deleted hourly. Optionally pushes to a phone via `assistant/push.py`. Off with `NEURAL_LOG_PULSE_NOTES=0` |

A third, shorter job is the **memory sweep** in `memory_api.py`. When a Pulse
conversation ends, a one-off thread reads it for things worth remembering and
records the scan in `ai_memory_scans` so a conversation is never paid for twice.
It needs no lease, because it is tied to one person's request.

All background work is read-only with respect to a person's data. It writes
notes, reviews, memory suggestions and its own bookkeeping, never a meal or a
workout.

## Startup and migrations

`app.py` calls `init_db()` at import time, which under Gunicorn means once, in
the master, before forking:

1. `run_migrations()` applies any `migrations/NNN_*.sql` not yet recorded in
   `schema_migrations`, in filename order, each in its own commit. A shipped
   migration is never edited, only followed by a new one. There are 34 numbers
   today (001 to 034; 020 and 030 each have two files, which sort and apply
   independently).
2. A conditional backfill of two legacy `users` columns that predate the
   migration ledger.
3. Syncs from JSON, each idempotent and each allowed to fail without stopping
   the boot: the exercise library (`data/exercises.json`), the achievement
   catalogue, the XP ledger backfill from historical `daily_xp`, the food
   library (`data/foods.json`), and the default pantry staples
   (`data/pantry_defaults.json`, after the food sync so a new staple exists).

`scripts/check_migrations.py` proves in CI that every migration applies to an
empty database and that re-running is a no-op. See [CI.md](../operations/CI.md).

## The frontend

React 19, Vite and TypeScript in strict mode, routed with React Router, data via
TanStack Query, animation via `motion` with `LazyMotion`, icons from
`lucide-react` only, and Tailwind v4 driven by the tokens in `src/index.css`.

```mermaid
flowchart TD
    subgraph boot["Entry"]
        main["Providers: QueryClient, LazyMotion, Router<br/>[main.tsx]"]
        appx["Routes and lazy pages<br/>[App.tsx]"]
        nav["Sections, icons, accent maps<br/>[navigation.ts]"]
    end

    subgraph shell["Shell [components/layout]"]
        appshell["Layout and page theme<br/>[AppShell.tsx]"]
        chrome["Sidebar, TopBar, BottomNav<br/>[Sidebar.tsx, TopBar.tsx, BottomNav.tsx]"]
        launcher["Pulse launcher, lazy panel<br/>[assistant/AssistantLauncher.tsx]"]
    end

    subgraph pages["Pages [pages/]"]
        eager["Eager: Home, Today<br/>[Home.tsx, Today.tsx]"]
        lazyp["Lazy chunks: Training, Nutrition, Analytics, ...<br/>[*.tsx]"]
    end

    subgraph comps["Components [components/]"]
        ui["Primitives<br/>[ui/]"]
        charts["Lazy Recharts barrel<br/>[charts/index.tsx]"]
        feat["Workspace parts<br/>[nutrition/, training/, learning/, ...]"]
        panel["Pulse panel and cards<br/>[assistant/]"]
    end

    subgraph data["Data layer [api/]"]
        queries["React Query hooks<br/>[queries.ts, pulse.ts, memory.ts, feed.ts]"]
        astream["Chat stream reader<br/>[assistant.ts]"]
        client["fetch wrapper, CSRF header<br/>[client.ts]"]
        types["Response types<br/>[types.ts]"]
    end

    server["Flask JSON API<br/>[/api/*]"]

    main --> appx
    appx --> appshell
    appshell --> chrome
    appshell --> launcher
    chrome --> nav
    appx --> eager
    appx --> lazyp
    launcher --> panel
    eager --> ui
    lazyp --> ui
    lazyp --> charts
    lazyp --> feat
    panel --> charts
    eager & lazyp & feat --> queries
    panel --> astream
    queries --> client
    astream --> client
    queries --> types
    client --> server
```

**Data.** All server state goes through TanStack Query. The client in
`main.tsx` uses a 30-second `staleTime`, one retry and no refetch on window
focus, because tracking data changes when *you* change it. Mutations invalidate
the queries they affect. `api/queries.ts` holds the hooks for the workspaces;
Pulse notes, memories and the feed have their own small modules so features can
land without all editing one file.

**The client.** `api/client.ts` is the only place that calls `fetch` for JSON.
It sends cookies same-origin, adds `X-CSRF-Token` on unsafe methods, and treats
three things as an expired session: a redirect that landed on `/login`, a 401
and a 403. It also refuses a non-JSON body, which is how a mis-routed request
fails loudly. Errors carry the parsed body, so per-field validation messages
reach the form.

**The chat stream.** `/api/assistant/chat` is a POST that answers with
server-sent events. `EventSource` only does GET and cannot send the CSRF header,
so `api/assistant.ts` reads the stream off `fetch` instead.

**Pages and chunks.** Home and Today load eagerly, being the daily loop. Every
other page is a lazy chunk behind one `Suspense` boundary inside the shell, so
the chrome stays put while a page arrives. Recharts is its own lazy chunk,
reached only through `components/charts`. The Pulse panel is another; the shell
ships only the launcher. `/welcome` (first-run setup) renders
outside the shell. The admin center is a separate Vite entry (`admin.html`,
`src/admin/`) built to `dist-admin` and never part of this bundle.

**Cross-page signals.** `lib/assistantBus.ts` opens Pulse from elsewhere (for
example Today's check-in) with a window event rather than a context provider.
`lib/useEntityHighlight.ts` scrolls to and highlights a row Pulse just changed.

**The service worker** (`public/sw.js`) does two things: show a pushed Pulse
note and open the app when it is tapped. It has no fetch handler and caches
nothing, so the app behaves the same with or without it.

During development the Vite server proxies the server-owned prefixes to Flask
so the browser still sees one origin and the same cookie rules apply.

## Where to read next

- [ARCHITECTURE.md](ARCHITECTURE.md): the shorter overview and the reasons behind it.
- [DATA-MODEL.md](DATA-MODEL.md): every table, by area, with an ER diagram.
- [DESIGN-SYSTEM.md](DESIGN-SYSTEM.md): tokens, components, motion.
- [SCORING.md](../progression/SCORING.md), [XP.md](../progression/XP.md): what `recompute_after_change` computes.
- [HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md): the 7-day window.
- [DEPLOYMENT.md](../operations/DEPLOYMENT.md): how the image is built and shipped.
