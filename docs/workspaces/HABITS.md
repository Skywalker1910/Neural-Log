# Habits and Goals

Habits are what you repeat; goals are where they are going; tasks are the
one-off next steps in between. This workspace covers all three, plus the daily
survey the habits live in, and how Pulse sets any of them up from a sentence.
Workout routines, the fourth thing Pulse can plan, live in
[TRAINING.md](TRAINING.md#routines).

## Motivation

The daily check-in is the oldest thing in this app and the one feature used every
single day. It started as four themed checklists ("Paths") stored as per-user
JSON files, loaded and rewritten on nearly every request. A JSON blob has no rows
to group by, so it could not answer the questions that make a habit tracker
worth having:

- How often do I actually do this one?
- Is it due today, or is today a rest day for it?
- What is the streak for this habit alone, not the whole checklist?

Goals then needed somewhere to stand. A goal that cannot point at the behaviour
underneath it is just a note, and the app already has notes.

## From Paths to one shared survey

This happened in two steps, and both are still visible in the code.

**First the storage moved (R6).** Every Path became a `habit_groups` row and
every checklist item a `habits` row, imported lazily from the JSON the first time
a user's paths were loaded and recorded in `habit_imports` so a later edit could
never be undone by re-importing. The string ids were load-bearing (`daily_log`
and every client referenced them) and were carried across as `slug`. The proof
it worked was that the tests that existed before the migration passed against
the new storage without modification.

**Then the Paths went (migrations 011 and 014).** Four heavily overlapping
checklists, one chosen at signup, quietly decided your *scores*: the opportunity
denominator comes from the items you are asked, so one Path never had a Stamina
denominator from the checklist and another never had a Knowledge one, while the
leaderboard ranked those people against each other. One survey for everyone
fixes that: completion percentages become comparable and every attribute has the
same denominator for every person.

### The model now

| Kind of question | `habits` row | Who can change it |
|---|---|---|
| **Core** | `is_core = 1`, `user_id IS NULL` | An admin, and the change applies to everyone |
| **Personal extra** | `is_core = 0`, your `user_id` | You |

`habits.load_survey()` returns the core questions, then your own. A personal
extra behaves exactly as a Path item used to. Refusals are 403 with the reason
spelled out ("that question is part of the shared survey"), not 404: "not found"
would be a lie about a question you can plainly see on your own Today page.

`habits.load_paths()` still returns the old `{paths, selected_path_id}` shape,
now with exactly one entry, because the Today page and Pulse's check-in only
ever used it to find the list of questions. The write half of `/api/paths` and a
wholesale `PUT /api/checklist-items` answer 410 with a pointer to
`/api/survey/questions`, rather than a plausible success that changed nothing.

## Two records, on purpose

`habit_completions` does **not** replace `daily_log.payload_json`, and the
difference is deliberate:

| | `daily_log.payload_json` | `habit_completions` |
|---|---|---|
| What it is | A snapshot of the items as they were that day | One row per habit per day |
| Authority for | Scoring | Streaks, adherence, "12 of the last 14" |
| Why | Makes "retune the weights and rescore everything" safe | A JSON blob cannot be grouped by |

Both are written by the same day save (`record_checklist_day` in `app.py`), in
the same transaction, so they cannot drift. A day answered by talking to Pulse
goes through exactly the same function as a day answered by tapping.

A core question is one row shared by everyone, so every read of
`habit_completions` filters by `user_id` as well as `habit_id`; without it, one
person's adherence would count all accounts' answers.

### What does not get a completion row

Rating items. Rating your day is self-reflection, not a habit you complete; it
has weight 0, it is excluded from XP, it is already stored as
`daily_log.self_rating`, and a streak of "rated my day" would mean nothing.

## Schedules

Every habit starts `daily`, because that is what a check-in question has always
been. Your own can be rescheduled from the Goals page (`HabitScheduler.tsx`).

| Type | Due when |
|---|---|
| `daily` | Every day |
| `weekdays` | Monday to Friday |
| `days` | The weekdays listed in `schedule_days` (Monday = 0) |
| `times-per-week` | Always offerable - see below |

`times-per-week` always answers "yes" to *is it due today*, and that is not a
cop-out. It has no particular day, so the question has no honest answer beyond
"you could do it today". Whether you are **behind** on it is a weekly question,
and `weekly_progress()` answers that against a Monday-to-date week.

An unknown schedule type or junk weekday indices are dropped rather than stored,
so a malformed request cannot leave a habit permanently undue. Core questions
cannot be rescheduled by one person, because that would reschedule them for
everyone.

## Streaks

Two states have to be told apart, and conflating them is the easy mistake:

- **Nothing logged today** - you have not got to it yet. At 09:00 that is the
  normal state, so yesterday is allowed to carry the streak. A counter that reset
  overnight would report a lost streak every single morning.
- **Logged today as "No"** - you answered, and the answer was that you did not do
  it. That breaks the streak today.

## Goals

### Nothing here feeds an attribute

A goal is an intention plus a number you type in. Ticking a milestone is a claim
with nothing behind it, and scoring claims would pay you to declare progress
rather than make it.

This is enforced structurally: `goals_api.py` (like `habits_api.py`) is
registered with **no recompute function**, and a test
asserts that declaring a goal achieved, completing every milestone and closing a
task moves no score at all. Pulse's goal and task appliers deliberately do not
rescore either.

What *is* evidenced is the habits underneath a goal, and those already feed
Discipline through the checklist producer.

### Progress has a source

Most evidenced first, and the UI always says which:

| Source | Where the number comes from |
|---|---|
| `habits` | Linked habits' real completions |
| `milestones` | How many you ticked - self-reported, but at least discrete |
| `metric` | A number you maintain by hand |
| `none` | Nothing to measure |

Linked habits deliberately outrank a typed-in metric. A goal claiming 10 of 10
sessions while the habit behind it was never completed reads 0%, and a test pins
that.

`none` returns `null` rather than 0%. Plenty of real goals ("get better at saying
no") have no number, and inventing 0% would read as failure when the honest
answer is that there is nothing to measure.

**Adherence divides by days elapsed**, not by days the habit was due. Scaling by
the schedule would let a once-a-fortnight habit read as perfect adherence while
the goal went nowhere.

### Statuses

A goal is `active`, `paused`, `achieved` or `abandoned`, in one of six categories
(fitness, learning, lifestyle, career, finance, other), with an optional deadline.

**Abandoned is a status, not a deletion.** Goals you gave up on are the most
informative ones in hindsight. Quietly removing them would leave a history in
which you only ever succeeded.

Reaching `achieved` stamps the date once and keeps it - re-opening and
re-achieving should not rewrite when you first got there.

## Tasks

Deliberately thin: a title, optional notes, an optional due date, a priority
(high, normal, low) and an optional goal. No projects, subtasks or dependencies.
Tasks exist so a goal can carry the concrete next actions that move it, not to
become a task manager. Goals and tasks are plans rather than records, so the
7-day edit lock does not apply to them.

## The Goals page

`/goals` shows four counts (active, achieved, overdue, open tasks), then the goal
cards with their progress bars and deadlines, the task list, and the habits with
their 30-day adherence and streaks. One composed response, `/api/goals/summary`,
feeds the page.

## Planning with Pulse

Pulse can set up each of these from a sentence. Whatever has a fixed next step is
a card the server builds and answers itself; the model is asked only for what
needs judgement. Every save is an applied action with Undo (see
[ASSISTANT.md](../pulse/ASSISTANT.md)).

| You say | Pulse | Model decides |
|---|---|---|
| "I want to run a half marathon" | `start_goal` asks the category and details with cards, then `present_goal` | Milestones and first tasks |
| "Add some tasks for that" | `propose_tasks`; `present_tasks` to tick open ones off | The tasks |
| "I did the report" | `propose_tasks_done` | Which tasks |
| "I'm at 12 km now" | `propose_goal_progress` | The goal and value |
| "Add a meditation habit" | `propose_habit`, or `present_habit_form` if it was vague | Nothing: a question answered yes-no, 1-5 or with a note |
| "Set my protein to 150 g" | `propose_targets`, or `present_targets` as a form | Which targets |

A habit Pulse adds is a personal extra: it joins the end of your evening
questions, phrased as a question ("Meditate 10 minutes" becomes one), and a
rating carries no weight because a rating is never scored. In the SPA this is
currently the way to add a personal question; the survey endpoints below also
accept one directly. At the end of a check-in, `get_open_work` lets Pulse ask
briefly about open goals and tasks, last, because they are commitments rather
than evidence.

## How it's built

```mermaid
flowchart LR
  subgraph UI["SPA"]
    today["Daily check-in<br/>[pages/Today.tsx]"]
    goals["Goals, tasks, habits<br/>[pages/Goals.tsx]"]
    editors["Editors<br/>[GoalEditor.tsx, HabitScheduler.tsx]"]
  end
  subgraph API["Flask"]
    day["Day save and checklist<br/>[app.py]"]
    survey["Survey questions<br/>[survey_api.py]"]
    hapi["Habits API<br/>[habits_api.py]"]
    gapi["Goals API<br/>[goals_api.py]"]
  end
  subgraph Pulse["Pulse"]
    ptools["Check-in and planning tools<br/>[assistant/tools.py]"]
    planning["Goals, habits, routines, targets<br/>[assistant/planning.py]"]
  end
  subgraph Logic["Modules"]
    hstore["Survey, schedules, streaks<br/>[habits.py]"]
    store["Day snapshot and scoring<br/>[scoring/store.py]"]
  end
  subgraph DB["SQLite"]
    habits[("habits")]
    hc[("habit_completions")]
    dl[("daily_log")]
    gl[("goals, goal_milestones,<br/>goal_habits")]
    tasks[("tasks")]
  end
  today --> day
  goals --> gapi
  goals --> hapi
  editors --> gapi
  editors --> hapi
  day --> hstore
  day --> store
  survey --> hstore
  survey --> habits
  hapi --> hstore
  hstore --> habits
  hstore --> hc
  store --> dl
  gapi --> gl
  gapi --> tasks
  gapi --> hc
  ptools -- "check-in" --> day
  ptools --> planning
  ptools --> tasks
  ptools --> gl
  planning --> gl
  planning --> tasks
  planning --> habits
```

- **SPA.** `pages/Today.tsx` answers the survey through `/api/checklist-items`
  and `/api/days/<date>`; `pages/Goals.tsx` with `components/goals/` manages
  goals, milestones, tasks and habit schedules.
- **Flask.** The day save stays in `app.py` (`record_checklist_day`): it writes
  the `daily_log` snapshot through `scoring/store.py` and the per-habit rows
  through `habits.record_completions` in one transaction, then rescores.
  `survey_api.py`, `habits_api.py` and `goals_api.py` are blueprints with the
  auth and database helpers injected. `habits_api.py` and `goals_api.py` get,
  deliberately, no recompute function: a schedule edit or a goal changes nothing
  you actually did.
- **Modules.** `habits.py` is the single home of the survey: loading it, the
  compatibility view, schedules, due-today, weekly progress and streaks. It takes
  an open connection rather than opening its own, because the day save already
  holds one with uncommitted writes.
- **Pulse.** The check-in tools (`get_checkin_plan`, `propose_checkin`) save
  through the same `record_checklist_day`. `get_open_work`, `propose_tasks_done`
  and `propose_goal_progress` update goals and tasks directly; `start_goal`,
  `present_goal`, `propose_tasks`, `propose_habit` and `propose_targets` are
  written by `assistant/planning.py`.

## Data model

| Table | Was | Notes |
|---|---|---|
| `habits` | A checklist item | Core (shared, `user_id IS NULL`) or a personal extra; `slug` is the old uuid; schedule columns |
| `habit_groups` | A Path | Kept for history; personal extras added now have no group |
| `habit_completions` | - | One habit, one person, one day, one answer |
| `habit_imports` | - | Records that a user's JSON was imported |
| `goals` | - | Category, deadline, status, optional metric, accent |
| `goal_milestones` | - | `completed_on` is a date, not a flag |
| `goal_habits` | - | Join table: a habit can serve several goals |
| `tasks` | - | Optional `goal_id`, due date, priority |

Deleting a habit or a goal **archives** it. Completions and milestones point at
them, and deleting would silently rewrite history.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/checklist-items` | Today's questions, in the compatibility shape |
| GET PUT | `/api/days/<date>` | Load or save a day's check-in |
| GET | `/api/paths` | Read-only compatibility view with one path (writes answer 410) |
| GET | `/api/survey` | Core questions, then yours |
| POST | `/api/survey/questions` | Add a personal question (`is_core` needs admin) |
| PUT DELETE | `/api/survey/questions/<id>` | Edit or archive one |
| GET | `/api/habits` | Per-habit adherence and streak over `?days=` (default 30) |
| GET | `/api/habits/due` | What is expected on a date, plus weekly counts |
| PUT | `/api/habits/<id>` | Schedule, name, weight of your own habit (core refused with 403) |
| GET POST | `/api/goals` | List; create |
| GET PUT DELETE | `/api/goals/<id>` | Load; update; archive |
| POST | `/api/goals/<id>/milestones` | Add one |
| PUT DELETE | `/api/milestones/<id>` | Tick, rename, remove |
| GET POST | `/api/tasks` | List; create |
| PUT DELETE | `/api/tasks/<id>` | Update; archive |
| GET | `/api/goals/summary` | The Goals page, composed |

## Operational note

The SQL migration wrote to a database that holds real daily logs. A backup was
taken before running it (`neural_log.db.pre-r6-*.bak`, gitignored). The
existing `*.db` ignore rule did not cover `.bak`, which is now fixed - a
database backup must never end up in version control.
