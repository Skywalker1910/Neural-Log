<img src="frontend/public/logo-192.png" alt="Neural Log logo" width="72" />

# Neural Log

A personal activity tracker for training, nutrition, learning, habits, and long-term progress. Neural Log combines structured daily logs with an RPG-style attribute system, an auditable XP ledger, and analytics across each workspace.

## Motivation

I built Neural Log to keep workouts, meals, study sessions, and daily habits in one place. The goal is to see whether I am becoming more consistent over time, with enough detail to understand what is changing.

The scoring system follows that goal. Logged sets, study time, sleep, and completed habits provide evidence for progress. Mood and self-ratings remain useful context without becoming points to optimize.

## What it does today

- **Pulse, the agentic assistant** - logs meals, sleep, workouts and study from a sentence or a few taps, suggests recipes and saves them to your recipe book, builds study plans and quizzes, sets goals, tasks, habits, routines and targets, and gives feedback from your own data. Every change lands on its page with Undo. [How it works](docs/ASSISTANT.md).
- **Daily tracking** - shared survey, personal questions, schedules, completion history, and streaks.
- **Training** - exercise library, routines, set logging, records, and volume trends.
- **Nutrition and lifestyle** - foods, recipes, flexible measures, meals, sleep, hydration, steps, mood, and energy.
- **Learning and goals** - study areas, timed sessions, week-by-week study plans, milestones, tasks, and linked habits.
- **Progression** - eight attributes, XP transactions, levels, and achievements, with a full XP ledger you can scroll back through and filter by date. The leaderboard API and its opt-out remain, but its only screen was on the retired classic dashboard.
- **Analytics** - comparisons, calendar heatmaps, and honest handling of unobserved days.
- **History** - every log, searchable by date and sortable, editable for 7 days and then locked so scores stay honest. [How it works](docs/HISTORY-AND-LOCKS.md).
- **Weekly feed** - private, newsletter-style AI reviews with strengths, opportunities, charts, and a reading list of past editions.
- **Personal library** - recipe, exercise, and journal books on one shelf, also available in Nutrition, Training, and Lifestyle. Illustrated covers expand into readers with drag/swipe page turns, chapter indexes and back covers; on a phone the reader is a locked, full-screen window. [How they work](docs/BOOKS-AND-FEED.md).
- **Export** - everything you have checked in, as an Excel workbook, from Settings.

## Architecture

Flask serves the React frontend and JSON API from one origin. SQLite is the authoritative store. Docker Compose runs Flask/Gunicorn and Caddy on AWS Lightsail; the database is mounted outside the application container. Full details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Setup

1. **Clone and enter the project directory.**
2. **Create a virtual environment** (recommended):
   ```bash
   python -m venv venv
   venv\Scripts\activate      # Windows
   # source venv/bin/activate # macOS/Linux
   ```
3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   npm --prefix frontend install
   ```
4. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # then edit .env - at minimum, set a real SECRET_KEY:
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
5. **Build the frontend, then run it.** Flask serves the built SPA at `/`, so the
   build has to exist before the app has a UI:
   ```bash
   npm --prefix frontend run build
   python app.py
   ```
   `http://localhost:5000` - configure `ADMIN_USERNAME` for a deliberate admin.

   While working on the frontend, run Vite instead for hot reload, with Flask
   still running in another terminal:
   ```bash
   npm --prefix frontend run dev
   ```
   `http://localhost:5173` - `/api`, `/login` and friends are proxied to Flask, so
   your session works normally.

### Running tests

```bash
pytest                              # backend
npm --prefix frontend run lint      # frontend lint
npm --prefix frontend run typecheck # frontend types
npm --prefix frontend test          # frontend unit tests
```

## Project structure

```
Neural-Log/
├── app.py                  # Flask app: auth, check-ins, XP, admin, SPA serving
├── *_api.py                # one blueprint per workspace (training, nutrition, ...)
├── api_support.py          # the auth wrapper and ownership check blueprints share
├── assistant/              # Pulse: tools, cards, flows (see docs/ASSISTANT.md)
├── requirements.txt
├── .env.example            # copy to .env - see Setup
├── frontend/               # React + Vite + TS SPA (the app, served at /)
├── migrations/             # numbered SQL migrations + schema_migrations ledger
├── templates/              # the server-rendered sign-in and sign-out pages
├── static/js/csrf.js       # CSRF header for the sign-in page's fetch() calls
├── artifacts/checklists/   # runtime only, untracked: per-user check-in audit trail
├── scripts/
│   ├── check_migrations.py # fresh-database migration verification
│   ├── check_repo_hygiene.py # CI: no personal data or secrets tracked
│   ├── backup.sh           # verified SQLite backups
│   ├── restore.sh          # database restore tool
│   ├── synthetic_accounts.py # tagged test cohort with months of history
│   ├── benchmark.py        # load ramp + registered-account scaling
│   ├── rebuild_xp.py       # rebuild the XP ledger from logged days
│   └── seed_demo.py        # a demo account with history
├── tests/                  # pytest suite
└── docs/
    ├── ARCHITECTURE.md     # how it's built, and why
    ├── DESIGN-SYSTEM.md    # tokens, typography, component inventory
    ├── DATA-MODEL.md       # migrations + planned entities, mapped to phases
    ├── GAMIFICATION.md     # XP/levels/streaks/badges scoring spec
    ├── SCORING.md          # how behaviour becomes the eight attributes
    ├── TRAINING.md         # exercise library, set logging, routines, analytics
    ├── NUTRITION.md        # food library, recipes, sleep, lifestyle, TDEE
    ├── LEARNING.md         # areas, topics, study sessions, block depth
    ├── HABITS.md           # the Paths-to-Habits migration, schedules, goals
    ├── XP.md               # the XP ledger, caps, and achievements
    ├── ANALYTICS.md        # period comparisons, the heatmap, attribute movement
    ├── ONBOARDING.md       # first run, Profile and Settings
    ├── BOOKS-AND-FEED.md   # the recipe, exercise and journal books; the weekly feed
    ├── HISTORY-AND-LOCKS.md # see-all history and the 7-day edit lock
    ├── CI.md               # what runs on a PR, and what main enforces
    ├── ASSISTANT.md        # Pulse, the assistant: tools, cards, undo, and what it costs
    ├── SECURITY.md         # what had to be true before the app was public
    ├── SECURITY_REVIEW.md  # the Dec 2026 review and pen test: findings and fixes
    ├── BACKUPS.md          # what stands behind one disk on one instance
    ├── BENCHMARKING.md     # how many people one instance holds, measured
    ├── DEPLOYMENT.md       # where it runs, what it costs, and why
    ├── AWS-LIGHTSAIL.md    # the step-by-step Lightsail deploy
    ├── ROADMAP.md          # the ten redesign phases, in order
    ├── REFACTOR_REPORT.md  # the December 2026 cleanup: what went, what changed, measured
    └── CHANGELOG.md        # what changed, newest first
```

## Roadmap

The core workspaces are built and the application is running on AWS Lightsail. The next work is release automation, off-instance backups, and operational monitoring. See [docs/ROADMAP.md](docs/ROADMAP.md).

## License

MIT License - personal project, feel free to use and adapt for your own tracking.
