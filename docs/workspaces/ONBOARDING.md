# Onboarding

The first-run flow, the Profile page, and Settings. For how attributes are
derived, see [SCORING.md](../progression/SCORING.md); for where the targets are consumed, see
[NUTRITION.md](NUTRITION.md); for the shared check-in questions, see
[HABITS.md](HABITS.md).

## Motivation

Every phase before this one assumed the numbers it measures against already
existed. They did not.

`user_profile` is created lazily by whichever page first needs it, so an account
could reach R8's Analytics with no height, no birth year and no targets. The
engine would then correctly report almost everything as unobserved — which reads
as *"this app is broken"* rather than *"you have not told it anything yet"*.
Those are very different messages, and only one of them is true.

Onboarding is where the numbers come from.

## The line it must not cross

This is the whole design, so it comes first.

Onboarding sets **targets**. Body metrics produce baselines (BMI, BMR, TDEE),
baselines produce targets, and targets are already denominators the scoring
engine measures behaviour against — `targets_by_date` in
`scoring/producers.py` has consumed them since R4. So answering the questionnaire
genuinely changes what your first logged day scores.

Onboarding does **not** write attribute scores, and a test pins that.

"I train four times a week" is a claim, and the engine has a settled position on
claims: self-reported signal is capped at half the range
(`self_report_ceiling`), and an attribute reports `calibrating` until three days
of real history exist (`min_days_for_score`). Seeding Strength from a signup
checkbox would walk straight past both rules and hand someone a character sheet
they had not earned.

The brief asked for "behavioural scores start conservative and from
questionnaire answers". That is satisfied by the targets. The scores stay
unmeasured until there is something to measure.

## Non-blocking, and permanently dismissible

Nobody is redirected into the flow. New accounts land on Home like everyone else
and see a banner; the flow lives at `/welcome`, outside `AppShell`, because
framing a setup task with the sidebar of an app you have not set up yet is both
noisy and an invitation to wander off mid-question.

`should_prompt` is computed server-side — *not finished and not declined* — so
every client agrees rather than each re-deriving the rule.

**Declining is permanent.** A prompt that reappears after being declined is not a
prompt, it is nagging. The honest escape hatch is that the flow stays reachable
from Profile and Settings, which is where someone who changes their mind goes
looking; `POST /api/onboarding/reopen` clears the dismissal.

The cost of non-blocking is that a skipped profile means estimated targets rather
than chosen ones. That is exactly what `resolve_targets` already reports through
its `sources` map, so the UI keeps saying "2,480 kcal (estimated)" honestly.

## The seven steps

| # | Step | Writes |
|---|---|---|
| 1 | About you | `birth_year`, `sex`, `height_cm` |
| 2 | How active are you? | `activity_level`, `training_days_per_week` |
| 3 | What are you working towards? | `goal`, plus a weight measurement |
| 4 | Sleep | `sleep_target_minutes`, `target_bedtime`, `target_wake_time` |
| 5 | Learning | `weekly_study_minutes` |
| 6 | Your evening check-in | nothing: it shows the shared survey |
| 7 | Your starting point | nothing: it shows what the previous steps produced |

The steps are **declared server-side** (`STEPS` in `onboarding_api.py`) and
rendered by the client, so the API and the UI cannot disagree about how many
there are or what each writes.

Step 6 used to be "Choose your Path". Picking one of four themed checklists
quietly decided which attributes could be measured at all, which is not a thing
to ask somebody on their first evening. The Paths became one shared survey (see
[HABITS.md](HABITS.md)), so the step now shows the same questions everyone
answers and notes that you can add your own. Finishing the flow never writes a
Path, and a test pins that.

Weight lives outside `user_profile`. It is a `body_measurements` row because it
changes weekly and the profile is for things that do not, and because the
Training workspace already reads it from there. Saving it twice on the same day
updates the one row, so correcting a typo does not create a weigh-in streak.

Saving is **partial and per step**, so closing the tab half way through costs the
step you were on and nothing before it. Skipping discards that step's edits
rather than saving a half-answer. Any saved answer re-scores your whole history
(`recompute_after_change` with no date), because a new target changes what every
past day was aiming at.

## Validation

Closed sets are rejected, not coerced. `resolve_targets` silently falls back to
`moderate` for an unrecognised `activity_level`, so a typo would quietly become a
1.55 multiplier on someone's calorie target with nothing on screen to say it
happened.

Ranges reject **impossible** input, not implausible input — the point is to stop
a typo becoming a permanent baseline, not to argue with someone about their own
body. A rejected step saves nothing from that step, so one bad field cannot
produce a half-written profile.

Errors come back per field (`{"fields": {"height_cm": "..."}}`) and render under
the control that caused them. `ApiError` gained a `body` for this, because a 400
often carries more than a sentence and throwing it away leaves the UI able to say
"something was wrong" and nothing else.

## Baselines

`bmi()`, `bmr()` and `tdee()` all return `None` rather than guessing when an
input is missing, and the payload carries `missing` naming what is still needed —
so the last step says "add your height and this fills in" instead of showing
three dashes and no reason.

**BMI is returned as a bare number with no category.** It is a ratio of mass to
height squared; it cannot see muscle, and the standard bands would tell a lifter
at 15% body fat that they are overweight. A number someone can interpret against
their own situation is observable. A verdict is not.

## The two schedule questions

Both were left out at first, and one has since come in.

**Sleep schedule.** `target_bedtime` and `target_wake_time` are for display and
prefill only. Discipline's schedule-consistency signal measures the *spread* of
your own bedtimes across a window, not adherence to a declared time. That is
defensible: consistency and adherence to a plan are different things, and a
consistent 01:00 sleeper is being consistent. Changing it would be a scoring
decision, not an onboarding one.

**Training frequency.** The weekly Strength target used to be a flat 12,000
kg×reps for everyone, which scored someone on a deliberate twice-a-week
programme permanently low. It now scales with `training_days_per_week`:
3,000 kg×reps per session (`weekly_strength_volume` in `scoring/producers.py`),
clamped to between 2 and 6 days so "once a week" cannot buy a free 100 and
"seven days" cannot set a target nobody hits. Left blank, it falls back to 4
days, which is the old 12,000 exactly, so nobody's history moves until they
answer. It is a denominator, like the other targets, and not a score.

## Profile and Settings

These close the last of the parity table from the `/` cutover.

**Profile** opens with an identity card (level, XP into the next level,
streak and badges collected). Below it, while setup is unfinished, a card says
how many steps are left and resumes the flow, reopening it if you had declined.
Then come your details, the baselines they produce, and the attributes you
have earned — with the boundary stated on the page: *"These come from what you
logged, never from what you told us during setup."*

**Settings** is a grid of six zones, each a tile showing where things stand.
Opening one shows every setting in that area; preferences there are saved
together with **Save and close** (see "Zones (Settings)" in
[DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md)):

- **Targets and units.**
  - *Targets.* Each target shows whether it is `set` or `estimated`, which
    makes the badge load-bearing rather than decoration: a number typed here
    becomes `set` and is never overruled by an estimate. Changing one
    re-judges history rather than just today, because a new calorie target
    changes what every past day was aiming at, and the page says so.
  - *Units.* Kilograms or pounds for new sets. A preference, not a
    conversion: each set stores the unit it was lifted in, so nothing
    recorded changes.
  - *Finish setting up*, while onboarding is unfinished. A banner above the
    tiles says so too.
- **Account and security.**
  - *Time zone.* The one zone the weekly letter, Pulse notes and connected
    apps go by.
  - *Password.* Changed when you press Change.
  - *Privacy.* Hide yourself from the leaderboard. Opting out removes your
    row rather than blanking it, because in a small group a blank row between
    named ones is not anonymous.
- **Apps and integrations.** *Connected apps*: a card each for Claude and
  ChatGPT, with a guided setup while not connected and Disconnect once it is,
  plus the connector address and recent changes from apps with Undo (see
  [MCP.md](../pulse/MCP.md)).
- **Pulse.**
  - *Pulse notes.* Which proactive notes Pulse may send, and when (see
    [PULSE_NOTES.md](../pulse/PULSE_NOTES.md)).
  - *Memory.* A link to what Pulse remembers (`/settings/memory`).
- **Your data.** Download my data (a ZIP with an interactive report, a PDF,
  JSON and CSV), Delete my account (30 days to change your mind), and the
  Excel export (`/api/export/excel`).
- **Privacy and help.** The privacy promises in short, the policy at
  `/privacy`, Help, and the guided tour.

The admin screens are a separate application, the [admin center](../admin/ADMIN-CENTER.md).

## How it's built

Onboarding is its own blueprint. Profile and Settings reuse it for state and
add the profile endpoint from the Nutrition blueprint, plus account routes in
`app.py`.

```mermaid
flowchart LR
  subgraph SPA["React SPA"]
    banner["Setup banner on Home<br/>[onboarding/SetupBanner.tsx]"]
    welcome["First-run flow, outside AppShell<br/>[pages/Welcome.tsx]"]
    profile["Profile<br/>[pages/Profile.tsx]"]
    settings["Settings<br/>[pages/Settings.tsx]"]
  end

  subgraph API["Flask"]
    onb["Onboarding API<br/>[onboarding_api.py]"]
    prof["Profile and targets<br/>[nutrition_api.py]"]
    acct["Password, privacy, export<br/>[app.py]"]
    survey["Shared survey<br/>[habits.py]"]
    targets["Baselines and targets<br/>[scoring/nutrition.py]"]
    recompute["recompute_after_change<br/>[app.py]"]
  end

  db[("SQLite<br/>user_profile, body_measurements,<br/>habits")]

  banner & welcome & profile -->|"GET/PUT /api/onboarding<br/>dismiss, reopen"| onb
  settings -->|"GET/PUT /api/profile"| prof
  settings --> acct
  onb --> survey
  onb --> targets
  prof --> targets
  onb -->|"after any saved answer"| recompute
  prof --> recompute
  onb & prof & acct --> db
  recompute -->|"scores, then XP"| db
```

- `GET /api/onboarding` returns everything the flow and the banner need: the
  steps, the current step, `should_prompt`, the answers, the baselines with
  their `missing` list, the resolved targets and the survey.
- `PUT /api/onboarding` validates one step's answers, writes them, moves the
  step pointer or marks the flow complete, and re-scores.
- `POST /api/onboarding/dismiss` and `/reopen` set and clear the permanent
  "not now".

## Tests

`tests/test_onboarding.py` covers the prompt, the server-declared steps,
per-step saving, weight as a measurement, the survey step, validation,
baselines and their `missing` list, BMI without a category, targets changing
with answers, and that onboarding never writes an attribute score or a Path.
