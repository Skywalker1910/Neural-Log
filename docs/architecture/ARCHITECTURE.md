# Architecture

This is the short account of the system as it exists today (v2.3.0), and why it
is shaped this way. The detailed map, with diagrams of the request path, module
dependencies and frontend, is in [README.md](README.md). See
[ROADMAP.md](../project/ROADMAP.md) for how it got here and
[DEPLOYMENT.md](../operations/DEPLOYMENT.md) for where it runs.

## Why it is shaped like this

Neural Log is used every day by a handful of people, on one small instance. That
favours the fewest moving parts that do the job: one process type, one database
file, one origin. Flask serves the React app, the JSON API and two server-rendered
pages (sign-in and sign-out) from the same place, so the session cookie just works
and there is nothing to keep in step across services.

The same reasoning covers the jobs that usually bring in more infrastructure. The
Sunday reviews and Pulse's notes need a scheduler, and there is no cron or queue:
they are threads in the web workers, and a lease row in SQLite decides which
worker does the work.

## Overview

```
Browser
  |
  |-- /                 --> React SPA from frontend/dist (client-side routing)
  |-- /assets/*, /sw.js --> hashed bundles, icons, the push-only service worker
  |-- /login, /logout   --> Jinja templates (templates/), the only server pages
  |-- /api/*            --> JSON, session-cookie authenticated, CSRF-checked
  |                         (/api/assistant/chat streams server-sent events)
  |-- /healthz          --> version, commit, and a database round trip
  |-- /classic, /app    --> redirect to / (retired addresses kept for bookmarks)
  v
Caddy (TLS)  -->  Gunicorn, 2 gthread workers  -->  Flask (app.py + blueprints)
                                                     |
  background threads in each worker:                 |
    weekly_reviews.py, assistant/proactive.py        |
                                                     |
  |-- sqlite3 ----------> neural_log.db  (everything: users, check-ins, scores,
  |                                       XP, workouts, food, inventory, study,
  |                                       goals, Pulse conversations, memories,
  |                                       notes)
  '-- HTTPS ------------> OpenAI Responses API (Pulse), browser push services
```

In production Docker Compose runs two containers on AWS Lightsail: Caddy for
HTTPS, and the app under Gunicorn (two `gthread` workers, four threads each,
`preload_app` so migrations run once). The database lives on a host directory
mounted into the app container, so the container can be replaced freely.

## The backend

`app.py` holds what every part of the app shares: configuration, migrations,
sign-in and registration, the `login_required` / `admin_required` decorators,
the daily check-in and its scoring, XP and badges, Home, the leaderboard, Excel
export, the admin API, and serving the SPA.

Each workspace is a blueprint in its own module: `training_api.py`,
`nutrition_api.py` (which also serves the inventory), `learning_api.py`,
`habits_api.py`, `goals_api.py`, `analytics_api.py`, `history_api.py`,
`onboarding_api.py`, `survey_api.py` and `feed_api.py`. Pulse has three:
`assistant_api.py` (chat, proposals, Undo, label and meal-photo scans),
`pulse_api.py` (notes, their settings, push devices) and `memory_api.py` (what
Pulse remembers).

They never import `app.py` - the test suite reloads modules per test, and an
import would bind to a stale copy - so `app.py` hands each one its database
helper and decorators at registration time, and `recompute_after_change` to the
ones whose writes move scores. `api_support.py` holds the two things they all
need: `deferred()`, the wrapper that applies the injected `login_required` at
request time, and `owns()`, the "does this row belong to this user" check.

Supporting modules:

- `scoring/` - turns logged behaviour into the eight attributes. See
  [SCORING.md](../progression/SCORING.md).
- `xp.py`, `xp_config.py`, `achievements.py` - the XP ledger and achievements.
  See [XP.md](../progression/XP.md) and [GAMIFICATION.md](../progression/GAMIFICATION.md).
- `habits.py` - the shared daily survey and per-habit completions. See
  [HABITS.md](../workspaces/HABITS.md).
- `locks.py` - the 7-day edit window. See [HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).
- `pantry.py` - the inventory and its default staples, shared by the Nutrition
  endpoints and Pulse's tools. See [NUTRITION.md](../workspaces/NUTRITION.md).
- `weekly_reviews.py`, `weekly_template.py` - the Sunday weekly letter, written
  for each account at 8 AM on Sunday in its own time zone. See [BOOKS-AND-FEED.md](../workspaces/BOOKS-AND-FEED.md).
- `security.py` - secret key, cookie flags, CSRF, sign-in throttling, the JSON
  error shape and response headers. See [SECURITY.md](../security/SECURITY.md).
- `assistant/` - Pulse: the tool loop that calls the OpenAI Responses API
  directly, the tools, the proposal boundary, the cards, memory, notes and
  push. See [ASSISTANT.md](../pulse/ASSISTANT.md).

## Storage

SQLite is the only store that matters, in WAL mode with a five-second busy
timeout so the two workers can read while one writes. Numbered SQL files under
`migrations/` (001 to 034 today) are applied once each and recorded in a
`schema_migrations` ledger by `run_migrations()`; a shipped migration is never
edited, only followed by a new one. `scripts/check_migrations.py` proves in CI
that they apply to an empty database and that re-running is a no-op. Rationale
and the entity map: [DATA-MODEL.md](DATA-MODEL.md).

Three catalogues ship as JSON under `data/` rather than as migrations: the
exercise library, the food library and the default pantry staples. `init_db()`
syncs them on every start, idempotently, so a wording fix is a JSON edit rather
than a new migration.

The daily checklist used to live in per-user JSON files under `artifacts/`. It
moved into SQL in R6, and since v2.3.2 nothing is written to disk at all: the
app user cannot write inside `/app`, so a per-user JSONL copy of each check-in
(which a redeploy discarded anyway) became a failed save once the image stopped
shipping an `artifacts/` folder. `daily_log` and `activities` hold the record.

## Request flow

1. `login_required` (`app.py`) gates every API route on the signed session
   cookie, and re-reads `is_active` and `session_version` from the database on
   each request, so a deactivated account loses access immediately and a
   password change signs out every other session. The main app has no admin
   routes; the [admin center](../admin/ADMIN-CENTER.md) is a separate
   application with its own sign-in.
2. Every write must echo the CSRF cookie in an `X-CSRF-Token` header. The SPA does
   it in its one `request()` function; the sign-in page uses `static/js/csrf.js`.
3. Writes to a logged day older than the edit window answer 423 from `locks.py`,
   whether they come from a page or from Pulse.
4. Unknown paths under server-owned prefixes (`/api/...`) answer 404 rather than
   the SPA shell, so a typo in a `fetch()` fails loudly.

## Background work

Started per worker from Gunicorn's `post_fork` hook, never in the dev server or
the tests:

- **Sunday reviews** (`weekly_reviews.py`) - once a minute, "is a week due?";
  the worker that wins the `weekly_reviews` lease writes everyone's review and
  records the run, with retries for accounts that failed.
- **Pulse notes** (`assistant/proactive.py`) - once a minute, per person in
  their own time zone, writes due notes and optionally sends a Web Push. See
  [PULSE_NOTES.md](../pulse/PULSE_NOTES.md).

A one-off thread also reads a finished Pulse conversation for memories
(`memory_api.schedule_sweep`). None of this background work changes a person's
logged data.

## The frontend (`frontend/`)

React 19 + Vite + TypeScript, strict mode. Routed with React Router, data via
TanStack Query, animation via `motion` (LazyMotion), icons from Lucide only,
styled with Tailwind v4 driven by the token layer in `src/index.css`. Full
component and token reference: [DESIGN-SYSTEM.md](DESIGN-SYSTEM.md).

```
frontend/src/
  api/         client.ts (fetch wrapper), queries.ts (hooks), types.ts,
               assistant.ts (chat stream), pulse.ts, memory.ts, feed.ts
  components/  ui/ (primitives) charts/ (lazy Recharts) layout/ (shell)
               assistant/ (Pulse) admin/ settings/ and one folder per workspace
  lib/         dates, durations, units, the edit lock, motion, push, chart specs
  pages/       one per route
  navigation.ts  the sections, their icons and accents - single source
public/sw.js   service worker: push notes and notification taps only, no cache
```

Bundle shape: Home and Today load eagerly; every other page is a lazy chunk.
Recharts is its own lazy chunk (import charts from `components/charts`), and so
is the Pulse panel - the shell ships only its launcher button, which prefetches
the panel once the instance reports an API key.

Two things that bite if you don't know them: Tailwind only sees class names that
appear as literal strings (hence the accent maps in `navigation.ts`), and a chart
imported from anywhere but `components/charts` pulls Recharts into the importing
chunk.

## Retired: the classic dashboard

Until December 2026 the original Jinja dashboard lived at `/classic`, kept for
Excel export and a few legacy views after the SPA took over `/`. Export moved to
Settings and the rest stopped being supported, so it was removed along with its
templates, script, stylesheet, icon set and the endpoints only it called. The
address now redirects to `/`. See [REFACTOR_REPORT.md](../project/REFACTOR_REPORT.md)
for the full list and what, if anything, replaced each piece.

## Known rough edges

- `artifacts/paths/`, `artifacts/checklists/` and `artifacts/checklist_items/`
  may still exist on older installs: per-user files that nothing reads or
  writes. They are untracked, and account deletion removes a user's `paths` and
  `checklists` files; a manual cleanup pass would remove the rest.
- A few tables are kept as history and no longer written: `milestones` (the
  classic dashboard's snapshots) and `habit_imports` (the one-time Paths import).
- Account recovery, MFA, and an administrative audit log are not built yet.
