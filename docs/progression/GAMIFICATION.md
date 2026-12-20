# Gamification

The rules for checklist XP, streaks, levels, badges and the leaderboard. They
started as the Phase 2 spec and are written down so they stay a deliberate
design rather than whatever the code happens to do.

Since R7 the checklist is one XP source among several: training, learning,
nutrition and lifestyle earn too, under daily caps, through the ledger described
in [XP.md](XP.md). Attributes are a separate system, in [SCORING.md](SCORING.md).
The architecture behind all three is in [README.md](README.md).

## Checklist XP

Every checklist item except rating-type ones has a **weight**, 1-5, set per item
in the Path editor. Completing an item on a given day awards `weight * 10` XP
(`XP_PER_WEIGHT_POINT`). What counts as completed (`_item_is_completed` in
`app.py`):

| Item type | Completed when... |
|-----------|--------------------|
| `yes-no`  | the answer starts with "Yes" |
| `time` / `text` / other | any non-empty answer was given |
| `rating`  | never; excluded from scoring entirely (it's self-reflection, not a task) |

The default Paths ship with 3 heavier items (weight 3: workouts, deep
study or practice, project work) and the rest at weight 1 (habits, reflection,
planning), so a fully completed default-Path day is 150 base XP, which is also
the checklist's daily cap. Custom Paths and per-item weights are fully
user-editable.

Two R7 rules change what that base becomes:

- On a day that also holds measured work (a workout, a study session, logged
  food, a night's sleep or a target met), the checklist pays 40% and is marked
  *claimed*. Evidence beats a claim.
- The whole day, across every source, is capped at 300 before the streak
  multiplier.

Completion percent, which drives the Perfectionist badge and the daily score, is
weight-based and computed on the server; a client's figure is never trusted.

Re-saving a day's check-in rebuilds that day's XP from scratch rather than
stacking. The check-in can be edited for 7 days after its date, then it is
locked; see [../workspaces/HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).

## Streaks

A streak is consecutive calendar days with a **daily check-in**. Workouts, meals
and study sessions do not extend it on their own: the streak measures showing
up for the daily log. The streak is still alive while the latest check-in is
today or yesterday.

Home also shows the **longest streak** ever, by the same definition, so the
current streak can never exceed it. It is a display statistic only.

## Streak multiplier

XP scales with your current streak: **+2% per consecutive day, capped at +50%**
(reached at a 25-day streak). Each award's final XP is
`round(base_xp * (1 + multiplier))`. It applies to every source except
achievement XP.

The multiplier for a day is the streak *as of that day*, so editing last
Tuesday uses last Tuesday's streak, not today's.

Missing a day resets the streak to 0 for the next day's multiplier. There is no
additional XP or level penalty for breaking a streak, a deliberate choice: the
goal is to keep people coming back, not to punish an off day.

## Levels

`xp_for_level(n) = 50 * (n - 1)^2` is the cumulative XP required to *reach*
level `n`. Level 1 is the start (0 XP). Early levels come quickly; later ones
need sustained consistency:

| Level | Cumulative XP required |
|-------|------------------------|
| 1     | 0   |
| 2     | 50  |
| 3     | 200 |
| 4     | 450 |
| 5     | 800 |
| 10    | 4050 |

The factor and exponent are `LEVEL_CURVE_FACTOR` and `LEVEL_CURVE_EXPONENT` in
`xp_config.py`, tunable once real usage data says the pacing needs it.

On screen, the level shows as "Level N" with a progress bar in the top bar and
on the Profile card. On a phone the top bar shows an LV ring instead, filling
toward the next level, and a tap opens Achievements. A level-up raises a short
celebration wherever you are, once the gamification summary refreshes (see the
known gap in [README.md](README.md#on-screen)).

## Badges

What Phase 2 called badges are now **achievements**: 40 of them across eight
categories, each a metric and a threshold with a tier and an XP reward, so a
locked one shows how close you are. The full catalogue and its rules are in
[XP.md](XP.md#achievements).

The original eight keep their codes, so nobody's unlock moved:

| Badge | Unlocks when | XP |
|-------|--------------|----|
| First Steps | Logged your first day | 10 |
| One Week Strong | 7-day streak | 25 |
| Consistency Master | 30-day streak | 100 |
| Century Club | 100 days logged | 150 |
| Path Finder | Created a custom Path | 15 |
| Perfectionist | A single day at 100% completion | 30 |
| Leveling Up | Reached level 5 | 40 |
| Double Digits | Reached level 10 | 100 |

Two categories reward using the app itself rather than the life it tracks.
**Pulse** badges count changes made by talking to Pulse (a meal, a plate photo, a
workout, a check-in, a memory, a study plan, 50 and 250 changes). **Technology**
badges cover setting Neural Log up and reaching it from elsewhere: the app tour,
the Pulse tutorial, notifications, connecting Claude, ChatGPT or both, and
logging from a connected app. More technology badges arrive as features do.

Unlocks are evaluated after every check-in, after every workspace write, after a
Pulse change is applied, and when Claude or ChatGPT connects or logs, and are
stored in `user_badges`. The Achievements page shows the catalogue with
progress; Profile shows the collected count and a few recent medals.

## Leaderboards

Two, both ranked by XP from the `daily_xp` rollup, ties broken alphabetically:

- **Overall**: all-time XP.
- **Monthly**: XP dated in the current calendar month only, so it resets each
  month and does not let early adopters permanently dominate.

Each entry shows rank, username, XP, level and current streak.

**Opting out.** Settings has "Hide me from the leaderboard"
(`PUT /api/user/privacy`). An opted-out account is removed from the list rather
than anonymised: among five friends a blanked-out row between two named ones is
not anonymous. The response tells the viewer when they are hidden. Synthetic
test accounts are created opted out.

**No screen today.** The leaderboard page belonged to the classic dashboard,
retired in v2.2.0, and has not been rebuilt in the SPA. `GET
/api/leaderboard/overall` and `GET /api/leaderboard/monthly` still work, and the
opt-out still applies to them.

It was designed for a small, known group of friends, not a public board.
