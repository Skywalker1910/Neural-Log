# Training

The workout workspace: an exercise library, set-by-set logging, routines, and the
analytics built on top. This is also the first feature that feeds the attribute
engine with *measured* data rather than self-report - see
[SCORING.md](../progression/SCORING.md) for what that changes.

## Motivation

Before R3 the only thing Neural Log knew about your training was whether you had
ticked a checkbox labelled "Workout". That is enough to notice you showed up, and
nothing else. It cannot tell a 20-minute walk from a heavy squat session, cannot
notice you have not trained legs in a month, and cannot tell you what you lifted
last time - the single most useful thing a training app can put in front of you
mid-session.

R3 adds the grain that was missing: the individual set. Everything else here -
volume trends, muscle balance, personal records, the Strength and Stamina and
Agility scores - is derived from that one table.

## The data model

Six tables, created in `migrations/003_training.sql`.

| Table | Grain | Notes |
|---|---|---|
| `exercises` | one exercise | Shared library (`user_id IS NULL`) plus per-user custom entries |
| `routines` | one plan | Archived, never deleted |
| `routine_exercises` | one planned exercise | Ordered by `position`, with target sets/reps |
| `workout_sessions` | one performed session | `routine_id` nullable - most sessions are improvised |
| `exercise_sets` | **one set** | The grain of the whole feature |
| `body_measurements` | one metric on one day | Context only; deliberately not scored |

Three decisions worth recording:

**Sessions are not unique per day.** Unlike the daily checklist, there is no
`UNIQUE(user_id, date)` on `workout_sessions`. A morning lift and an evening run
are two sessions, and forcing them into one row would either lose data or require
merging logic that nothing asked for.

**The library uses partial unique indexes.** SQLite treats `NULL`s as distinct,
so a plain `UNIQUE(user_id, slug)` would happily allow ten rows of
`barbell-bench-press` in the shared library. Two partial indexes instead:

```sql
CREATE UNIQUE INDEX idx_exercises_library_slug ON exercises (slug) WHERE user_id IS NULL;
CREATE UNIQUE INDEX idx_exercises_user_slug ON exercises (user_id, slug) WHERE user_id IS NOT NULL;
```

**Routines are archived, not deleted.** `workout_sessions.routine_id` points at
them, and deleting a routine must not erase the history of having trained it.

## The exercise library

136 exercises ship in `data/exercises.json` - 113 strength, 13 cardio, 10
mobility, 83 of them beginner-accessible. Each carries a primary muscle,
secondary muscles, equipment, difficulty, whether it is compound, step-by-step
instructions, and a movement pattern.

`scoring/library.py` syncs the file into the database on startup and returns
`(added, updated, archived)`. An exercise removed from the file is **archived, not
deleted** - someone may have logged sets against it, and their history has to
survive a library edit.

### Where you browse it

The library has its own page, `/training/library`, with search and filters by
category and muscle, so you can look something up without starting a workout
you did not want. `/training/book` shows the same library as a book, a chapter
per primary muscle, with each exercise's instructions and demonstration.

### Demonstrations are drawn, per movement pattern

The illustrated demonstrations everyone has seen on a gym poster belong to
whoever drew them, and the third-party exercise GIF libraries are the same
pictures with the same owner. So none ship. Instead
`components/training/ExerciseAnimation.tsx` draws an SVG figure moving between
two poses, keyed to the exercise's **movement pattern** (migration 015) rather
than to the exercise. A barbell bench press, a dumbbell press and a machine chest
press are one movement with three pieces of equipment; seventeen patterns cover
the library, and a new exercise inherits its animation by naming its pattern.
`exercises.media_url` stays empty, reserved for a real per-exercise clip if one
is ever licensed.

## Logging a set

The logging screen is the part you use standing in a gym holding a phone, so it
optimises for that:

- **Previous performance in the header.** "Last time: 82.5×8, 82.5×7, 85×6 · best
  85kg×6", from `/api/exercises/<id>/history`.
- **The current session is excluded from its own history.** Pass
  `?exclude_session=<id>` - otherwise reopening a saved session quotes it back at
  you as "last time", and reports today's lift as your all-time best before you
  have beaten anything.
- **Two kinds of "best".** `heaviest_set` and `best_volume_set` are both returned,
  because 82.5kg × 6 and 80kg × 8 are each the better set depending on what you
  are asking, and conflating them under one label is misleading.
- **New sets inherit the previous set's load**, because most sets repeat the one
  before - the unit included.
- **The weight column header is a kg/lb toggle**, because that is where you are
  already looking when you wonder what the number means.
- **Warm-ups are marked, not hidden.** They are real work, but they are excluded
  from volume, from records and from the scoring signal - counting them would let
  a warm-up week outscore a working one.
- **A row you never typed into is not a set.** Routine-seeded sessions open with a
  row per planned set; empty rows are excluded from the counters and are never
  saved.

### The rest timer

Driven by a target timestamp, not by decrementing a counter on an interval.
Browsers throttle timers in background tabs and phones lock mid-set, so a counter
would drift or freeze. Comparing against a stored end-time means the timer is
correct the moment you look at it again, however long the tab was asleep.

## Kilograms and pounds

`exercise_sets.weight_unit` has stored a unit per set since R3. The reason is in
that migration: plates are kilograms in one gym and pounds in another, and
somebody who switches must not have last year's log silently reinterpreted.

What was missing is that nothing could write anything but kilograms, and almost
nothing read the column.

### Where the unit is chosen

| Level | What it decides | Where |
|---|---|---|
| Account | What a new set starts as | Settings, `user_profile.weight_unit` |
| Exercise | What this exercise's sets mean today | The toggle on its card |
| Set | What this row *is*, forever | `exercise_sets.weight_unit` |

The toggle is per exercise rather than per session because a barbell in
kilograms and a machine stack in pounds is an ordinary session, not an edge case.
It is not per set, because you do not reload the bar in a different unit between
set two and set three, and a toggle on every row is a decision on every row.

The account preference exists so that somebody who lifts in pounds is not picking
it forever - and eventually forgetting once, and recording a 225 kg bench press.

**Weights are stored exactly as entered and converted only on read.** Changing
the preference changes what the next number means. It never touches a stored one.

### The bug this uncovered

`scoring/producers.py` converted, so the Strength attribute was always right.
Nothing else did:

| Read path | Was | Now |
|---|---|---|
| `workout_sessions.total_volume` | `SUM(weight x reps)` raw | Summed in kg |
| Heaviest set | `ORDER BY weight DESC` | Ordered in kg, reported as lifted |
| Best volume set | `weight * reps` raw | Compared in kg |
| Volume per muscle group | `SUM(weight x reps)` raw | Summed in kg |
| Personal records | `MAX(weight)` | Ranked in kg, reported as lifted |

None of it could fire while nothing could enter pounds. All of it would have
fired the moment the toggle shipped: volume inflating 2.2x on the Training page
and the Analytics chart, and a 135 lb bench outranking a 100 kg one in the
records table - with the attribute correct underneath, and every number looking
plausible.

The factor lives once, in `scoring/units.py`, in the shape Python needs and the
shape SQL needs. `tests/test_training_api.py` has a case per row of that table;
before the fix, five of them fail.

## Routines

A routine is a plan: a named, ordered list of exercises with target sets and reps.
Starting a session from one inherits its name and pre-fills the exercises with
empty inputs.

The plan is never persisted as training data. Only what you actually lift is
saved, and so only that is scored - a routine you never performed contributes
nothing to any attribute.

Editing a routine replaces its exercise list wholesale rather than diffing
positions. A routine is a handful of rows the client always sends in full, and a
replace cannot leave the order half-applied.

Routines are built on the Training page (`RoutineEditor.tsx`) or with Pulse.
"Build me a push routine" asks for the split with a tap card if it was not said
(push, pull, legs, upper, lower, full body), then the model picks three to ten
exercises with target sets and reps. Every name must resolve to a catalogue
exercise, so Pulse cannot save a routine around an exercise the app does not
know. It is saved as an applied action with Undo, through
`assistant/planning.py`, into the same `routines` tables the page uses.

## Logging with Pulse

"I did bench 3x8 at 80 kg and some rows" becomes a `propose_workout` card: a
session with its sets, editable before Save. On apply it is written the same way
the page writes one: weights stored exactly as entered with their unit, warm-ups
excluded from the session totals, then a rescore for that date. Pulse finds
exercises with `search_exercises`, offers a picker with `present_workout_picker`,
and removes a session with `propose_delete`. See
[ASSISTANT.md](../pulse/ASSISTANT.md).

## The 7-day window

A workout or a body measurement can be corrected for a week after its date and
is then fixed. `locks.py` enforces it on every write, from the page and from
Pulse; the page shows the same rule so it never offers an edit the server would
refuse. Routines are plans, not records, and are never locked. See
[HISTORY-AND-LOCKS.md](HISTORY-AND-LOCKS.md).

## Analytics

`/api/training` composes the whole dashboard in one response, for the same reason
`/api/home` does: five queries would mean five independent loading states.

| Panel | Window | Measure |
|---|---|---|
| Volume trend | Last 30 training days | Volume per training day |
| Muscle balance | Last 30 days | **Working sets**, not volume |
| Personal records | All time | Heaviest working set per exercise |
| Recent sessions | Last 8 | Sets and volume |

Balance is measured in sets because a set of calf raises and a set of squats are
comparable as training stimulus in a way their kilogram totals are not. Ordering
a muscle-balance chart by volume would put squats at the top of every chart ever
drawn and say nothing.

Body measurements are recorded and shown but **not scored**. They are context for
the numbers above, not behaviour - and rewarding a bodyweight number would reward
the wrong thing.

## How training reaches the attributes

`scoring/producers.py` is the seam. It converts sets into the same
`(attribute, ratio)` shape the checklist produces, so the engine blends them
without knowing where either came from.

```
set_contribution(row)  ->  one set becomes (attribute, magnitude)
training_ratios(...)   ->  trailing window, pro-rated target
blend(...)             ->  measured + self-reported, weighted
```

Four rules matter:

1. **Measured data outweighs self-report** 3:1 (`measured_weight` /
   `self_report_weight`).
2. **Self-report alone is capped at 0.5** for Strength, Stamina and Agility. At
   the original 0.75 ceiling the app paid you to lie: ticking "Workout" scored 75,
   while honestly logging a light week scored 62. The breakeven is `(4C−1)/3` -
   67% of target at C=0.75, but 33% at C=0.5. A test asserts every level of real
   training beats claiming it.
3. **The first training day is pro-rated.** Measuring one day against a full
   week's target scored a genuine session at 27%, which reads as a punishment for
   starting. The target now scales to the observed window.
4. **The weekly volume target scales with how often you train** (R10). It used to
   be a flat 12,000 kg×reps for everyone, which asks someone on a deliberate
   twice-a-week programme to produce a four-day week's work - they then score
   permanently low for executing their plan perfectly. That is the engine
   measuring the *plan* rather than the adherence.

   The target is `per_session_strength_volume × training_days_per_week`, clamped
   to 2-6 days. Undeclared falls back to four days, which reproduces the old
   12,000 exactly, so **nobody's history moved when this shipped**.

   Part of the denominator therefore comes from something you declared, and that
   is not a departure: the opportunity denominator has always been partly
   declared - the questions you are asked each evening decide which attributes
   have a checklist denominator at all. The clamp is what closes the obvious hole, because without a floor
   "I train once a week" would turn a single session into a free 100.

   Cardio and mobility stay absolute. They are weekly time budgets, not
   per-session work products - how many days you lift says nothing about how many
   minutes of cardio a week is a reasonable ask.

Mobility work is what unlocks Agility - it was `locked` before R3 because nothing
fed it.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/exercises` | Library, filterable by `q`, `category`, `muscle` |
| GET | `/api/exercises/<id>/history` | Previous performance; `?exclude_session=<id>` |
| GET POST | `/api/workouts` | List recent sessions; start one |
| GET PUT DELETE | `/api/workouts/<id>` | Load, save sets, remove |
| GET POST | `/api/routines` | List; create |
| GET PUT DELETE | `/api/routines/<id>` | Load; update; archive |
| GET | `/api/training` | The dashboard, composed |
| GET POST | `/api/measurements` | Body metrics; upserts per (date, metric) |

## How it's built

```mermaid
flowchart LR
  subgraph UI["SPA"]
    tpage["Training dashboard<br/>[pages/Training.tsx]"]
    session["Workout session<br/>[pages/WorkoutSession.tsx]"]
    lib["Library and book<br/>[ExerciseLibrary.tsx, ExerciseBook.tsx]"]
    parts["Picker, rest timer, routines<br/>[components/training/]"]
  end
  subgraph API["Flask"]
    tapi["Training API<br/>[training_api.py]"]
  end
  subgraph Pulse["Pulse"]
    ttools["Workout tools<br/>[assistant/tools.py]"]
    plan["Routine builder<br/>[assistant/planning.py]"]
  end
  subgraph Logic["Modules"]
    locks["7-day window<br/>[locks.py]"]
    units["kg and lb<br/>[scoring/units.py]"]
    sync["Library sync<br/>[scoring/library.py]"]
    prod["Set to attribute<br/>[scoring/producers.py]"]
    recompute["Rescore<br/>[app.py recompute_after_change]"]
  end
  subgraph DB["SQLite"]
    ex[("exercises")]
    ws[("workout_sessions,<br/>exercise_sets")]
    rt[("routines,<br/>routine_exercises")]
    bm[("body_measurements,<br/>user_profile")]
  end
  json[/"data/exercises.json"/]
  tpage --> tapi
  session --> tapi
  lib --> tapi
  parts --> tapi
  tapi --> locks
  tapi --> units
  tapi --> ex
  tapi --> ws
  tapi --> rt
  tapi --> bm
  tapi --> recompute
  recompute --> prod
  prod --> units
  json --> sync --> ex
  ttools --> ws
  ttools --> ex
  ttools --> plan
  plan --> rt
```

- **SPA.** `pages/Training.tsx` is the dashboard (stats, volume trend, muscle
  balance, records, recent sessions, routines, body measurements).
  `pages/WorkoutSession.tsx` is the set logger at `/training/<id>`, with
  `ExercisePicker`, `RestTimer` and the demonstration components from
  `components/training/`. The library and the book have their own routes.
- **Flask.** Everything lives in `training_api.py` as a blueprint. The auth
  decorator, database helper and `recompute_after_change` are injected at
  registration rather than imported, so the module never imports `app` - the
  test suite swaps modules per test, and importing `app` there would bind to
  whichever copy loaded first.
- **Scoring.** Saving or deleting a session calls the injected recompute for that
  date, which rebuilds attribute scores (through `scoring/producers.py`) and then
  XP. Every volume figure goes through `scoring/units.py`.
- **Pulse.** `search_exercises`, `present_workout_picker`, `propose_workout`,
  `start_routine` and `propose_routine` live in `assistant/tools.py`; the
  routine is written by `assistant/planning.py`. Pulse writes are proposals
  applied with Undo, and respect the same lock.

## Deleting data

Deleting a session recomputes the attributes without it. This needed an explicit
fix: `recompute_scores()` returned early when a user had no training data left,
which orphaned the derived rows and left Strength frozen at its last value
forever. `_prune_orphaned_scores()` now removes derived rows whose source is gone.
