# Architecture

This describes the system as it exists today. See [ROADMAP.md](ROADMAP.md) for how
it got here and [DEPLOYMENT.md](DEPLOYMENT.md) for where it runs.

## Why it is shaped like this

Neural Log is used every day by a handful of people, on one small instance. That
favours the fewest moving parts that do the job: one process type, one database
file, one origin. Flask serves the React app, the JSON API and two server-rendered
pages (sign-in and sign-out) from the same place, so the session cookie just works
and there is nothing to keep in step across services.

## Overview

```
Browser
  |
  |-- /                 --> React SPA from frontend/dist (client-side routing)
  |-- /login, /logout   --> Jinja templates (templates/), the only server pages
  |-- /api/*            --> JSON, session-cookie authenticated, CSRF-checked
  |-- /classic, /app    --> redirect to / (retired addresses kept for bookmarks)
  v
Flask app (app.py + one blueprint per workspace)
  |
  |-- sqlite3 ----------> neural_log.db  (everything: users, check-ins, scores,
  |                                       XP, workouts, food, study, goals, Pulse)
  '-- append-only ------> artifacts/checklists/<username>.jsonl
                          (audit trail of every check-in submission)
```

In production Docker Compose runs two containers on AWS Lightsail: Caddy for
HTTPS, and the app under gunicorn (two `gthread` workers). The database lives on a
host directory mounted into the app container, so the container can be replaced
freely. In development the SPA runs on Vite (`:5173`) and proxies `/api`, `/login`,
`/logout`, `/register`, `/admin` and `/static` to Flask (`:5000`).

## The backend

`app.py` holds what every part of the app shares: configuration, migrations,
sign-in and registration, the `login_required` / `admin_required` decorators,
the daily check-in and its scoring, XP and badges, Home, the leaderboard, Excel
export, the admin API, and serving the SPA.

Each workspace is a blueprint in its own module: `training_api.py`,
`nutrition_api.py`, `learning_api.py`, `habits_api.py`, `goals_api.py`,
`analytics_api.py`, `history_api.py`, `onboarding_api.py`, `survey_api.py`,
`feed_api.py` and `assistant_api.py`. They never import `app.py` - the test suite
reloads modules per test, and an import would bind to a stale copy - so `app.py`
hands each one its database helper and decorators at registration time.
`api_support.py` holds the two things they all need: `deferred()`, the wrapper
that applies the injected `login_required` at request time, and `owns()`, the
"does this row belong to this user" check.

Supporting modules:

- `scoring/` - turns logged behaviour into the eight attributes. See
  [SCORING.md](SCORING.md).
- `xp.py`, `xp_config.py`, `achievements.py` - the XP ledger and achievements.
  See [XP.md](XP.md) and [GAMIFICATION.md](GAMIFICATION.md).
- `habits.py` - the shared daily survey and per-habit completions. See
  [HABITS.md](HABITS.md).
- `locks.py` - the 7-day edit window. See [HISTORY-AND-LOCKS.md](HISTORY-AND-LOCKS.md).
- `weekly_reviews.py`, `weekly_template.py` - the Sunday weekly letter.
- `security.py` - secret key, cookie flags, CSRF, the JSON error shape. See
  [SECURITY.md](SECURITY.md).
- `assistant/` - Pulse, the assistant: its tools, the cards it shows and the
  flows behind them. `assistant/cardkit.py` builds the card and field shapes
  every flow shares. See [ASSISTANT.md](ASSISTANT.md).

## Storage

SQLite is the only store that matters. Numbered SQL files under `migrations/` are
applied once each and recorded in a `schema_migrations` ledger by
`run_migrations()`; a shipped migration is never edited, only followed by a new
one. `scripts/check_migrations.py` proves in CI that they apply to an empty
database and that re-running is a no-op. Rationale and the entity map:
[DATA-MODEL.md](DATA-MODEL.md).

The daily checklist used to live in per-user JSON files under `artifacts/`. It
moved into SQL in R6. What remains on disk is `artifacts/checklists/`, an
append-only JSONL audit trail of every check-in submission, corrections included;
`daily_log` holds the current truth. Deleting an account removes the user's file
along with their rows.

## Request flow

1. `login_required` / `admin_required` (`app.py`) gate every API route on the
   signed session cookie, and re-read `is_admin` and `is_active` from the database
   on each request, so a deactivated or demoted account loses access immediately.
2. Every write must echo the CSRF cookie in an `X-CSRF-Token` header. The SPA does
   it in its one `request()` function; the sign-in page uses `static/js/csrf.js`.
3. Unknown paths under server-owned prefixes (`/api/...`) answer 404 rather than
   the SPA shell, so a typo in a `fetch()` fails loudly.

## The frontend (`frontend/`)

React 19 + Vite + TypeScript, strict mode. Routed with react-router, data via
TanStack Query, animation via `motion` (LazyMotion), icons from Lucide only,
styled with Tailwind v4 driven by the token layer in `src/index.css`. Full
component and token reference: [DESIGN-SYSTEM.md](DESIGN-SYSTEM.md).

```
frontend/src/
  api/         client.ts (fetch wrapper), queries.ts (hooks), types.ts, assistant.ts
  components/  ui/ (primitives) charts/ (lazy Recharts) layout/ (shell)
               assistant/ (Pulse) and one folder per workspace
  lib/         dates, durations, units, the edit lock, motion helpers
  pages/       one per route
  navigation.ts  the sections, their icons and accents - single source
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
templates, script, stylesheet, icon set and the endpoints only it called. See
[REFACTOR_REPORT.md](REFACTOR_REPORT.md) for the full list and what, if anything,
replaced each piece.

## Known rough edges

- `artifacts/paths/` and `artifacts/checklist_items/` may still exist on older
  installs: per-user files from before R6 that nothing reads. They are untracked,
  and account deletion removes a user's `paths` file; a manual cleanup pass would
  remove the rest.
- Account recovery, MFA, and an administrative audit log are not built yet.
