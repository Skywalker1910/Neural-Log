# XP and achievements

The per-action XP ledger: what earns, what cannot be farmed, and how
achievements report progress. Attribute scoring is a different system with
different goals; see [SCORING.md](SCORING.md). Streaks, levels and the
leaderboard are in [GAMIFICATION.md](GAMIFICATION.md), and the architecture with
diagrams is in [README.md](README.md).

## Motivation

XP had only ever come from the daily checklist. R3 through R6 added training,
nutrition, lifestyle, learning, habits and goals, and **not one of them awarded
anything**. You could log a two-hour workout and a three-hour study session and
earn nothing unless you also ticked a checkbox, while the leaderboard ranked
your friends on exactly that number.

`daily_xp` could not be extended to fix it. One opaque total per day cannot say
where the XP came from, cannot be audited when a number looks wrong, and cannot
express "this was capped" or "this was a claim rather than evidence". R7 replaced
it with a ledger.

## The ledger

`xp_transactions` is one row per awarded action, and is the authority for total
XP (`xp.total_xp`). Each row records the date, the source (`checklist`,
`training`, `learning`, `nutrition`, `lifestyle` or `badge`), a `source_key`
unique within the day, a human-readable reason, the base XP, the streak
multiplier, the final XP, `capped_from` if a cap reduced it, and whether it was
**measured** or **claimed**.

`daily_xp` is still written as a per-day rollup, because the leaderboard reads
it. Its `base_xp` column keeps its pre-ledger meaning, the checklist's base only;
see "Bugs worth remembering" below.

### A day is rebuilt, not appended to

Every award path recomputes a whole `(user, date)` in `xp.recompute_day` and
replaces that day's rows.

This is not laziness; it is what makes the daily caps correct. A cap is a
statement about a day, and applying one while inserting rows one at a time means
each insert has to know what the rest of the day already holds. Rebuilding
sidesteps the whole class of bug, exactly as `recompute_scores` does for
attributes, and makes re-saving a workout idempotent for free.

Achievement awards are the exception: they are never rebuilt, because an unlock
is one-off and a rebuild that dropped it would un-pay it.

The rebuild runs after a check-in (`award_daily_xp`) and after any workspace
write (`recompute_after_change`, injected into the training, nutrition, learning
and onboarding blueprints and into Pulse's actions). Writes to days older than
the 7-day edit window are refused first, so the past cannot be re-priced by
editing it; see [../workspaces/HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).

## The two rules the rates serve

### Evidence beats a claim

Logging real work pays full. The checklist pays **40%** (`EVIDENCE_DISCOUNT`) on
any day that also holds a measured award, because the logged work is already
being paid for that behaviour and paying twice is what would make claiming as
good as doing. The reason on the row names the sources that triggered the
discount.

Not zero: filling in the checklist is still the daily ritual the whole app is
built around, and zeroing it would punish people for doing it.

This is the same principle as the scoring engine's self-report ceiling, applied
to XP.

### Farming is pointless, not merely difficult

Every source has a **floor** and a **daily cap**:

| Source | Earns | Floor | Daily cap |
|---|---|---|---|
| Checklist | 10 per weight point of each completed item | none | 150 |
| Training | Per session: 4 per working strength set, 0.5 per cardio minute, 0.6 per mobility minute (at least 2 minutes a set) | one working (non-warm-up) set | 80 |
| Learning | Per session: 5 per 10 minutes, plus 8 for a block of 50 minutes or more | 10 minutes | 60 |
| Nutrition | 8 for the day's food, 10 for calories within 10% of target, 8 for meeting protein | 3 logged items | 40 |
| Lifestyle | 8 for a night, 8 for sleeping your target, 6 for the water target, 10 for the step target | a 2-hour night | 40 |

Targets come from your profile, resolved through the same nutrition resolver the
adherence producer uses, so "hit your calorie target" means the same thing to XP
and to Discipline. Where no target is set, sleep, water and steps fall back to
8 hours, 2.5 L and 8,000.

Caps are applied largest award first within a source, so the marginal action is
the one that loses value. Then a whole-day ceiling of 300 before the streak
multiplier scales every award down proportionally, so no single source is
singled out for an overage they all contributed to. Twelve workouts in a day earn
one day's training cap, and the ledger records `capped_from` so "you hit the
training cap" is visible rather than an unexplained number.

The streak multiplier (+2% a day, up to +50%) is applied after the caps, to every
award except achievements.

Achievement XP is deliberately uncapped: it is one-off by definition, and a cap
would mean unlocking two in a day silently discarded one.

Every rate, floor and cap lives in `xp_config.py`, separate from
`scoring/config.py` on purpose.

## The level curve

`LEVEL_CURVE_FACTOR * (level - 1) ** LEVEL_CURVE_EXPONENT`, both in
`xp_config.py`. R7's brief asked for it to be tunable; the defaults (50 and 2)
reproduce the original hard-coded `50 * (level - 1) ** 2` exactly, and a test
pins that, so nobody's level moved when it shipped. The table is in
[GAMIFICATION.md](GAMIFICATION.md).

## Reading it back

- `GET /api/gamification/ledger`: recent entries, XP by source over the last
  `days`, the evidenced vs claimed split, the total, and the caps. The
  Achievements page draws "Where your XP came from" and its "% evidenced" figure
  from this, and shows the ten most recent rows as "Recent XP".
- `GET /api/gamification/ledger/entries`: one page of the ledger, newest first,
  for the XP ledger dialog behind "View more". It uses keyset paging on
  `(date, id)` rather than OFFSET, so each page reads only its own rows however
  far back the reader has scrolled, and a row written meanwhile cannot shift a
  page. `from` and `to` bound the dates, inclusive. The dialog loads ten rows,
  then twenty at a time as the reader scrolls.

Each row shows its reason, a "capped, would have been N" note where a cap bit,
and a "claimed" badge on self-report.

## Achievements

### Why they are data, not lambdas

The Phase 2 badges were eight dicts each carrying a `check(ctx)` callable. That
decides earned-or-not and nothing else; in particular it cannot say **how close
you are**, because a lambda returning `False` tells you nothing about the
distance to `True`.

An unlock UI that cannot show progress is just a list of things you do not have.
So an achievement is now a **metric name and a threshold**. Earned is
`ctx[metric] >= threshold`, and progress falls out of the same two numbers for
free. Tiers become nearly free too: bronze, silver and gold versions of one idea
are the same metric at three thresholds.

### The catalogue

40 achievements across eight categories, each with a tier and an XP reward:

| Category | Achievements |
|---|---|
| Consistency | First Steps (first check-in, 10), One Week Strong (7-day streak, 25), Consistency Master (30-day streak, 100), Century Club (100 days, 150), Path Finder (a custom Path, 15), Perfectionist (a 100% day, 30) |
| Mastery | Leveling Up (level 5, 40), Double Digits (level 10, 100), Receipts (1,000 measured XP, 50), Finisher (a goal achieved, 40) |
| Training | Rack Pulled (first workout, 15), Regular (25 workouts, 60), Iron Habit (100 workouts, 150), Six Figures (100,000 kg volume, 120) |
| Learning | Opened the Book (first session, 15), Ten Hours Deep (10 h, 50), Hundred Hours (100 h, 150) |
| Lifestyle | Lights Out (first night, 10), Well Rested (30 nights, 60), On Your Feet (step target on 10 days, 30) |
| Nutrition | Weighed and Measured (first day of food, 10), Tracked a Month (30 days, 60), Home Cook (first dish built from ingredients, 20) |
| Pulse | Said and Done (first change through Pulse, 10), Told, Not Typed (a meal, 10), Snap and Log (a plate photo, 15), Spoken Sets (a workout, 15), Check-in Chat (the daily check-in, 15), Noted (a memory saved, 10), Planned Ahead (a study plan saved, silver, 25), Fluent (50 changes, silver, 50), Second Nature (250 changes, gold, 120) |
| Technology | Shown Around (finished the app tour, 20), First Conversation (finished the Pulse tutorial, 15), Within Reach (Pulse notifications on a device, 10), Hello, Claude (connected Claude, 25), Hello, ChatGPT (connected ChatGPT, 25), Multi-platform (connected both, silver, 50), Remote Control (first change from a connected app, silver, 30), From Anywhere (25 changes from connected apps, gold, 80) |

Pulse and connected-app badges read `ai_actions`, one row per applied change.
`via IS NULL` is Pulse inside the app and counts toward Pulse; a row with `via`
set came from Claude or ChatGPT and counts toward Technology. An undone change
(`status = 'undone'`) counts toward neither. The connection badges count any
`oauth_grants` row for that app, revoked or not, so disconnecting later does not
make "you connected Claude" untrue. The tour badges read `user_tutorials`
(migration 037): `completed_at` for the tour, `pulse_completed_at` for the Pulse
tutorial; a database without that table reads as "not yet".

Technology is where badges for new features go. Adding one is a metric in
`build_context` and an entry in `CATALOGUE`; `sync_catalogue` stores it at the
next start, so no migration is needed.

The catalogue is code in `achievements.py`, synced into the `achievements` table
at startup by `sync_catalogue`. An entry dropped from the code is archived, not
deleted, because `user_badges` rows point at its code.

### How unlocking works

`build_context` gathers every metric in one pass, `evaluate` inserts newly
earned codes into `user_badges`, and `app.evaluate_badges` pays each one's XP
into the ledger with `xp.award_achievement` and refreshes that day's rollup.
Evaluation runs on the check-in, after every workspace recompute (after the XP
rebuild, because the level achievements test a total it just changed), and after
a manual rebuild. It also runs after a Pulse turn or a confirmed proposal is
applied, after Claude or ChatGPT is issued its first tokens, and after a write
over MCP: each applier's recompute runs before its `ai_actions` row exists (and
before an MCP write is marked `via`), so without these the Pulse and Technology
badges would wait for the next save. `app.evaluate_badges` is injected into
`assistant_api`, `mcp_auth` and `mcp_server` at init, and called through
`achievements.evaluate_quietly`, which logs a failure instead of raising: the
change is already saved, and an unlock is never worth failing the request. Goals have no recompute, so "Finisher" unlocks at the next
evaluation triggered by any other write.

`GET /api/gamification/summary` returns the whole catalogue through
`with_progress`, each entry earned or with its current value, threshold and
fraction, so a locked one can say "18 of 30 nights".

### Metrics share the XP floors

A three-minute study session earns no XP, so it must not unlock "logged your
first study session" either. The context queries read the same constants from
`xp_config`, so the two systems cannot disagree about what counts as a session, a
night, or a workout.

This was a real bug: before it was fixed, a workout containing only a warm-up
unlocked "Rack Pulled" while earning nothing.

One metric does not yet follow your profile: "On Your Feet" counts days at 8,000
steps or more, the default target, rather than your own step target.

### Legacy codes are preserved

`user_badges` rows reference these codes. The original eight keep theirs exactly;
renaming one would silently un-earn it for everyone who had it.

## Historical data

Two separate operations, and the distinction matters.

**The backfill** (`xp.backfill_from_daily_xp`) runs automatically at startup and
is idempotent. It writes historical `daily_xp` rows into the ledger, because the
ledger became authoritative and every day earned before R7 would otherwise stop
counting and everyone's level would drop. Each historical day becomes one
`checklist` entry, since that is honestly all the old schema knew.

**The rebuild** (`scripts/rebuild_xp.py`) is deliberately manual. Past activity
earning nothing while identical activity tomorrow earns 16 is unfair, but paying
history at today's rates moves levels and reorders the leaderboard. That is a
choice to make deliberately, not a migration side effect. It takes `--user` or
`--all`, and `--dry-run` reports without writing.

It evaluates achievements afterwards. It did not at first, and the result was a
catalogue showing "Logged your first workout" as locked, reading **"7 of 1"**:
the progress was right and the unlock had simply never been triggered, because
unlocking happens on the write paths and a rebuild is not one.

## Bugs worth remembering

**The rollup fed itself.** `_write_rollup` wrote the day's full base into
`daily_xp.base_xp`, which `recompute_day` reads back when no checklist figure is
passed. A workout's XP was summed into the column, read back as a *checklist*
award on the next rebuild, and survived deleting the workout, reappearing
relabelled. `daily_xp.base_xp` keeps its pre-R7 meaning: the checklist's base,
not the day's.

**The leaderboard would have under-reported.** Badge XP is written after the day
has been rebuilt, so `daily_xp` was short by exactly the unlock. Ledger said 94,
rollup said 84. The rollup is now refreshed whenever something unlocks.

**Rebuilding history stamped today's streak on every past day.** A day earned
during a ten-day run should keep that multiplier.
`calculate_current_streak(conn, user_id, as_of=date)` takes the day being scored;
only the display call sites ask about today.
