# Data Model

## Motivation

Everything Neural Log knows lives in one SQLite file: close to sixty tables across
check-ins, scores, XP, training, food, sleep, study, goals and Pulse. The app
started with five tables created by `CREATE TABLE IF NOT EXISTS` inside
`init_db()`, plus a couple of ad-hoc `ALTER TABLE` checks. That approach has no
record of what's been applied, no way to express a change that isn't idempotent,
and no ordering.

So before the redesign added entities, it added a migration mechanism. This
document covers that mechanism, then maps every table that exists today to the
area that owns it, and records the few things that are deliberately *not*
tables. The request path that reads and writes them is in
[README.md](README.md).

## Migrations

Numbered SQL files, applied in filename order, recorded in a ledger table:

```
migrations/
  001_baseline.sql      <- the five tables as they stood before the redesign
  002_...sql .. 044_admin_device_enrolled_at.sql   (038 was never used)
```

```
init_db()
  |
  |-- run_migrations(conn)
  |     |-- CREATE TABLE IF NOT EXISTS schema_migrations (version, applied_at)
  |     |-- SELECT applied versions
  |     |-- for each migrations/*.sql not yet applied:
  |     |       executescript(file) ; INSERT INTO schema_migrations ; COMMIT
  |
  |-- legacy column backfill (see below)
  '-- JSON syncs: exercise library, achievements, XP backfill, food library,
      pantry staples
```

Deliberately small: no ORM, no Alembic. It keeps the raw-`sqlite3` approach the app
already uses, and the same numbered-file pattern ports to Postgres later if it is
ever needed.

**Things worth knowing before you add a migration:**

1. `MIGRATIONS_DIR` resolves from `__file__`, not the working directory. The test
   suite `chdir`s into a tmp directory (`tests/conftest.py`), and the server isn't
   always started from the project root. A cwd-relative path breaks both.
2. `001_baseline.sql` uses `IF NOT EXISTS` throughout, so it is a no-op against
   every database that already exists and a full build against a fresh one. Later
   migrations don't need that hedge - they run exactly once.
3. The version is the file's stem, so two files can share a number. `020` and
   `030` each have two (`020_assistant` / `020_recipe_instructions`,
   `030_query_indexes` / `030_session_version`), landed on parallel branches.
   They sort by full name and are recorded separately. Prefer the next free
   number for new work.
4. Never edit a migration that has shipped. 012 exists because 011 had a wrong
   unique key and was already recorded in production ledgers; fixing 011 in place
   would have left the file and the databases disagreeing about what ran.
5. Under Gunicorn, migrations run once in the master before forking
   (`preload_app`), so the two workers never race to apply them.

The legacy column backfill (`selected_path`, `custom_path_items`) stays as a
conditional Python step in `init_db()` rather than a migration file, because SQLite
has no `ADD COLUMN IF NOT EXISTS` and those columns may or may not exist on
databases predating the Paths feature. Nothing reads them any more.

Catalogues that people edit by wording rather than by schema - the exercise
library (`data/exercises.json`), the food library (`data/foods.json`) and the
pantry staples (`data/pantry_defaults.json`) - are synced from JSON on every
start instead of being inserted by migrations. Eighty-odd curated rows are
unreviewable as SQL, and every typo fix would need a new file.

## Core tables

The tables most of the app reads, and how they connect. Nearly every table also
carries `user_id`; those links to `users` are drawn only where they matter, to
keep the picture readable.

```mermaid
erDiagram
    users ||--o{ daily_log : "checks in"
    users ||--o{ attribute_scores : "scored on"
    users ||--o{ daily_scores : "scored on"
    users ||--o{ xp_transactions : earns
    users ||--o{ daily_xp : "rolls up to"
    users ||--|| user_profile : has
    users ||--o{ workout_sessions : logs
    workout_sessions ||--o{ exercise_sets : contains
    exercises ||--o{ exercise_sets : "performed as"
    users ||--o{ food_entries : logs
    foods ||--o{ food_entries : "eaten as"
    foods ||--o| recipes : "a dish is a food"
    recipes ||--o{ recipe_ingredients : uses
    users ||--o{ pantry_items : keeps
    foods ||--o{ pantry_items : "kept as"
    users ||--o{ lifestyle_days : records
    learning_areas ||--o{ learning_topics : groups
    learning_topics ||--o{ learning_sessions : "studied in"
    habits ||--o{ habit_completions : "answered in"
    goals ||--o{ tasks : "broken into"
    users ||--o{ ai_conversations : "talks to Pulse"
    ai_conversations ||--o{ ai_messages : contains
    ai_conversations ||--o{ ai_proposals : queues
    ai_actions ||--o{ ai_action_entities : touched

    users {
        int id PK
        text username
        int is_active
        int session_version
    }
    daily_log {
        int user_id FK
        text date
        real completion_pct
        text payload_json
    }
    xp_transactions {
        int user_id FK
        text date
        text source
        int xp
    }
    foods {
        int id PK
        int user_id "NULL for library foods"
        text category
        real kcal_per_100g
    }
    food_entries {
        int user_id FK
        text date
        text meal
        int food_id FK
        real grams
    }
    pantry_items {
        int user_id FK
        int food_id FK
        int is_default
        int hidden
    }
```

## Every table, by area

The migration that created each table is in brackets. Columns added later are
noted where they change what a table means.

### Accounts and security

| Table | Holds |
|---|---|
| `users` [001] | Account and password hash (`is_admin` dropped [043]: admins are not users); later `leaderboard_opt_out` [018], `is_active` [019], `is_synthetic` for the test cohort [024], `session_version` [030], `deletion_requested_at`, `purge_after` and `last_export_at` for self-service deletion and export [036], `time_zone`, the one zone everything local reads (NULL means America/New_York) [039], `email_verified_at`, set when the address in `email` was confirmed by link [040]; confirmed addresses are unique, case-insensitively [041]. `selected_path` and `custom_path_items` are vestigial |
| `user_profile` [004] | Body stats, activity level, nutrition, sleep and step targets; extended by onboarding state [009], training days [010], study minutes [005] and `weight_unit` [021] |
| `login_attempts` [018] | Failed sign-ins per username and IP, for throttling across workers |
| `invite_codes` [023] | Admin-generated, single-use registration codes; `created_by_name` records the admin [043] |
| `account_requests` [040] | "Request an account" submissions: name, email, note, status, and the invite code an approval created. Pruned 90 days after a decision. `decided_by_name` records the admin [043] |
| `email_outbox` [040] | Every email, rendered when queued and sent by the sender thread: kind, sender, recipient, status, attempts, `dedupe_key`. Bodies holding a link or code are blanked once sent |
| `email_tokens` [040] | SHA-256 of each confirm or reset link, with its purpose, address, expiry and use |
| `email_preferences` [040] | Per account: the weekly letter `off`, `notice` or `full`, and product news on or off. No row means notice and on |
| `email_suppressions` [040] | The do-not-send list: bounces, complaints and admin blocks. Outlives accounts |
| `email_campaigns` [040] | Product news an admin sent: subject, body, recipient count, `created_by_name` [043] |
| `admins` [042] | The admin center's accounts (not users): password hash, Fernet-encrypted TOTP secret and last accepted step, email, the one enrolled device's certificate fingerprint, and when it was enrolled [044] |
| `admin_sessions` [042] | Admin sessions by token hash, bound to a device fingerprint; idle, absolute and step-up times; revocation |
| `admin_audit` [042] | Every admin write and refusal: who, action, target, redacted detail, outcome, IP |
| `admin_login_attempts` [042] | Failed admin sign-ins by username, IP and reason (device, password, code, step-up) |
| `email_requests` [041] | Throttle log for confirmation resends and forgotten-password requests; IPs stored only as an HMAC. Rows older than a day are dropped |
| `schema_migrations` | The migration ledger |

### Daily check-in, scores and progression

| Table | Holds |
|---|---|
| `activities` [001] | One row per check-in submission; streaks and "days logged" count distinct dates here |
| `daily_log` [002] | The per-day check-in record a calendar cell maps to: completion, self-rating, the submitted payload |
| `attribute_scores` [002] | Time series of the eight attributes, one row per user, day and attribute, with status and confidence |
| `daily_scores` [002] | Daily performance and discipline scores |
| `xp_transactions` [008] | The per-action XP ledger, rebuilt per day so daily caps are exact |
| `daily_xp` [001] | One row per user per day, now a rollup of the ledger that the leaderboard reads |
| `achievements` [008] | The achievement catalogue (synced from `achievements.py`) |
| `user_badges` [001] | Which achievements each user unlocked, and when |
| `user_tutorials` [037] | The first-run tour: last step seen, and when it was finished, skipped, or its Pulse step done. Read by the Technology achievements |
| `milestones` [001] | Snapshots written by the retired classic dashboard; kept as history, no longer written |

See [SCORING.md](../progression/SCORING.md), [XP.md](../progression/XP.md) and
[GAMIFICATION.md](../progression/GAMIFICATION.md).

### Habits and goals

| Table | Holds |
|---|---|
| `habit_groups` [006] | Groupings of habits |
| `habits` [006, rebuilt in 011] | The shared daily survey (`user_id` NULL, `is_core`) plus each person's own extras, with schedules and attribute weights |
| `habit_completions` [006] | One answer per user, habit and day (unique key fixed in 012) |
| `habit_imports` [006] | Marker for the one-time Paths import; kept, no longer written |
| `goals`, `goal_milestones`, `goal_habits` [007] | Goals, their checkpoints, and the habits that serve them |
| `tasks` [007] | To-dos, optionally under a goal |

See [HABITS.md](../workspaces/HABITS.md).

### Training

| Table | Holds |
|---|---|
| `exercises` [003] | The library (synced from `data/exercises.json`) plus each person's own; `movement_pattern` [015] |
| `routines`, `routine_exercises` [003] | Saved workout plans |
| `workout_sessions` [003] | One logged workout |
| `exercise_sets` [003] | Every set in a workout |
| `body_measurements` [003] | Weight and body measurements over time |

See [TRAINING.md](../workspaces/TRAINING.md).

### Nutrition and lifestyle

| Table | Holds |
|---|---|
| `foods` [004] | The library (synced from `data/foods.json`), each person's own foods, and dishes; units and measures added in 013 and 016 |
| `recipes`, `recipe_ingredients` [004] | A dish and what goes into it. Each recipe owns a `foods` row, so a dish is logged like any other food; `instructions` [020], `cuisine` [034] |
| `food_entries` [004] | What was eaten, by date and meal, in grams |
| `pantry_items` [034] | The inventory: which foods a person keeps at home. Default staples are hidden rather than deleted, so the seeder never adds them back |
| `pantry_seeded` [034] | Which version of the staples list each account has received |
| `sleep_entries` [004] | Sleep, keyed to the wake date |
| `lifestyle_days` [004] | One row per day: water, steps, sunlight, mood, stress, energy, journal |

See [NUTRITION.md](../workspaces/NUTRITION.md).

### Learning

| Table | Holds |
|---|---|
| `learning_areas`, `learning_topics` [005] | What a person studies, in two levels |
| `learning_sessions` [005] | Logged study time, with focus and difficulty |
| `study_plans`, `study_plan_items` [029] | A plan from a start date to an end date, with weekly items pointing at topics. A plan never counts as study by itself |

See [LEARNING.md](../workspaces/LEARNING.md).

### Weekly letter

| Table | Holds |
|---|---|
| `weekly_posts` [022] | One weekly review per user per week: the snapshot it was written from, and the report |
| `weekly_review_runs` [025] | One row per week the Sunday job ran, with counts [026] |
| `weekly_review_accounts` [039] | Per account and week: whether its letter is written, and retry state. Letters go out at 8 AM Sunday in each account's own zone |
| `job_leases` [025] | Which worker holds a background job's lease. Used by the Sunday reviews, the Pulse notes and the account purge |

See [BOOKS-AND-FEED.md](../workspaces/BOOKS-AND-FEED.md).

### Pulse

| Table | Holds |
|---|---|
| `ai_conversations`, `ai_messages` [020] | Conversations (general, or a day's check-in) and their messages |
| `ai_proposals` [020] | Actions Pulse queued, waiting for a tap or already applied |
| `ai_usage` [020] | One row per model request: model, tokens, estimated cost. The spend ledger; it holds no content and is kept when an account is deleted |
| `ai_actions`, `ai_action_entities` [027] | Every applied action and the rows it created or changed, for Undo and for measuring corrections |
| `ai_suggestions` [028] | Recipes Pulse suggested, held server-side until one is picked; `saved_id` [029] |
| `ai_traces` [031] | One row per turn: route and tier, tools in order, latency, tokens, cost, outcome and thumbs feedback. No message content |
| `ai_memories` [032] | What Pulse remembers about a person: kind, text, source (said, inferred, manual), status (confirmed, suggested, dismissed) |
| `ai_memory_scans` [032] | Which finished conversations were already read for memories |
| `journal_fts` [032] | FTS5 index over `lifestyle_days.journal`, kept in step by triggers, so "what did I write about stress" is a text search |
| `pulse_notes` [033] | Notes Pulse leaves unasked; one per kind per person per local day. Deleted two days after they expire (a day's notes at its end, a wrap-up a day later, a goal two) |
| `pulse_preferences` [033] | Per-person note settings, times and quiet hours. Its `time_zone` column is no longer read; `users.time_zone` replaced it [039]. No row means the defaults |
| `push_subscriptions` [033] | Web Push endpoints, one per browser or installed app |
| `oauth_clients` [035] | Apps (Claude, ChatGPT) that registered themselves to connect over MCP. Secrets hashed |
| `oauth_codes` [035] | One-use authorization codes from the consent page, hashed, with their PKCE challenge |
| `oauth_grants` [035] | Connections a person approved: app, scope, the `session_version` they were made under, last used, revoked |
| `oauth_tokens` [035] | Access and refresh tokens, hashed, under a grant |

`ai_actions.via` [035] names the connected app that made a change; NULL is Pulse.
See [ASSISTANT.md](../pulse/ASSISTANT.md), [PULSE_NOTES.md](../pulse/PULSE_NOTES.md)
and [MCP.md](../pulse/MCP.md).

### Outside the database

Nothing. The checklist templates that used to live in `artifacts/paths/` moved
into SQL in R6 (migration 011), and the per-user JSONL copy of each check-in in
`artifacts/checklists/` stopped being written in v2.3.2. See
[ARCHITECTURE.md](ARCHITECTURE.md).

## How the planned entities landed

The redesign planned its entities up front and let each phase create only what
it used - an empty table is a liability, not a head start. All of them have now
landed, some under different names:

| Planned | Became | Migration |
|---|---|---|
| `UserProfile`, `UserPreferences` | `user_profile`, plus `pulse_preferences` for notes | 004, 009, 033 |
| `DailyLog`, `AttributeScore`, `DailyScore` | `daily_log`, `attribute_scores`, `daily_scores` | 002 |
| `Workout`, `WorkoutSession`, `Exercise`, `ExerciseSet`, `BodyMeasurement` | `routines`, `workout_sessions`, `exercises`, `exercise_sets`, `body_measurements` | 003 |
| `Food`, `FoodEntry`, `Recipe`, `RecipeIngredient`, `SleepEntry`, `LifestyleDay` | `foods`, `food_entries`, `recipes`, `recipe_ingredients`, `sleep_entries`, `lifestyle_days` | 004 |
| `LearningArea`, `LearningTopic`, `LearningSession` | `learning_areas`, `learning_topics`, `learning_sessions` | 005 |
| Paths | `habit_groups`, `habits`, `habit_completions` | 006, 011 |
| Goals and tasks | `goals`, `goal_milestones`, `goal_habits`, `tasks` | 007 |
| `XPTransaction`, `Achievement` | `xp_transactions`, `achievements` (`user_badges` kept for unlocks) | 008 |
| `Notification` | `pulse_notes` and `push_subscriptions`, with delivery | 033 |

### Two deliberate non-tables

`UserLevel` and `Streak` are computed, not stored. A stored streak counter is a
value that can disagree with the log it summarises; deriving it from the logged
days means it can't. The same applies to levels, which `calculate_level()`
derives from total XP.

### The Paths system's fate

**Done in R6.** Paths became `habit_groups` + `habits` + `habit_completions`,
and 011 then retired the four hero Paths for one shared daily survey.

The conversion kept `load_user_paths()`'s payload identical so the SPA kept
working, and carried the existing string ids across as `slug` so
`daily_log.path_id` was never orphaned.

The import was lazy and per-user, recorded in `habit_imports` so it ran exactly
once - without that marker, removing a path would be undone on the next load by
re-importing the original file. Completions were backfilled from `daily_log`'s
snapshots rather than the JSONL files, matched by name. See
[HABITS.md](../workspaces/HABITS.md).

## Time-series

The app has to answer "what was my discipline score six months ago" and "how much
stronger am I than in March". That rules out tables that only hold current values.

`attribute_scores`, `daily_scores`, `body_measurements`, `sleep_entries` and
`lifestyle_days` are all written per day - one row per user per day, so history is
the default rather than something that has to be reconstructed.

`DailyNutrition` was planned as a per-day totals table and deliberately not
built. Totals are summed from `food_entries` on read instead, so correcting a
food corrects every day that used it. A stored total would be a second copy that
could disagree with the entries it summarises - the same reasoning that keeps
`Streak` and `UserLevel` derived. The inventory follows the same rule:
`pantry_items` points at a `foods` row rather than copying its macros, so a meal
logged from the inventory is the same `food_entries` insert as any other.

## Ownership and deletion

Every user-owned row carries `user_id`, and every query filters by it.

Foreign keys are declared but not enforced: connections never turn on
`PRAGMA foreign_keys`, so `ON DELETE CASCADE` and `SET NULL` clauses do not
fire. Deleting an account therefore removes the user's rows table by table, in
`account_data.purge_user_data`. That function reads the list from the schema
rather than from a hand-kept tuple: every table with a `user_id` column, plus
the child tables in `CHILD_TABLES` that hang off a parent the person owns
(`exercise_sets`, `routine_exercises`, `recipe_ingredients`, `goal_habits`,
`ai_messages`, `ai_action_entities`). Every other table must be listed in
`SHARED_TABLES`, and `tests/test_account_deletion.py` fails if one is not. A new
table with a `user_id` column is therefore deleted and exported without anybody
remembering to add it.

Two operational ledgers stay because they hold no content: `ai_usage` keeps its
rows for the admin cost report, and `ai_traces` keeps its rows with `user_id`
set to NULL.

The data export ("Download my data", `data_export.py`) reads the same list
through `account_data.collect_user_data`, minus credential-like columns and the
OAuth token and code tables, so what can be deleted and what can be downloaded
never disagree.

### Deletion is two steps

1. **Request** (`POST /api/account/delete`): `is_active = 0`,
   `deletion_requested_at` set, and `purge_after` set 30 days on. Sessions and
   connected apps are cut, and the rows stay as the recovery snapshot. The
   username stays taken.
2. **Purge**, after `purge_after`: the hourly `account_purge` job in
   `account_api.py` calls `app.purge_account`, the same code as the admin's
   immediate delete.

Restoring (by the owner from the recovery page, or by an admin) clears both
columns and sets `is_active = 1`. "Pending deletion" always means
`is_active = 0 AND deletion_requested_at IS NOT NULL`, which keeps it distinct
from an admin's suspension.
