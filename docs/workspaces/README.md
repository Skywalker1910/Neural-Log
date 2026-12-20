# Workspaces

Neural Log is a set of workspaces, one per part of a day: what you did, ate,
slept, studied and planned. Each one records its own kind of entry and
otherwise shares everything: one login, one database, one scoring engine, one
edit window and one assistant. This page is the map. Each workspace has its own
doc for the detail.

## Why one platform

A workout, a meal and a study session look like three apps. They are kept in
one because the interesting questions cross between them. Did sleep move
training? Is the daily score up because of the check-in or because of real
logging? A shared platform also means every log follows the same rules: a day
with no record is unobserved rather than zero, a log settles after 7 days, and
logging anything rescores the attributes and XP the same way.

## The workspaces

| Workspace | What it is for | Pages | Doc |
|---|---|---|---|
| Home and Today | Home is the summary of your day. Today is the evening check-in: the shared survey questions, plus your own. | `/`, `/today` | [HABITS.md](HABITS.md) for the survey; [SCORING.md](../progression/SCORING.md) for the daily score |
| Training | Exercise library, set-by-set workout logging, routines, body measurements and the exercise book | `/training`, `/training/:id`, `/training/library`, `/training/book` | [TRAINING.md](TRAINING.md) |
| Nutrition | Meals by day, foods, recipes and dishes, the pantry inventory (category tiles), and the recipe book | `/nutrition`, `/nutrition/book` | [NUTRITION.md](NUTRITION.md) |
| Lifestyle | Sleep, water, steps, mood, and the journal | `/lifestyle`, `/lifestyle/journal` | [NUTRITION.md](NUTRITION.md) (Lifestyle shares its blueprint) |
| Learning | Areas, topics, timed study sessions and weekly study plans | `/learning`, `/learning/plans`, `/learning/areas` | [LEARNING.md](LEARNING.md) |
| Goals and habits | Goals with milestones, tasks, and habits with their own schedules and streaks | `/goals` | [HABITS.md](HABITS.md) |
| Analytics | Trends over 7 days to all time, an adherence heatmap and attribute movement | `/analytics` | [ANALYTICS.md](ANALYTICS.md) |
| History | "See all" for every kind of log, and the 7-day edit lock | `/history/:kind` | [HISTORY-AND-LOCKS.md](HISTORY-AND-LOCKS.md) |
| Books and the weekly feed | The exercise, recipe and journal books, the Library shelf, and The Weekly Letter written every Sunday at 8 AM in your time zone | `/library`, `/feed` | [BOOKS-AND-FEED.md](BOOKS-AND-FEED.md) |
| Onboarding, Profile, Settings | The first-run flow that sets targets, your profile, and your account settings | `/welcome`, `/profile`, `/settings` | [ONBOARDING.md](ONBOARDING.md) |
| Achievements | Levels, badges and the leaderboard | `/achievements` | [GAMIFICATION.md](../progression/GAMIFICATION.md), [XP.md](../progression/XP.md) |
| Help and the walkthrough | A searchable help guide, and the first-run tour that spotlights the features used most | `/help` | [HELP-AND-TOUR.md](HELP-AND-TOUR.md) |

Pulse, the assistant, is not a workspace of its own. It is a panel available on
every page that can read and, with your confirmation, write to most of the
workspaces above. See [ASSISTANT.md](../pulse/ASSISTANT.md).

## How they share the platform

```mermaid
flowchart TB
  subgraph SPA["React SPA [frontend/src/pages]"]
    pToday["Home, Today<br/>[Home.tsx, Today.tsx]"]
    pWork["Training, Nutrition, Lifestyle, Learning<br/>[Training.tsx, Nutrition.tsx, Lifestyle.tsx, Learning.tsx]"]
    pGoals["Goals<br/>[Goals.tsx]"]
    pRead["Analytics, History, Feed<br/>[Analytics.tsx, History.tsx, Feed.tsx]"]
    pSetup["Welcome, Profile, Settings<br/>[Welcome.tsx, Profile.tsx, Settings.tsx]"]
    pPulse["Pulse panel<br/>[components/assistant]"]
  end

  subgraph BP["Flask blueprints"]
    bCore["Check-ins, home, XP, leaderboard<br/>[app.py, survey_api.py]"]
    bLog["Logging<br/>[training_api.py, nutrition_api.py, learning_api.py]"]
    bPlan["Plans<br/>[goals_api.py, habits_api.py]"]
    bRead["Read-only and weekly<br/>[analytics_api.py, history_api.py, feed_api.py]"]
    bSetup["Setup<br/>[onboarding_api.py]"]
    bPulse["Pulse<br/>[assistant_api.py, pulse_api.py, memory_api.py]"]
  end

  subgraph Shared["Shared modules"]
    support["Auth wrapper, ownership check<br/>[api_support.py]"]
    locks["7-day edit window<br/>[locks.py]"]
    recompute["Rescore: attributes, then XP<br/>[app.py recompute_after_change, scoring/]"]
    xp["XP and achievements<br/>[xp.py, achievements.py]"]
  end

  db[("SQLite")]

  pToday --> bCore
  pWork --> bLog
  pGoals --> bPlan
  pRead --> bRead
  pSetup --> bSetup
  pPulse --> bPulse

  bCore & bLog & bPlan & bRead & bSetup & bPulse --> support
  bCore & bLog --> locks
  bPulse --> locks
  bCore & bLog & bSetup & bPulse --> recompute
  recompute --> xp
  bRead -.->|"Pulse reuses the analytics metrics"| bPulse
  bCore & bLog & bPlan & bRead & bSetup & bPulse --> db
  recompute & xp --> db
```

What the shared modules do:

- **`api_support.py`.** Blueprints never import `app.py`. `app.py` hands each
  one its `login_required` at registration, and `deferred()` applies it at
  request time. `owns()` checks that a referenced row belongs to the caller.
- **`locks.py`.** Every write to a dated log checks the 7-day window and
  answers 423 past it. Plans (goals, tasks, habits, recipes, routines) are
  never locked. See [HISTORY-AND-LOCKS.md](HISTORY-AND-LOCKS.md).
- **`recompute_after_change` in `app.py`.** It is injected into the blueprints
  whose writes are evidence: training, nutrition and lifestyle, learning,
  onboarding, the survey and Pulse. It rebuilds attribute scores through
  `scoring/`, then XP and achievements. Goals and habits deliberately do not
  get it: a plan is an intention, not evidence. See
  [SCORING.md](../progression/SCORING.md) and [XP.md](../progression/XP.md).
- **SQLite.** One file, one schema, migrations under `migrations/`. See
  [DATA-MODEL.md](../architecture/DATA-MODEL.md).

## Where Pulse plugs in

Pulse sits beside the workspaces rather than inside them, and goes through the
same rules they do:

- **Writes are proposals.** Pulse queues a card, you confirm it, and only then
  is the row written. The same edit window applies at queue time and at confirm
  time, and Undo is refused once a touched day has locked.
- **Writes rescore.** A confirmed meal, sleep or workout calls the same
  `recompute_after_change` as if you had typed it in.
- **Numbers come from code.** Trend and comparison answers reuse
  `analytics_api.METRICS`, so Pulse and the Analytics page agree on every
  figure.
- **The weekly letter.** The Sunday review is written by the assistant's model
  but stored and served by the feed. See [BOOKS-AND-FEED.md](BOOKS-AND-FEED.md).

For the rest of the system (deployment, security, the frontend design system),
see [ARCHITECTURE.md](../architecture/ARCHITECTURE.md).
