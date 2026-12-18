# Attribute scoring

How daily behaviour becomes the eight character attributes on the radar. XP,
levels and achievements are a separate system with different goals; see
[XP.md](XP.md) and [GAMIFICATION.md](GAMIFICATION.md). How the two fit together,
with diagrams, is in [README.md](README.md).

## Motivation

The product brief asks for RPG-style attributes, and it also says:

> Do NOT simply generate arbitrary scores. Design an extensible scoring engine
> where scores are derived from measurable user behavior.

Those two pulled against each other when the engine was first built. The only
behavioural data Neural Log had then was a daily checklist; workouts, sleep,
meals and study sessions arrived later, in R3, R4 and R5. Deriving a *Stamina*
number from a yes/no checkbox, or an *Agility* number from nothing at all, is
exactly the arbitrary scoring the brief forbids.

So the engine is built to say "I don't know" out loud, and every workspace that
arrived later plugged evidence into it rather than changing what a score means.

## The opportunity denominator

The core rule:

```
attribute score = earned credit / available credit
```

Available credit comes *only* from sources that actually feed that attribute: a
checklist item that resolves to it, or a workspace that measures it. An attribute
nothing feeds has a denominator of zero, so it is **unobserved** rather than
0/100.

This one decision does a lot of work:

- It is what makes it honest to show an attribute as unobserved instead of
  guessing.
- It removes the need for artificial score ceilings on the measured side. Logged
  workouts *enlarge Strength's denominator*, so someone who only ticks a checkbox
  naturally sits lower than someone who also logs real training, without the
  number quietly changing meaning underneath the user.

## The four statuses

An attribute never silently becomes a number. It reports one of:

| Status | Meaning | Shows |
|---|---|---|
| `locked` | No data source exists yet | The phase that unlocks it |
| `unobserved` | Nothing you log feeds it | A prompt to add a relevant item or workspace |
| `calibrating` | Observed on fewer than 3 days | "needs N more days" |
| `active` | A real score | 0-100 plus a confidence that reaches 1.0 at 14 days |

Which attributes can reach `active` depends on what you actually log:

| Attribute | Evidenced by | Measured by producer |
|---|---|---|
| Discipline | Checklist, sleep schedule consistency, water, calorie and protein adherence | `sleep_ratios`, `adherence_ratios` |
| Knowledge | Checklist, study minutes | `learning_ratios` |
| Strength | Checklist, logged strength sets | `training_ratios` |
| Stamina | Checklist, logged cardio, steps | `training_ratios`, `steps_ratios` |
| Agility | Checklist, logged mobility work | `training_ratios` |
| Recovery | Checklist, sleep duration | `sleep_ratios` |
| Consistency | Showing up for the daily check-in | `consistency_from_log_dates` |
| Focus | Checklist, the depth of study blocks | `learning_ratios` |

`locked` is empty (`LOCKED_UNTIL = {}`): every attribute has a data source. It
is kept as a mechanism for any attribute added before the phase that feeds it,
because reporting such an attribute as `unobserved` would read as "your Path is
missing something" rather than "this does not exist yet".

## Resolving a checklist item to attributes

Three tiers, most explicit first (`engine.resolve_item_attributes`):

1. **Explicit override**: an `attributes` map on the item.
2. **Icon vocabulary**: `ICON_ATTRIBUTES` in `scoring/config.py` (`workout` feeds
   Strength 0.6 / Stamina 0.4, `code` feeds Knowledge 0.7 / Focus 0.3, and so
   on).
3. **Keyword match** on the item name, for items left on the default icon. First
   match wins, so the more specific patterns come first.

An item matching none of these feeds **nothing**. It is not swept into a
catch-all, because that would manufacture signal out of an unclassifiable item.

## Graded credit

XP treats any answer as complete (`_item_is_completed` in `app.py`). Attributes
do not, because "woke at 05:00" and "woke after 07:30" are not the same
behaviour:

| Item type | Credit |
|---|---|
| `yes-no` | 1.0 for yes, 0.0 for no |
| `time` | Graded down the option ladder: 1.0 / 0.8 / 0.55 / 0.3 |
| `text` | 1.0 if answered |
| `rating` | Never: self-reflection, not an action |

XP deliberately keeps its binary behaviour so existing totals stay stable; only
attributes use the graded scale.

## Time model

Scores are an exponentially weighted moving average with a **7-day half-life**,
not a flat window. The brief asks for two things that sound contradictory:

> avoid punishing one missed day too aggressively

> when consistency drops, the relevant metrics should reflect it

A half-life gives both. Measured on real numbers: ten solid days with today
missed still reads 86; four days logged and then five days of silence falls to
34.

Scores are materialised per day using only the history available up to that
day, so the series answers "what was my Discipline in March" honestly rather
than projecting today's numbers backwards.

Consistency is anchored to **today**, not to your last check-in. Otherwise
someone who logged four days and then vanished for a week would still read as
perfectly consistent, because the gap would be invisible. It counts check-in
days only: a workout is not a substitute for logging the day.

## Measured signals

Each workspace adds a *producer* in `scoring/producers.py` that turns its own
rows into the same `{date: {attribute: (ratio, weight)}}` shape. The scoring core
never learns what a workout or a meal is.

| Producer | Feeds | Shape |
|---|---|---|
| `training_ratios` | Strength, Stamina, Agility | Trailing 7-day window against weekly targets |
| `sleep_ratios` | Recovery (duration), Discipline (schedule consistency) | Per night; consistency over 14 nights, from 3 nights |
| `steps_ratios` | Stamina | Trailing 7-day window against the step target |
| `adherence_ratios` | Discipline | Per day, against your own water, calorie and protein targets |
| `learning_ratios` | Knowledge (minutes), Focus (block depth) | Trailing 7-day window against the weekly study target |

**Why sleep is per-night and the rest are windowed.** Training, steps and study
use a window because a rest day is not a failure. Sleep is the opposite: you
cannot bank it, and a night you did not get is a real gap in recovery on that
day.

**Strength follows how often you train.** Its weekly target is 3,000 kg x reps
per session times your declared training days (default 4, bounded to 2-6), read
per date so a past day is judged against what applied then. A flat weekly figure
would ask someone on a deliberate twice-a-week programme for a four-day week's
volume. Cardio (90 min) and mobility (30 min) stay absolute weekly budgets.
Exercise category overrides the muscle map: a mobility movement for the
hamstrings is Agility work.

**Calories are a two-sided band.** Within 10% of the target is a hit, and
overshooting is as much a miss as undershooting. Protein is one-sided:
exceeding it is not a failure.

**Focus measures the shape of study time, not its total.** Sessions less than 15
minutes apart are joined into one block, and depth is the duration-weighted mean
block length, `sum(d^2) / sum(d)`: for a random minute of study, how long was
the block it belonged to. A 120-minute block plus a 5-minute one scores 115, not
the plain mean's 62. A 50-minute block counts as fully deep, and Focus stays
silent until the window holds 30 minutes of study. Knowledge is pro-rated by how
much of the window has history, so a first study day is not measured against a
full week.

Targets come from your profile, resolved per date; the config holds the
defaults (8 h sleep, 8,000 steps, 2.5 L water, 300 study minutes a week).

**Overlapping producers are averaged, not overwritten.** Two feed Discipline and
two feed Stamina. `merge_measured()` combines them by weight and keeps the total
weight, so an attribute evidenced by two independent measurements outweighs one
evidenced by a single measurement. A plain dict update would have let whichever
producer ran last silently win.

## Blending, and the self-report ceiling

`producers.blend` combines a day's checklist ratio with its measured ratio for
the same attribute:

- **Both exist**: a weighted average, measured 3 to self-report 1. Evidence
  dominates, but the ticked box is not thrown away.
- **Only self-report, on a measurable attribute**: capped at
  `self_report_ceiling` (0.5). The top of the scale is reserved for evidence,
  because the app cannot tell a hard session from a claim about one.

`MEASURABLE_ATTRIBUTES` is Strength, Stamina, Agility, Recovery, Knowledge and
Focus. Two deliberate exclusions:

- **Discipline is not capped**, despite its measured signals. The daily checklist
  is already direct evidence of discipline, so sleep consistency and adherence
  are *additional* evidence rather than the only possible evidence. Capping it
  would punish someone for not using a workspace.
- **Consistency has nothing to cap**: no checklist item feeds it.

The ceiling is 0.5 rather than something higher for a reason that is arithmetic,
not taste. With `measured_weight` 3, an unevidenced claim worth C is only beaten
by real logging once that logging reaches `(4C - 1) / 3` of the target: 67% at
C=0.75, but 33% at C=0.5. A ceiling of 0.75 meant honestly logging a light week
scored *lower* than claiming a perfect one and logging nothing. An app that
punishes honest logging is worse than one that does not measure at all, and
`test_logging_modest_training_always_beats_logging_nothing` asserts the incentive
points the right way.

## What is deliberately never scored

Mood, stress, energy, sleep quality and body measurements are recorded and
charted but never feed an attribute.

The first four are self-reported *feelings* rather than behaviour. Scoring them
would be dishonest in the same way an unevidenced "I trained" is, and worse: it
would pay you to report feeling good. Body weight is a measurement, but it is an
outcome rather than an action, and rewarding it would reward the wrong thing.

Protein intake feeds Discipline, as adherence to a target you set, never
Strength. Eating protein is not training.

Goals do not feed attributes either. A goal is an intention plus a number you
type in; the habits underneath it are already scored.

## The daily score

`daily_scores` also holds a composite for each day: 60% checklist completion and
40% Consistency, renormalised over the parts that have a number, so a user whose
Consistency is still calibrating is not scored as if it were zero. It sits beside
that day's Discipline score. `get_daily_scores` reports `daily_score` as `None`
on any day without a check-in, because a stored 0 cannot be told apart from a day
answered entirely "No".

## When scores are recomputed

`scoring.record_day` writes a check-in's raw facts and an item snapshot to
`daily_log`; `scoring.recompute_scores(from_date)` rebuilds `attribute_scores`
and `daily_scores` from that date onward. It runs after every check-in, and after
every workout, meal, sleep, lifestyle or study write through
`recompute_after_change`. Profile, onboarding and recipe edits rebuild every
date. Days whose only source data was deleted have their derived rows pruned, so
deleting a workout cannot leave Strength crediting training that no longer
exists. Writes older than the 7-day edit window are refused before any of this
runs; see [../workspaces/HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).

## Configuration

Every constant lives in `scoring/config.py`: the attribute list, the icon,
keyword, muscle and category maps, and the `ScoringConfig` dataclass (half-life,
calibration thresholds, credit ladders, targets, windows, blend weights,
daily-score weights). Nothing outside that module hard-codes a scoring number,
so tuning means editing one file and bumping `ENGINE_VERSION` in
`scoring/engine.py`.

Derived rows are stamped with that version, so a recomputed row can be told
apart from an original, and recomputing never touches `daily_log`.

## Extending it

`scoring/engine.py` is pure functions over plain dicts: no database, no Flask,
no import of `app`. A new producer emits the same shape from its own data and is
registered in `store.recompute_scores`; the aggregation, statuses, confidence
and radar need no changes.

Two things a new producer must get right, because both have already been got
wrong here:

1. **Include your dates in `all_dates`.** A day whose only entry is a meal still
   has to appear in the series, or it silently vanishes from every score.
2. **Say nothing before your first observation.** Back-filling zeroes invents a
   history of not doing the thing, and the EWMA then carries that invented past
   forward for a fortnight.
