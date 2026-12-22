# Pulse notes: Pulse speaks first

Pulse used to answer only when spoken to. That suits the person who opens the
app every evening and logs the day. It misses the moments where a word would
help most: 8 PM with nothing logged and a twelve-day streak about to end, a
goal due on Friday, a study plan that has had nothing done this week. Those are
exactly the days people do not open the app.

Pulse notes fix that in the smallest way that is still useful. Pulse leaves a
short note in its panel, and, if you opt in, on your phone. A note can suggest
something ("Log lunch"), but it never does anything by itself.

Shipped in v2.3.0 as workstream B of the [Pulse roadmap](PULSE_ROADMAP.md). The
scheduler's flow is drawn in [README.md](README.md#notes-and-push).

## The one rule

**Background Pulse is read-only.** The scheduler reads your data and writes
exactly one kind of row, a note. It never logs a meal, ticks a task or edits a
goal. A note's button opens Pulse with a prefilled message (or the check-in),
and whatever follows goes through the usual proposal, action log and Undo,
exactly as if you had typed it.

A test runs the scheduler across two full days with every rule firing and push
on, and checks that every table except the notes, the usage ledger, the job
lease and push bookkeeping is byte-for-byte unchanged.

## Is this an "always-on" agent?

No. It borrows their safety shape and leaves out the machinery.

Always-on agents (OpenAI's dots and similar) keep a model running against your
connected apps, with their own cloud computer and browser. They research
proactively, run scheduled checks, and leave consequential actions to you.
That is powerful, and it is expensive: something is always thinking.

Pulse notes have no long-running model at all:

| | Always-on agent | Pulse notes |
|---|---|---|
| What runs | A model loop with tools, continuously or on a schedule | A once-a-minute SQL check in a thread that already exists |
| What decides to speak | The model | Plain rules (`streak`, `lunch`, `study`, `goal`, `task`) and a clock (`brief`, `wrapup`) |
| Model calls | Many per hour | One per person per day (the morning brief), on the cheapest model |
| What it may do | Read broadly; act with your approval | Read your own data; leave a note |
| Infrastructure | A dedicated sandbox per user | None new: SQLite and the Gunicorn workers already running |
| Cost for ten people | Dollars a day | About 12 cents a month |

The trade is judgement. An always-on agent can notice something nobody wrote a
rule for. Pulse notes only notice what the rules describe. For a personal
tracker with five event types worth interrupting someone for, that is the
right trade: predictable, cheap, and easy to switch off one kind at a time.

## What Pulse notices

Times are local to you, in your account time zone (Settings, **Time zone**;
`users.time_zone` read through `time_zones.user_time_zone()`, US Eastern
until chosen). It is the same zone the Sunday letter and connected apps use.
The Pulse notes section only names it; `time_zone` sent to
`/api/pulse/preferences` still works and changes the account's zone, and the
old `pulse_preferences.time_zone` column is no longer read. Each kind is written at most once a
day, the first minute inside its window that its condition holds.

| Kind | Window | Condition | Model? |
|---|---|---|---|
| `brief` (morning brief) | your brief time, +4 h | always | luna, or a template |
| `task` | 9 AM to 9 PM | open tasks due today | no |
| `goal` | 9 AM to 9 PM | an active goal due within 7 days, not announced in the last 3 days | no |
| `study` | 5 PM to 9:30 PM | an active study plan has unfinished items this week and nothing was studied today | no |
| `lunch` | 3 PM to 6 PM | you have logged food in the last two weeks, and no lunch today | no |
| `streak` | 8 PM to midnight | nothing logged today, and a streak through yesterday | no |
| `wrapup` (evening, off by default) | your wrap-up time, +3 h | always | luna, or a template |

The lunch reminder only goes to people who log food. A lunch reminder to
someone who never logs meals is nagging, not help.

## What keeps it quiet

- **At most three notes a day**, and one per kind.
- **Quiet hours** (10 PM to 7 AM by default): nothing is written inside them.
  A note whose window is still open when they end is written then.
- **Folded into the brief:** on a day with a morning brief, `task` and `goal`
  are not announced separately, because the brief already says what is due.
- **Catch-up without backlog:** only today's date is ever considered, and each
  kind has a window. A box that was down at 3 PM writes the lunch note at 3:20
  if lunch is still missing; one that was down until 7 PM writes nothing.
- **Everything can be switched off**, per kind or all at once, in Settings.
- **Opening Pulse reads them.** The dot on the launcher clears.
- **Notes expire.** A note is about a moment, so it leaves with it
  (`LIFETIME_DAYS` in `assistant/proactive.py`). Expiry follows each person's
  own time zone:

  | Kind | Leaves the panel |
  |---|---|
  | `brief` ("Your Monday"), `streak`, `lunch`, `study`, `task` | when that day ends |
  | `wrapup` | when the next day ends |
  | `goal` | two days after the day it was written |

- **Only the most pressing few.** The panel shows four live notes, most
  pressing first (`PRIORITY`): streak, tasks due, the brief, a goal deadline,
  study, lunch, the wrap-up, and newer before older within a kind.
  `GET /api/pulse/notes` returns those four and `waiting`, the count behind
  them. Dismissing one lets the next in.
- **Expired notes are deleted.** About once an hour the scheduler deletes
  notes two days past their expiry (`prune`). The margin covers every time
  zone, and keeps a goal note past the goal rule's three-day look-back, so
  a deadline is never announced again sooner than it should be.

## Where a note shows, and what its button does

Notes sit at the top of a free chat in the Pulse panel (`PulseNotesInbox.tsx`),
not in the guided check-in. The unread count rides on
`/api/assistant/state`, so the launcher's dot needs no extra request. Each note
can be dismissed, and its button does one of two things:

- **sends a prefilled message** as your next turn ("Help me log lunch.", "Show
  my tasks for today."), which Pulse answers like anything you typed, cards and
  Undo included;
- **opens the check-in** (the streak note's "Check in now").

Nothing else. A note cannot carry a change to apply.

## The morning brief

One call to luna (`config.EXTRACTION_MODEL`) per person per day, at the time
they choose. The input is a compact summary built in SQL: yesterday's meals,
study minutes and workouts, last night's sleep, the streak, today's tasks,
goal deadlines this week and this week's study plan items. No journal text,
no notes, no names. The output is two or three sentences, under 60 words.

The call is checked against the person's budget first and recorded in
`ai_usage` under `pulse_brief` (or `pulse_wrapup`) whether it succeeds or not,
so it shows on the admin cost report. When the budget is spent, the provider
fails, or the reply is empty or too long, the brief is written from a template
instead: plain, accurate and free. Synthetic accounts always get the template.

### What it costs

About 400 input tokens and at most a few hundred output tokens on luna
($0.20 / $1.20 per million) is roughly $0.0004 a brief:

| | Per person / month | Ten people |
|---|---|---|
| Morning brief | ~$0.012 | ~$0.12 |
| Evening wrap-up, if turned on | ~$0.012 | ~$0.12 |
| Event notes (SQL) | $0 | $0 |
| Web Push (browser push services) | $0 | $0 |

The admin cost report replaces these estimates with measured numbers.

## On your phone: Web Push

Opt-in, per device, in Settings under **Pulse notes**.

- The app is installable: `manifest.webmanifest` and a service worker,
  `sw.js`, that handles only `push` and `notificationclick`. It has no fetch
  handler and caches nothing, so the app behaves exactly as it does without
  it: online, from the server.
- Tapping a notification opens the app with Pulse already open, where the
  note is waiting.
- **iPhone:** web push only works once the site is added to the Home Screen
  (Safari, Share, Add to Home Screen) and opened from there. Settings says so.
- **Signing out** on a device removes that device's subscription, so the next
  person to sign in there does not receive your notes.
- Subscriptions the push service reports as gone (404 or 410) are deleted.
- A push expires after four hours undelivered: a brief that arrives at noon is
  not a morning brief.
- The server only sends to the push services the major browsers use (Google,
  Mozilla, Apple, Microsoft). An arbitrary endpoint is refused, so an account
  cannot make the server send requests wherever it likes.

### Turning it on (the owner, once)

Push needs a VAPID key pair in `.env`. Generate it on the box, straight into
the file; the private key is never printed:

```bash
python scripts/generate_vapid_keys.py .env --subject mailto:you@example.com
```

That writes `PULSE_VAPID_PUBLIC_KEY`, `PULSE_VAPID_PRIVATE_KEY` and
`PULSE_VAPID_SUBJECT`. Restart the app. The Lightsail runbook
([AWS-LIGHTSAIL.md](../operations/AWS-LIGHTSAIL.md)) has the docker form of the command.
Without the keys, push is simply unavailable and Settings says so.

Sending uses `pywebpush`, imported lazily behind a one-method interface
(`assistant/push.py`): only the worker holding the scheduler's lease ever
imports it, and only once keys are set. It adds about 20 MB to the image
(mostly `cryptography`) and about 20 MB of memory to that one worker after
its first push.

## How it runs

The same pattern as the Sunday reviews (`weekly_reviews.py`):

- A daemon thread in each Gunicorn worker, started from `post_fork`, wakes
  once a minute.
- A lease in `job_leases` (named `pulse_notes`, separate from the weekly
  one) decides which worker writes. The holder keeps renewing it and stays
  the writer; if it dies, another takes over within about two and a half
  minutes.
- The table's `UNIQUE (user_id, kind, local_date)` key makes a repeated
  minute a no-op even if two writers ever overlapped.
- Without an API key the scheduler does nothing: the notes live in the Pulse
  panel, which an unconfigured instance does not show.
- `NEURAL_LOG_PULSE_NOTES=0` turns the scheduler off.

## Where things are

| | |
|---|---|
| `migrations/033_pulse_notes.sql` | `pulse_notes`, `pulse_preferences`, `push_subscriptions` |
| `assistant/proactive.py` | the rules, the brief, preferences, the scheduler |
| `assistant/push.py` | the push sender interface and pywebpush sender |
| `pulse_api.py` | `/api/pulse/notes`, `/preferences`, `/push/subscribe`, `/push/unsubscribe` |
| `scripts/generate_vapid_keys.py` | the key pair, written to a file you choose |
| `frontend/public/sw.js`, `manifest.webmanifest` | installable app, push display |
| `frontend/src/components/assistant/PulseNotesInbox.tsx` | the inbox in the panel |
| `frontend/src/components/settings/PulseNotesSettings.tsx` | the Settings section |
| `time_zones.py`, `frontend/src/components/settings/TimeZoneSettings.tsx` | the account time zone the notes are judged in |
| `tests/test_pulse_notes.py`, `frontend/tests/pulse-notes.mjs` | backend and phone-width browser checks |

Every endpoint is scoped to the signed-in account: another person's note id is
a 404, the same as one that does not exist. Deleting an account deletes its
notes, preferences and devices.
