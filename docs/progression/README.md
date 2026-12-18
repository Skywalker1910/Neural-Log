# Progression

How a logged day turns into the numbers that tell you how you are doing: the
eight attributes on the radar, XP and levels, streaks, and achievements.

## Motivation

Neural Log asks for a lot of logging. Something has to give that effort back,
and the obvious answer, a points system, is also the easiest one to get wrong.
Points that can be farmed reward farming. Scores built from nothing reward
claiming. Both teach people to game the app instead of using it.

So progression is split into two systems that answer different questions, and
each is built so the honest way to use the app is also the way that scores best:

- **Attributes** answer "how am I actually doing?" They are derived only from
  measurable behaviour, say "I don't know" when there is no evidence, and reserve
  the top of the scale for logged work over ticked boxes.
  See [SCORING.md](SCORING.md).
- **XP** answers "what did I earn for showing up?" Every source has a daily cap
  and a floor, logged work pays more than a claim about it, and every award is a
  ledger row that can be audited. See [XP.md](XP.md).

Streaks, levels, achievements and the leaderboard sit on top of XP. Their rules
are in [GAMIFICATION.md](GAMIFICATION.md).

The two systems never feed each other. A high Strength score earns no XP, and a
pile of XP moves no attribute.

## Where the code lives

| Piece | File | What it owns |
|---|---|---|
| Scoring constants | `scoring/config.py` | The eight attributes, the item resolver maps, every weight and threshold (`ScoringConfig`) |
| Scoring core | `scoring/engine.py` | Pure functions: item resolution, graded credit, EWMA aggregation, statuses, Consistency |
| Measured producers | `scoring/producers.py` | Training, sleep, steps, adherence and learning signals, `merge_measured`, `blend` |
| Scoring persistence | `scoring/store.py` | `record_day` (raw facts to `daily_log`) and `recompute_scores` (derived rows) |
| XP constants | `xp_config.py` | Rates, floors, per-source caps, the day ceiling, streak multiplier, level curve |
| XP ledger | `xp.py` | `recompute_day`, caps, the `daily_xp` rollup, achievement awards, ledger reads |
| Achievements | `achievements.py` | The 23-entry catalogue, its sync, the progress context, unlocking |
| Edit window | `locks.py` | The 7-day lock every log write checks |
| Glue and routes | `app.py` | Streaks, checklist XP, `recompute_after_change`, `evaluate_badges`, the gamification, attribute and leaderboard endpoints |
| Rebuild tool | `scripts/rebuild_xp.py` | Manual, opt-in re-pricing of history at today's rates |

`scoring/` never imports `app`, and every function in `scoring/store.py` and
`xp.py` takes its connection as an argument, so the test suite can swap
databases per test and the engine stays reusable.

## From a logged day to the screen

```mermaid
flowchart LR
  subgraph In["A logged day"]
    CK["Daily check-in<br/>[app.py record_checklist_day]"]
    WS["Workout, meal, sleep, study, profile<br/>[training_api.py, nutrition_api.py,<br/>learning_api.py, onboarding_api.py]"]
    PU["Pulse actions<br/>[assistant/tools.py]"]
    LK{"Within 7 days?<br/>[locks.py]"}
  end

  subgraph Sc["Attributes [scoring/]"]
    RD["record_day to daily_log<br/>[scoring/store.py]"]
    SIG["Checklist signals, graded credit<br/>[scoring/engine.py]"]
    PR["training, sleep, steps,<br/>adherence, learning ratios<br/>[scoring/producers.py]"]
    BL["merge_measured + blend<br/>[scoring/producers.py]"]
    AG["EWMA, status, confidence<br/>[scoring/engine.py]"]
    AS[("attribute_scores<br/>daily_scores")]
  end

  subgraph Xp["XP [xp.py, xp_config.py]"]
    STK["calculate_current_streak<br/>[app.py]"]
    RC["recompute_day: awards,<br/>caps, multiplier"]
    TX[("xp_transactions")]
    DX[("daily_xp rollup")]
  end

  subgraph Ach["Achievements"]
    EV["evaluate_badges<br/>[app.py, achievements.py]"]
    UB[("user_badges")]
  end

  subgraph Out["API and SPA"]
    API["GET /api/home, /api/attributes,<br/>/api/gamification/*, /api/leaderboard<br/>[app.py]"]
    UI["Radar, top bar and LV ring,<br/>Profile, Achievements, XP ledger<br/>[frontend/src]"]
  end

  CK --> LK
  WS --> LK
  PU --> LK
  LK -->|yes| RD
  LK -->|yes| PR
  RD --> SIG --> BL
  PR --> BL --> AG --> AS
  LK -->|yes| RC
  STK --> RC --> TX
  RC --> DX
  TX --> EV --> UB
  EV -->|achievement XP| TX
  AS --> API
  TX --> API
  DX --> API
  UB --> API
  API --> UI
```

Every write path converges on the same two rebuilds. The check-in goes through
`score_checklist_day`; everything else goes through `recompute_after_change`,
which `app.py` injects into the workspace blueprints at registration and into
Pulse's action layer, so a day logged in chat scores exactly like one logged on
a page.

### The check-in path

`PUT /api/days/<date>` and Pulse's check-in both call `record_checklist_day`,
which writes the `activities` row (the streak's source of truth), appends the
JSONL audit trail, and then runs `score_checklist_day`:

1. `compute_completion_percent` works out weighted completion on the server. A
   client's figure is never trusted.
2. `award_daily_xp` computes the checklist's base XP, reads the streak as of that
   date, rebuilds the day through `xp.recompute_day`, commits, and evaluates
   achievements.
3. `scoring.record_day` snapshots the items as they were that day into
   `daily_log`, and `habits.record_completions` writes the per-habit index in the
   same transaction.
4. `scoring.recompute_scores(from_date=date)` rebuilds the attribute series from
   that date onward.

### The workspace path

`recompute_after_change(conn, user_id, date=None)` runs three steps in a fixed
order:

1. `scoring.recompute_scores(from_date=date)`.
2. `recompute_xp_day` for that date, or for every date with activity when `date`
   is `None`.
3. `evaluate_badges`, last on purpose, because the level-based achievements test
   a total the XP rebuild has just changed.

`date=None` is used when something affects every day at once: editing the
profile (which moves the targets XP and adherence are judged against), finishing
onboarding, or editing a recipe (which changes the macros of every meal logged
with it).

Goals and tasks deliberately get no recompute function. A goal is an intention
plus a number you type in; scoring it would pay you to declare progress. The
"Finisher" achievement still unlocks, at the next evaluation from any other write.

### Recompute after an edit

```mermaid
sequenceDiagram
  autonumber
  participant UI as SPA [frontend/src]
  participant API as training_api.py
  participant L as locks.py
  participant R as app.py recompute_after_change
  participant S as scoring/store.py
  participant X as xp.py
  participant A as achievements.py

  UI->>API: PUT /api/workouts/{id}
  API->>L: locked_response(workout date)
  alt older than 7 days plus a 1-day time zone grace
    L-->>API: 423, code "locked"
    API-->>UI: 423, nothing written
  else still editable
    API->>API: write sets, commit
    API->>R: recompute(conn, user_id, date)
    R->>S: recompute_scores(from_date=date)
    S->>S: load every source, run producers, blend, EWMA each day from date on
    R->>X: recompute_day(date, streak as of date, targets)
    X->>X: delete the day's non-badge rows, rebuild, cap, apply multiplier
    X->>X: write the daily_xp rollup
    R->>A: evaluate_badges: build_context, evaluate
    A-->>R: newly earned entries
    R->>X: award_achievement, then refresh that day's rollup
    API-->>UI: 200 with the saved workout
    UI->>UI: invalidate training, home and attributes queries
  end
```

The lock is what makes the rebuild safe to run so freely. Scores, streaks, XP
and the weekly reviews are all computed from the log, so a log that could be
rewritten forever would let all of them be rewritten too. A day can be corrected
for seven days after its date (plus a one-day grace for UTC) and is then fixed.
The SPA's routes, Pulse's proposals, its undo and its meal-photo flow all check
the same rule. See [../workspaces/HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).

Because the attribute series is materialised per day using only the history up
to that day, an edit to Tuesday recomputes Tuesday and every day after it, never
the days before.

## Attributes

The eight attributes, in radar-axis order: Discipline, Knowledge, Strength,
Stamina, Agility, Recovery, Consistency, Focus.

Two kinds of signal feed them:

- **Self-report**, from the daily checklist. `engine.extract_signals` resolves
  each item to attributes (explicit override, then icon, then keyword) and gives
  it graded credit.
- **Measurement**, from the workspaces. Five producers in `scoring/producers.py`
  each turn their own rows into `{date: {attribute: (ratio, weight)}}`:
  `training_ratios`, `sleep_ratios`, `steps_ratios`, `adherence_ratios` and
  `learning_ratios`. `merge_measured` averages producers that speak to the same
  attribute, and `blend` combines the result with self-report, measured weighted
  3 to 1, with a 0.5 ceiling on unevidenced claims for measurable attributes.

`engine.aggregate_attribute` rolls each attribute's daily ratios into a 7-day
half-life EWMA and a status: `locked`, `unobserved`, `calibrating` or `active`.
Consistency has its own producer, `consistency_from_log_dates`, anchored to
today. The results land in `attribute_scores` (one row per user, date and
attribute) and `daily_scores` (the composite daily score and Discipline).

Everything is stamped with `ENGINE_VERSION`, and recomputing never touches
`daily_log`, which is what makes "retune the weights and rescore everything"
safe. The full rules are in [SCORING.md](SCORING.md).

`GET /api/attributes` and the `attributes` field of `GET /api/home` always
return all eight, filling any attribute with no row with its honest default, so
the radar's axes never appear and disappear. The radar is `AttributeRadar`, shown
on Home and Analytics.

## XP and levels

`xp_transactions` is one row per awarded action and is the authority for total
XP. `xp.recompute_day` rebuilds a whole `(user, date)`:

1. Gather measured awards: training (per session), learning (per session),
   nutrition and lifestyle (per target met).
2. Add the checklist award, discounted to 40% and marked `claimed` if the same
   day also holds measured evidence.
3. `_apply_caps`: per-source caps, largest award first, then a 300 XP whole-day
   ceiling scaled proportionally. Anything reduced records `capped_from`.
4. Apply the streak multiplier for that date, delete the day's non-badge rows,
   insert the new ones.
5. Write the `daily_xp` rollup, whose `base_xp` keeps its old meaning: the
   checklist's base only.

Achievement XP is written by `award_achievement` as `source = 'badge'` rows
that are never rebuilt and never capped.

The level curve is `LEVEL_CURVE_FACTOR * (level - 1) ** LEVEL_CURVE_EXPONENT`
(50 and 2), computed by `xp.compute_level`, which returns the level, the XP into
it, and the XP the next level needs.

Two operations touch history:

- `xp.backfill_from_daily_xp` runs at every startup and is idempotent. It seeds
  the ledger with pre-ledger `daily_xp` days so nobody's total dropped when the
  ledger became authoritative.
- `scripts/rebuild_xp.py` re-prices history at today's rates. It is manual on
  purpose, because it moves levels and reorders the leaderboard. It calls
  `recompute_xp_day` for every date with activity and then `evaluate_badges`.

Rates, caps and the reasons for them are in [XP.md](XP.md).

## Achievements

`achievements.py` holds the catalogue as data: each entry is a metric name and a
threshold, plus a category, a tier and an XP reward. That shape is what lets a
locked achievement say "18 of 30 nights" instead of sitting greyed out.

- `sync_catalogue` runs at startup and upserts the catalogue into the
  `achievements` table. An entry dropped from the code is archived, never
  deleted, so nobody's unlock is orphaned.
- `build_context` gathers every metric in one pass. Its queries use the same
  floors as XP, so a session too short to earn XP cannot unlock anything either.
- `evaluate` inserts newly earned codes into `user_badges`. `app.evaluate_badges`
  then pays each one's XP into the ledger and refreshes that day's rollup.
- `with_progress` returns the whole catalogue with progress for
  `GET /api/gamification/summary`.

Evaluation happens on the check-in, after every workspace recompute, and after
a manual rebuild.

## Streaks

A streak is consecutive calendar days with a daily check-in: distinct dates in
`activities`, which only `record_checklist_day` writes. Logging a workout
without checking in does not extend it.

`calculate_current_streak(conn, user_id, as_of=None)` reads newest-first and
stops at the first gap, so a streak of n days costs n rows. A streak is still
alive if the latest check-in is today or yesterday. `as_of` exists so XP for a
past day uses the streak that applied on that day.

`calculate_longest_streak` is a display statistic for Home and never affects XP.

The multiplier is +2% per streak day, capped at +50%, and applies to every
non-badge award in the day.

## Leaderboard

`GET /api/leaderboard/overall` and `GET /api/leaderboard/monthly` rank accounts
by summed `daily_xp.total_xp`, ties broken by username, each entry with its level
and current streak. Monthly uses a date range on the server's current month so
the `(user_id, date)` index answers it.

Accounts with `users.leaderboard_opt_out = 1` are removed from the list, not
anonymised, because among a handful of friends a blank row can be named by
elimination. The response carries `viewer_hidden` for the viewer. The toggle is
`PUT /api/user/privacy`, surfaced as "Hide me from the leaderboard" in Settings.
Synthetic accounts are seeded opted out.

**There is no leaderboard screen.** It lived in the classic dashboard, retired
in v2.2.0, and has not been rebuilt in the SPA. The API, the opt-out, and the
`useLeaderboard` hook remain. The cost of the endpoint at scale is measured in
[../operations/BENCHMARKING.md](../operations/BENCHMARKING.md).

## On screen

| Surface | Component | Reads |
|---|---|---|
| Top bar, desktop | `components/layout/TopBar.tsx` | Streak pill, "Level N" with an XP bar |
| Top bar, phone | `components/layout/TopBar.tsx` | The LV ring badge |
| Profile card | `components/ui/ProfileIdentity.tsx` | Level, XP bar, streak, collected count, last three achievements |
| Achievements page | `pages/Achievements.tsx`, `components/gamification/AchievementCard.tsx`, `AchievementEmblem.tsx` | Catalogue with progress, XP by source, evidenced share, Recent XP |
| XP ledger dialog | `components/gamification/XpLedger.tsx` | The full ledger, paged |
| Level-up | `components/gamification/LevelUpCelebration.tsx` | Watches the summary's level |
| Radar | `components/charts/AttributeRadar.tsx` | The eight attributes on Home and Analytics |

**The LV ring.** On a phone there is no room for "Level 24" and a bar, and a
bare number in a circle reads as anything at all. So below the `sm` breakpoint
the top bar shows a 40 px ring labelled "LV" over the level number. The ring
fills toward the next level (never drawn below 2% so it stays visible) and a tap
opens Achievements. Its accessible name spells out the level and the XP to the
next one.

**The profile identity.** `ProfileIdentity` is the tilt card at the top of
Profile: avatar, username, selected Path, level with its progress bar, current
streak and how many achievements are collected. Beside it sit the last three
earned achievements in catalogue order, each linking into Achievements.

**The XP ledger dialog.** Achievements shows the ten most recent awards in a
"Recent XP" card, each with its reason, a "capped, would have been N" note where
a cap bit, and a "claimed" badge for self-report. "View more" opens
`XpLedgerDialog`, which loads nothing until it opens. It reads
`GET /api/gamification/ledger/entries` with keyset paging: ten rows first, then
twenty per page, fetched by an `IntersectionObserver` sentinel as the reader
nears the bottom. The cursor is the `(date, id)` of the last row shown, so a row
written meanwhile cannot shift a page. A sticky From/To date filter narrows it
(the server swaps a reversed range rather than rejecting it), and the end of the
list says so.

**Level-ups** are detected in the shell from the summary rather than from a save
response, since every workspace earns XP. The first load is treated as a
starting point, not a level-up.

A known gap: saving a day and anything Pulse applies refresh the gamification
summary, but the workout, meal, sleep and study mutations invalidate Home and
attributes only. Their XP is in the ledger at once; the top bar, ring and
level-up notice catch up the next time the summary is refetched.

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/gamification/summary` | Total XP, level, XP into level and needed, streak, multiplier, every achievement with progress |
| `GET /api/gamification/ledger` | Recent entries (`limit`, max 200), XP by source over `days` (max 365), evidenced vs claimed split, total, the caps |
| `GET /api/gamification/ledger/entries` | One page: `limit` 1-50, `from`, `to`, `before` cursor; returns `entries` and `next` |
| `GET /api/attributes` | All eight attributes as of `date`, default the latest scored day |
| `GET /api/home` | Level, XP, current and longest streak, multiplier, attributes, 14-day trend |
| `GET /api/leaderboard/<overall or monthly>` | Ranked entries and `viewer_hidden` |
| `PUT /api/user/privacy` | Sets `leaderboard_opt_out` |

The tables behind them are described in
[../architecture/DATA-MODEL.md](../architecture/DATA-MODEL.md), and the system as
a whole in [../architecture/README.md](../architecture/README.md).

## Tests

| Area | Tests |
|---|---|
| Scoring engine and store | `tests/test_scoring_engine.py`, `test_scoring_store.py`, `test_scoring_integrity.py` |
| Producers | `tests/test_training_scoring.py`, `test_nutrition_scoring.py`, `test_learning_scoring.py` |
| XP ledger | `tests/test_xp_ledger.py` |
| Achievements | `tests/test_achievements.py` |
| Streaks, levels, leaderboard | `tests/test_gamification.py` |
| The 7-day lock | `tests/test_edit_lock.py` |
