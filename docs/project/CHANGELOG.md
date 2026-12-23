# Changelog

Kept from Phase 1 onward. Format is loose - what changed and why, newest first.

Grouped by release from v1.0.0 onward, and by development phase before that -
which is how the work actually happened.

## Unreleased - Pulse logs on your own today, and only real mailboxes can join

### Pulse logged an evening meal onto tomorrow

Said at 8:09 PM in New York, a lunch went onto the next day and did not show on
the Nutrition page. Pulse took "today" from the server, which runs in UTC and is
already tomorrow in the Americas every evening. (Connected apps over MCP were
already right; the in-app panel was not.)

- **Today is your date.** `assistant_api._today()` and `memory_api` use the
  account's time zone (`time_zones.local_today`), worked out once per request so
  a turn across midnight sees one date. `ToolContext` defaults to it too.
- **No future logs.** Meals, workouts, sleep, lifestyle, study sessions and
  check-ins are records, so `tools.ensure_not_future` refuses a date after
  today when one is proposed and again when it is applied (the card's date can
  be edited); meal photos too. Plans, tasks and goals may still be dated ahead.
  The per-turn date message tells the model the same rule.
- Tests: `tests/test_pulse_dates.py`.

### Only mainstream providers and institutions can join

Asking for access, signing up, changing an address and admin invites now need
an address on a mainstream provider (Gmail, Outlook, iCloud, Yahoo, Proton and
similar) or an institutional domain (`.edu`, `.gov`, `.mil`, `.ac.uk`,
`.edu.au` and the like), in `email_policy.py`. `NEURAL_LOG_EMAIL_ALLOWED_DOMAINS`
adds more. Existing addresses keep working, and synthetic accounts are
untouched. The sign-in page and Settings say so under the email field. Tests:
`tests/test_email_policy.py`; see docs/operations/EMAIL.md.

## v2.9.0 - Every email redesigned, and the weekly letter arrives as a newspaper

### Every email redesigned, and the weekly letter arrives as a newspaper

The emails all looked the same: paragraphs in a card. Each now has a layout
for what it says, built from shared components and the app's own icons.

- **Components.** `templates/email/_macros.html` gains an event table, notices,
  a deadline panel, the invitation code box, numbered steps, a feature table, a
  permission list, the connected-app pair and the newspaper pieces. Every kind's
  HTML and plain text is rewritten in shorter, plainer words.
- **Icons.** The app's Lucide icons, in its accent colours, as small PNGs
  (`frontend/scripts/email-assets.mjs`), attached inside the message. Only names
  on `mailer.EMAIL_ASSETS` can be used or attached, each once.
- **Connected apps.** The email shows Neural Log beside the app, an event table,
  and what the app may and may not do. Claude's mark appears only for Claude's
  verified host; ChatGPT is named in text (OpenAI asks for words, not its
  logo); any other app gets a plug.
- **The weekly letter in full** is the Feed's newspaper on warm paper:
  - masthead, edition number, headline, byline and the analysis, all from the
    stored report (no second model call);
  - the week in numbers: totals and honest averages, with dashes for days not
    recorded, last week beside it and a small bar chart.

  The notice mode still says nothing about the week. Subjects and preheaders
  carry only dates.
- **Edition links.** The letter's button opens `/feed?edition=<week_end>`. It
  survives signing in (`app.safe_next` allows that one exact shape), and the
  Feed opens that edition, or says it isn't there and shows the latest.
- **Product news** can have `## ` sections (New, Improvements, Fixes get icons).
  Old campaigns render as before. The test send is labelled as one.
- **The catalogue.** `python scripts/email_catalogue.py` renders every kind and
  variant from the production templates with synthetic data
  (`email_samples.py`) into `.tmp/email-catalogue/`, at desktop and phone
  widths, beside the plain text.

## v2.8.1 - Pulse notes expire, and only the most pressing show

### Pulse notes expire, and only the most pressing show

Notes from two days ago were stacking up in the Pulse panel: yesterday's
"Your Monday" under today's "Your Tuesday".

- **Expiry.** A note about a day leaves when that day ends, in the person's own
  time zone: the morning brief, the streak, lunch, study and tasks-due notes.
  The evening wrap-up lasts through the next day, a goal deadline two more days.
- **Priority.** The panel shows the four most pressing live notes (streak, tasks
  due, brief, goal, study, lunch, wrap-up) with "N more after these"; dismissing
  one lets the next in. The launcher's dot counts live notes only.
- **Space.** The scheduler deletes notes two days past expiry, about once an
  hour. Nothing else changes about what Pulse writes or when.

## v2.8.0 - The admin center wears the Neural Log mark, and shows its devices

### The admin center wears the Neural Log mark, and shows its devices

- **Branding.** The sign-in page and the top bar carry the Neural Log logo, the same mark as the main app, with an "Admin" badge so the two are never mistaken for each other. The tab and home-screen icons match.
- **Devices zone.** Read-only:
  - this device's certificate: fingerprint, who issued it to whom, validity with days left, and key;
  - the device each admin is enrolled to, and when (migration 044 adds `admins.device_enrolled_at`);
  - every device that has had a session;
  - sign-ins refused for the wrong device.

  Enrolling stays CLI-only. Caddy now also passes the certificate (`X-Client-Cert-DER`); the app shows it only when it hashes to the fingerprint the handshake gave.
- **Admin health check.** The compose health check sends the admin Host, which the admin app requires; without it the container read as unhealthy and a deploy's `up --wait` would fail.

## v2.7.0 - The admin center, on its own and on one device

### The admin center is its own application

- **A separate app on its own address**, `admin.neurallog.adityamore.dev`,
  served by its own container. The main app no longer has an `/admin` page or
  any `/api/admin` endpoint, and a test keeps it that way. The admin code is
  never downloaded by people using Neural Log.
- **One trusted device.** The TLS handshake requires a client certificate signed
  by a private admin CA, and the admin center accepts only the certificate
  enrolled for the admin signing in. On Windows its key is kept in the TPM, so
  it cannot be copied to another machine. A stolen password and code are
  useless anywhere else. `scripts/admin_device_cert.py` makes the certificate.
- **Password plus TOTP.** An authenticator code is needed at every sign-in, and
  again within the last five minutes before deleting or suspending an account,
  setting a password, sending news, archiving a shared survey question or
  disconnecting an app. Sessions end after 15 idle minutes or 8 hours.
- **Admins are not users.** Admins live in their own table, made from a shell
  with `python -m admin.cli`. The `is_admin` column on accounts is gone, along
  with `ADMIN_USERNAME` and the first-user-is-admin rule. History keeps who
  approved, invited or sent by name.
- **Organised into zones:** Overview, People, Access, Email, Pulse, Content,
  Security and System. Everything the old page did is still there. New:
  - a person's details;
  - "send a reset email";
  - editing the shared survey;
  - an audit log of every admin action;
  - failed sign-ins and lockouts;
  - connected apps across accounts;
  - admin sessions;
  - migrations, database size and which settings are configured.

## v2.6.1 - Confirmation links work on the first click

- **Confirmation links work on the first click.** Mail scanners and link
  checkers send a HEAD request to every link in an email, and the confirm page
  treated HEAD as pressing its button: the link was spent before its owner
  opened it, and their own click then said it did not work (the address was in
  fact confirmed). HEAD is now a read everywhere it could have been mistaken for
  a write - the unsubscribe link, sign-out, workouts, pantry items and the
  connected-app consent page - and a test keeps the pattern out. Opening a link
  that already did its job now says "Already confirmed".

## v2.6.0 - Email: invitations, password resets, and your letter in your inbox

- **Email.** Neural Log sends email through Amazon SES, from five addresses:
  `hello@`, `security@`, `update@`, `letter@` and `news@` on
  `neurallog.adityamore.dev`. Every email is queued in the same transaction as
  the change it describes and sent by a background thread with retries, so a
  slow mail server never fails a request. Confirm and reset links are stored
  hashed, work once, and are wiped from the outbox once sent. See
  [EMAIL.md](../operations/EMAIL.md).
- **Your email address.** Sign-up now asks for an email and sends a link to
  confirm it; signing up from an emailed invitation confirms that address
  straight away. Change it in Settings, under Account and security (asks for
  your password; the old address is told). Existing accounts are asked to add
  one in "Finish setting up".
- **Forgot password.** From the sign-in page: a link to the confirmed address,
  good for 30 minutes and once. Setting the new password signs out every
  session and disconnects connected apps, and a "password changed" email
  follows.
- **Request an account.** A **Request access** tab on the sign-in page, next to
  Sign in and Create account (`/request-access` opens it). Admins approve or
  decline from the Admin page; approving creates a single-use invite code and
  emails an invitation whose link fills in the code and the address. Admins
  can also invite someone by email directly.
- **Emails you get.** The Sunday letter by email, as a link (the default), in
  full, or not at all; product news on or off. Every optional email has a
  one-click unsubscribe. Account and security email always comes.
- **Account notices.** Emails when deletion is scheduled, a week before the
  account is removed, and when it is restored; and when Claude or ChatGPT is
  connected to the account.
- **Admin email console.** The outbox's state, writing product news with a
  live preview and a test send to yourself, past updates with their delivery,
  and the do-not-send list.
- **Branded email.** Every email uses the app's look: the Neural Log logo
  (carried inside the message, so it shows without loading images), the card,
  type and button styles of the web app, and a header naming what kind of email
  it is.
- The privacy policy names Amazon SES and lists every email and its choices.

## v2.5.0 - Settings in zones, your data, and a hands-on tour

- **Settings in zones.** Settings is six equal tiles - targets and units,
  account and security, apps and integrations, Pulse, your data, privacy and
  help - each showing where things stand. Open one to see every setting in that
  area and change it; changes are saved together with Save and close, and
  closing without saving asks first. Claude and ChatGPT each get a card with
  their mark; Connect opens a step-by-step guide with the address to copy.
- **Your data, and leaving.** "Download my data" gives a ZIP: an interactive
  Neural Log report that opens offline, a PDF summary, JSON, a CSV per table and
  a README. Passwords and app tokens are never in it. "Delete my account" asks
  for your password and username, signs you out everywhere, disconnects apps,
  and keeps everything for 30 days: sign in during that time to restore it or
  take a copy. After 30 days it is purged. Admins see pending deletions.
- **Privacy policy and Help.** A public `/privacy` page in plain words: your
  data is never sold or shared, the few services Neural Log runs on, and every
  control you have. A searchable Help page.
- **A hands-on tour.** Twelve steps through the app, five of them things you
  actually do: check in for today, log something with Pulse, open History,
  see your achievements, and set your time zone. They save to your real log,
  and each step says how to undo it. The tour tidies up between steps, so the
  Pulse panel or a Settings zone never covers the next thing it points at.
  Skip a step or the whole tour at any time.
- **Pulse and Technology achievements.** 17 new badges: finishing the tour and
  the Pulse step, connecting Claude or ChatGPT (or both), changes made from a
  connected app, and first meals, photos, workouts, check-ins and plans with
  Pulse. They unlock as soon as they are earned.
- **Your time zone.** One account time zone, picked in Settings or taken from
  the device at sign-up, used by Pulse notes, connected apps and the letter.
- **The weekly letter on Sunday morning.** It now arrives at 8:00 AM on Sunday
  in your own time zone, instead of 9 PM US Eastern, covering Monday to
  Saturday and whatever Sunday already holds.

## v2.4.0 - Neural Log in Claude and ChatGPT

- **Neural Log in Claude and ChatGPT.** Add `https://<site>/mcp` as a connector,
  sign in to Neural Log, and press Allow; the app can then read your log and,
  if you allowed it, log meals, sleep, workouts, study, the check-in and the rest
  of what Pulse can do, with every change undoable. Neural Log is its own OAuth
  2.1 server for this: apps register themselves, codes go only to Claude's and
  OpenAI's domains or your own computer, PKCE is required, tokens are stored
  hashed and rotate, and changing your password disconnects every app. Nothing
  here calls OpenAI. **Settings → Connected apps** shows the address, what is
  connected, what it changed lately with Undo, and Disconnect. See
  [MCP.md](../pulse/MCP.md).

## v2.3.2 - Check-ins save again

- **Saving a check-in failed with "Could not save this day."** Each save also
  appended a copy of the answers to `artifacts/checklists/<user>.jsonl`. That only
  ever worked because the image happened to ship an `artifacts/` folder of old
  icons; v2.2.0 removed the icons, the folder went with them, and the app user
  cannot create folders inside `/app`. The save then failed after the day's row
  was committed but before it was scored, so streaks, XP and attributes did not
  move. Nothing read the file, and a redeploy discarded it anyway, so the write
  is gone; the database is the record. Saving the day again scores it.
- **Deleting an account hit the same wall.** The cleanup tried to create those
  folders before removing a leftover file. It now only removes what exists.

## v2.3.1 - A calmer inventory, Analytics in quadrants, and docs by area

A round of interface work, starting with the two pages that had grown the most
crowded, and a documentation pass to match the app as it now stands.

- **Inventory as category tiles.** Sixty-odd staples listed at once, each with
  three icon buttons, buried the few things anyone was looking for. Each
  category is now a short tile with its icon, a count and a three-item preview.
  Only one category is open at a time: opening another closes the first, and
  tapping the open one closes it. The tiles never move; an open category's
  list shows under its own row. Each item keeps Log in reach, and its other
  actions (cuisine and note, hide or remove) sit behind a More menu. Search
  opens the first category with a match, and a Pulse link opens the category
  of the item it highlights.
- **Analytics in quadrants.** Eleven stat boxes came before the first chart. The
  left half is now one "Your numbers" list, a row per metric with its value,
  the change against the previous period and the days it covers; tapping a row
  charts it. The right half holds Adherence, then Attributes, and the line chart
  runs across the bottom. On a phone it is one column.
- **Documentation regrouped.** The docs now live in folders by category
  (architecture, workspaces, Pulse, progression, operations, security, project),
  each with a README describing its part of the system and Mermaid diagrams of
  the architecture. The local setup guide was removed from the main README,
  which keeps the high-level overview and system diagram.
- **Text sizes that exist.** The Analytics numbers and the plate-photo card's
  dish-name field used a size class with no token behind it, so they fell back
  to the inherited size. Both now use the 17 px size, which also keeps iOS from
  zooming into the dish-name field.

## v2.3.0 - Pulse remembers, speaks first, and reads your plate

Pulse could log a day and answer a question, but it forgot you between chats,
only spoke when spoken to, was slow and costly on simple logs, and a photo of a
rice bowl came back as rice, carrot and cucumber. This release makes it faster
and cheaper on the easy turns, gives it a memory you can see and edit, lets it
leave short notes, and adds a real kitchen: an inventory, dishes and plate
photos. The plan behind it is [PULSE_ROADMAP.md](../pulse/PULSE_ROADMAP.md); how each
part works is in [ASSISTANT.md](../pulse/ASSISTANT.md).

### Speed, cost and quality

- **The right model for the turn.** A router sends simple logs to the cheap
  model and escalates to the chat model only when a turn needs it. The
  instructions stay byte-identical between turns so the provider's prompt cache
  applies, and today's log is attached up front instead of costing a round trip.
- **Replies stream** as they are written, and every reply can be rated.
- **Per-turn traces** (migration 031): route, tools, timings, tokens and cost,
  no message content. Admins see them under Admin, Pulse traces.
- **An eval suite** of 48 scripted conversations that runs without spending
  money, with an opt-in live mode and before/after comparison.

### Memory

- **Pulse remembers what you tell it to** (migration 032): preferences,
  allergies, goals. It can recall them and search your own journal (FTS5).
- **Settings, Memory** shows everything it keeps: pin, edit, delete or forget
  everything. Each account's memory is its own.

### Notes from Pulse

- **Short notes without being asked** (migration 033): a morning brief, and
  nudges when a streak is about to end, lunch is missing, a study plan is
  behind, or a goal or task is due. At most three a day, never in quiet hours,
  every kind can be turned off. Only the brief (and an optional evening wrap-up)
  uses a model: once a day on the cheap model, within the spending cap, with a
  template when the cap is reached.
- **Phone notifications are opt-in** (Web Push) and need server keys from
  `scripts/generate_vapid_keys.py`; without them, notes stay in the app.

### Numbers and charts

- **Ask about trends**: "how has my sleep been this month", "compare this week
  with last", "does sleep track with mood". Answers come with line and bar
  charts drawn from your data.
- **Read-back after saving**: what Pulse saved is read back from the database,
  and a mismatch is shown, never hidden.

### Inventory, dishes and plate photos

- **Nutrition has three areas**: Today's meals, Inventory and Dishes
  (migration 034). Every account starts with 66 common staples, which can be
  hidden; add your own items from the library or a scanned label.
- **Dishes** are built from inventory items and log in one tap.
- **A plate photo becomes a meal to check.** Pulse lists every component it
  sees, including dressings, herbs and garnishes. A composed plate is offered as
  one dish ("Shrimp rice bowl", one line in the meal) or as separate items, with
  ingredients you can add, remove and adjust. A food the app does not know is
  added to your inventory with estimated nutrition instead of being dropped.
  After saving, Pulse asks whether the dish should go in your recipe book. The
  photo is never stored.

### In the chat

- **One continuous thread** with dates and times; earlier chats load as you
  scroll up.
- **The meal picker takes several things**: tick black coffee, boiled eggs and
  oats, then "Log 3 items". A ticked meal with nothing typed logs at once with
  no model call.
- **A plate photo is a turn like any other**: it appears in the thread in
  order, with Pulse's reply under it.

### Privacy

- Deleting an account removes its memories, notes, notification subscriptions
  and inventory, and unlinks its Pulse traces, which keep only timings and cost.

## v2.2.0 - A security review, a leaner codebase, and a better phone

An outside-eyes pass over the whole app. A security review and penetration test
fixed what a malicious account could reach; a cleanup retired the classic
dashboard and made the busy paths faster; and a round of fixes from using it on
an iPhone made the phone feel finished. Full write-ups:
[SECURITY_REVIEW.md](../security/SECURITY_REVIEW.md) and [REFACTOR_REPORT.md](REFACTOR_REPORT.md).

### Security

- **Usernames cannot carry markup.** New names are 2-32 letters, digits, `_` or
  `-`. A name could be stored script that ran in an admin's browser on the old
  leaderboard; existing names are untouched.
- **The sign-in lockout holds.** Signing in to your own account from the same
  address no longer reset the counter on someone else's.
- **Ownership on every id.** Recipes, study sessions, workouts and Pulse's
  edited proposals re-check that every food, topic and routine id is yours, and
  an edited proposal cannot get past the 7-day lock.
- **Changing a password signs out stolen sessions** (migration 030); existing
  sign-ins keep working.
- **Smaller fixes.** Exports built in memory (two exports in the same second
  could cross), account deletion removes everything, a single-use invite cannot
  be spent twice, registration has a password minimum, a bad goal date no
  longer breaks Goals, sign-in timing does not reveal usernames, and the app
  sends its own security headers.

### On a phone

- **Books on a phone open in a locked, full-screen reader.** The page header,
  search, toolbar and Previous/Next row step aside, so the book fills the
  screen and nothing behind it scrolls. One close button and a small page count
  remain; you turn pages by swiping, and Contents is the page after the cover.
  The first time you open a book, a short animation shows the swipe. Desktop
  is unchanged.
- **Every book has a back cover, and reads in a loop.** The back board is the
  front's cloth, blind-stamped with the Neural Log mark and a closing line;
  a wide book closes onto it the way it closes onto its front. The weekly
  letter ends on a back page with the date of the next edition. Turning past
  the back returns to the cover. On a phone, an Index button sits beside the
  page count.
- **Page turns no longer stick on pages that scroll.** The browser was
  claiming sideways swipes over a page's scroll area or a text box, cancelling
  the turn, and a turn whose end was lost could stay held up. Those areas now
  scroll up and down only, the book hears the finger lift anywhere, and a turn
  that stops moving falls back flat. On a touchscreen you can swipe across a
  journal page's writing box to turn it; a tap still starts typing.
- **Recent XP shows the latest ten, and the full ledger pages in.** "View
  more" opens the ledger in a locked window that reads twenty entries at a time
  from the server as you scroll, rather than the whole log at once, and can be
  narrowed to a range of dates. `GET /api/gamification/ledger/entries` pages by
  a `(date, id)` cursor, so a scroll never repeats or skips an entry.
- **Edit and delete are a pencil and a bin everywhere.** Worded buttons were
  squeezing tables on a phone until each word wrapped a letter per line.
- **No page scrolls sideways.** A goal with a long description widened the
  Goals page; study plan and area cards had the same flaw.
- **Badges are two to a row** in compact cards rather than one tall card each.
- **The level badge says what it is.** "LV" above the number, a ring filling
  toward the next level, and a tap opens Achievements.
- **The sign-in page shows the Pulse logo.**

### Cleanup

- **The classic dashboard is retired.** `/classic` now redirects to Home. Its
  page, script, stylesheet and images are removed, along with the endpoints only
  it used (`/api/activities`, `/api/milestones/<days>`, `/api/user/profile`,
  `/api/stats` and an unused admin endpoint). Excel export stays, in Settings.
  Milestone insights and the leaderboard's screen lived only there and have not
  been rebuilt; the leaderboard API and its opt-out still work.
- **A faster leaderboard.** Streaks stop reading at the first missed day, dates
  parse on a fast path, and a new covering index (migration 030) answers the XP
  sums. About ten times faster on a 1,000-account benchmark.
- **Fewer queries on list pages.** Goals, routines and study plans load their
  milestones, tasks, exercises and plan items in one query per list rather than
  one per row. Migration 030 also indexes routines and drops three duplicate
  indexes that only slowed check-ins.
- **Exports stay off the server.** The Excel workbook is built in memory and
  streamed, rather than saved to disk first.
- **A lighter first load.** Pulse's panel is its own chunk, fetched in the
  background, so the app's entry bundle is 34 kB smaller.
- **Less duplication.** Shared helpers for blueprint auth and ownership
  (`api_support.py`), for Pulse's cards (`assistant/cardkit.py`) and for
  duration labels (`lib/duration.ts`); dead hooks, types, components and
  functions removed.

## v2.1.0 - Study plans, a tidier Learning page, and planning with Pulse

Pulse finishes the plan it was given. It can now plan your studying as well as
log it, and it can set up the longer-running parts of your life: goals, tasks,
habits, routines and the targets your days are judged against. Everything it
saves has Undo, like everything else it does.

- **Study plans with Pulse.** Pulse asks the subject, your level and whether it
  is for an exam, then a form for hours and dates. The pace follows from the
  numbers: thorough, a crash course, or exam revision ending in mock tests.
  Logging study from a plan item ticks it off, and quizzes are answered on the
  card.
- **Learning, redesigned.** Four quadrants like Home (this week, study time,
  plans, areas), recent sessions below, and pages of their own for study plans
  (on the go, finished, archived) and for areas and topics (with archived areas
  to restore).
- **Goals, tasks, habits, routines and targets with Pulse.** Set a goal and get
  milestones and first steps. Add tasks, or tick several off one card. Add a
  habit to your check-in, build a workout routine, or review and change your
  daily targets on a prefilled form. All of it has Undo.

## v2.0.0 - Pulse, the agentic assistant

The assistant has a name, Pulse, and a different job. Until now it wrote a
proposal and waited for you to press Save. Pulse does the work: it makes the
change, takes you to the page where it landed, and gives you Undo. You answer
with taps on cards instead of typing, and it can suggest what to cook as well
as record what you did.

It is a major version because the contract changed. In v1 nothing the
assistant heard was saved until you confirmed it. In v2 it is saved straight
away, with Undo, and only deletions wait for a tap. Two migrations (027-028)
apply on startup. Every v1 screen and endpoint still works.

### Pulse does it, and shows you where

- **Changes apply straight away.** One change in free chat moves the page
  behind the panel to where it landed, and the new rows flash once. During a
  check-in or a multi-step flow you get an Open link instead, so the page does
  not jump around while you answer.
- **Undo on every change.** New rows are removed and overwritten values put
  back. Undo is refused once you have edited the row yourself, so it can never
  throw your edit away, and it respects the 7-day lock.
- **Corrections in plain words.** "Make the oats 60 g", "that was lunch".
- **Deletions wait for one tap**, and can still be undone.

### Cards instead of questions

- **Meals.** "Log my meals" walks breakfast, lunch, dinner and snacks, starting
  at the first one you have not logged. Each card shows your recent and usual
  choices for that meal with their calories. One tap logs it and brings the
  next meal.
- **Workouts.** Pick a saved routine, do a recent session again with last
  time's numbers filled in, or pick a body area and see your usual exercises
  first. Then fill in each exercise's sets, reps and weight.
- **Sleep.** Bedtime and wake time filled in with your usual times, and a 1-5
  rating.
- **Anything else** Pulse wants to ask can be a card: tap one, pick several,
  or a small form with times, dates, numbers, a star rating or a slider.
- Tapping a starter sends it at once, and taps whose next step is fixed are
  answered without an AI call, so they are instant and free.

### Recipes

"Suggest a protein-rich meal" asks which meal, what kind of food and which
cuisine, then offers two or three recipes with calories and protein per
serving. Pick one to see the ingredients and the method, and add it to your
recipe book, where it is also a dish you can log. Ingredients are matched to
the food catalogue strictly ("rice" never becomes "rice cakes"), and one that
matches nothing is shown as not counted rather than swapped for something
close. Nothing in this flow logs a meal: you are about to cook.

### Feedback and suggestions

Ask how you are doing or what to change, about training, food, sleep, study
or habits, and Pulse answers from your own records with a few specific points.

### What Pulse changed, on record

Every change Pulse makes is logged with the rows it touched (`ai_actions`,
migration 027). Admin has a **Pulse changes** card that ranks each kind of
change by how often it is undone or corrected afterwards, which is where to
improve it next. Rows Pulse added carry a small sparkle on Nutrition, Learning
and Training.

### A logo

Neural Log has a mark: the red N with three nodes. It is in the browser tab,
the home-screen icon and the navigation rail.

### Running it

- `ai_suggestions` (migration 028) keeps suggested recipes until one is picked.
- The recipe page and Pulse share one `create_recipe`, so a recipe saved from
  chat is the same rows as one typed in.
- 750 backend tests and 6 browser suites, none touching the network.

## v1.2.0 - The weekly letter

v1.1.0 made logging easier. This release is about what you get back. Your
records now come back as a newspaper every Sunday and as books on a shelf, and
Home says what kind of day it is. Days settle after a week, so the history you
read back is a history and not a draft.

It is a minor version because nothing was taken away. Every v1.1.0 screen,
endpoint and setting still works. The one change in behaviour is the edit lock,
described below. Six migrations (021-026) apply on startup.

### The weekly letter

Every Sunday at 9 PM Eastern, each account gets a review of the week it just
finished: what worked, what to work on, one small step, and the week in
numbers. It is printed as a newspaper you turn like the books, with a front
page, an inside page of analysis and an index of every edition.

- **It writes itself.** Reviews used to be written on the first Feed visit, so
  a week you never opened had none. A scheduler now writes them on time, for
  synthetic accounts too. A failed run retries with backoff (15 minutes,
  doubling to 6 hours, at most 8 attempts) rather than waiting a week.
- **Thin weeks are not sent to the model.** A week with fewer than three
  recorded days is printed from a template, with no AI call. Asking a model
  to find a story in two data points produces a confident story. The byline
  says which kind of edition you are reading.
- **It sits in the Library** next to the exercise book, the recipe book and the
  journal, so all four live in one place.

### Books

Recipes, exercises and journal entries are books you browse: drag or swipe to
turn pages, jump by chapter, search. Each book also opens from the workspace
it belongs to (exercises from Training, recipes from Nutrition). The Library
holds all of them. Recipes keep their method, and the journal can draft an
entry from what you recorded that day.

### Today, Home and History

- **Today asks one question at a time.** One card per topic, swipe to skip,
  in the order the scoring engine says matters most.
- **Home says what day it is:** a dated trend, your streaks and less noise.
- **Logs lock 7 days after their date** (`locks.LOCK_DAYS`). This is the
  behaviour change. Past that, a day is kept as recorded and marked with a
  small lock in the corner of its card. A streak or a weekly review that
  could still be rewritten a month later is not a record of anything.
- **History** lists everything you have logged, with search and sort.

### The assistant, more capable

- **Scan a nutrition label.** Photograph the panel and the product joins your
  catalogue. The model reads the numbers as printed and names the column they
  came from; the code converts. Mixing up per-serving and per-100 g gives
  macros that look right and are wrong in every meal the food is used in.
  Auto-capture fires once the panel holds steady.
- **Cards instead of guesswork.** Workouts, meals, sleep, lifestyle and study
  can be logged through cards in the chat. A session records one row per
  exercise, with its own sets, reps and weight.
- **Pounds, everywhere a weight is typed.**
- **A new panel.** An "Ask Neural Log" button and a header with New chat.
  Empty chats offer starters, and the composer grows as you type. The panel
  now shows the conversation the server resumes, so the model is never
  answering with history you cannot see.

### Looks

The interface was redesigned in one pass:

- Original animated illustrations on each page, and page titles without boxes.
- Buttons themed to the page they are on.
- Illustrated bronze, silver and gold badges, and a profile card.
- The app opens with the navigation collapsed to an icon rail.

### Running it

- **Admin invite codes.** Single-use, revocable, with a record of who
  redeemed each one.
- **Synthetic accounts** (`users.is_synthetic`, named `test_user_NNN`). They
  stay out of stats, exports and the leaderboard. They are seeded with dated
  history so the app can be exercised in production.
- **A measured capacity.** One 1 GB instance holds about 20 concurrent people
  on a realistic mix, and 75 reading. CPU runs out first, never the database.
  [BENCHMARKING.md](../operations/BENCHMARKING.md) has the numbers and a replica to rerun
  them.
- **Deploys cannot roll back silently.** The image tag is written to the
  instance's `.env`, `/healthz` reports the commit, and every deploy fails
  unless the live commit is the one it built. A manual `docker compose up`
  once reverted production by weeks with health checks green; it cannot now.
- **No real user data or credentials in git**, enforced by a CI check.
- 708 tests, none touching the network.

## v1.1.0 - The assistant

The first release since the app went live, and the first that costs money to
run. Two things in it: an assistant you can talk to, and backups that leave the
instance.

Everything here is additive. With no `OPENAI_API_KEY` set, this release behaves
exactly as v1.0.0 did - no chat button, no panel, no requests, no bill.

### An assistant that proposes and never writes

Say what happened in a sentence; it writes it up; you press Save. Full write-up
in [ASSISTANT.md](../pulse/ASSISTANT.md).

**The assistant cannot write to the app.** Its write tools validate, normalise
and *queue*. Nothing reaches the database until a person confirms it.

That is not caution for its own sake. Logging a meal runs
`recompute_after_change`: attribute scores move, XP is awarded, a streak extends,
the leaderboard reorders. A misheard "eighty grams" that becomes eight hundred is
not a wrong row you notice - it is a bend in the trend the whole app exists to
show you, and the resulting chart looks completely normal. The model is told it
cannot save, in as many words, because one that believes its tool call already
wrote will say "logged your breakfast" and you will believe it.

The confirmation card is editable, because the mistakes are numeric. The edited
payload is reconciled against what was stored - same count, same types, same
order, **values only** - so an edit is a correction and never a new instruction.
Without that check, "log a 300 kcal breakfast" could come back as "delete every
workout" and the Save button would mean nothing.

### Today, as a conversation

**Today -> Check in by chat** runs the whole day by talking. An alternative route
through the same data, not a replacement: tapping the list is faster when you
know what you did, talking is faster when you have to remember it.

The question order is **derived from the scoring engine**, not written down. A
fixed script works until the third day, when it asks about the workout you logged
from the gym two hours ago and you stop using it. So `get_checkin_plan` ranks
topics by two numbers that were already in `scoring/config.py`: `measured_weight`
3.0 against `self_report_weight` 1.0, and `self_report_ceiling` 0.5. An attribute
with no measured evidence is capped at half whatever the checklist claims, so
asking about sleep does not merely add evidence - it lifts a ceiling. Anything
already recorded is not asked about at all.

The model is given the reasons, not just the order, so it can explain itself when
asked. The reasons are true: the 50% in the sentence is the number the engine
enforces.

`save_day()` was extracted into `record_checklist_day()` and injected, so a day
answered by talking goes through the same activity row, the same audit trail and
the same scoring as a day answered by tapping. Its docstring says a day logged
there must be indistinguishable from one logged by the legacy wizard; a second
implementation behind a chat window is exactly the drift it warns about.

### It is metered before it can spend

The first feature here that costs per use, so the accounting went in first: a
daily and monthly cap per account, a rate limit, and a usage row per request
including the failures - a log that counts only successes under-reports precisely
when something is going wrong. At the ceiling the assistant declines politely and
says the rest of the app still works, which it does, entirely.

Measured on `gpt-5.6-terra`: **$0.036 an uncached turn, $0.014 cached, about two
cents for a four-request check-in.** **Admin -> Assistant spend** breaks 30 days
down by feature.

Those dollars are estimates computed from configurable rates, and every surface
says so. The provider's billing lags and reports the whole organisation, so it
cannot answer the one question the cap needs answered: *may this person make a
request right now?* When the estimate and the invoice disagree, the invoice is
right and the rates want correcting.

`store=False` on every request: the provider is asked not to retain the
conversation. Someone's food, sleep and training is the most personal data this
app holds.

### Backups that leave the instance

Nightly snapshots ran, verified themselves, and landed three feet from the thing
they were protecting. Real defence against deleting the wrong row; none at all
against losing the instance. [BACKUPS.md](../operations/BACKUPS.md) has the setup.

The part worth arguing with: **the credentials on the instance are
`s3:PutObject` and nothing else.** No read, no delete, no list. A backup the
instance can delete is no defence against the instance being compromised, because
whoever gets in gets the credentials. The cost is that restoring uses your own
credentials, deliberately, which is the right shape for something a person
decides to do.

It earned that on day one: a placeholder bucket name left in the config failed
as `AccessDenied` because the policy is scoped to one bucket ARN - which is the
least-privilege rule stopping a database being posted to a stranger's bucket,
since `your-bucket-name` is a globally unique name somebody owns.

Backups also fail silently, so every run now writes its outcome beside the
database and **Admin -> System status** reads it back: green, amber for "on this
instance only", red for overdue or failed. A script that only reports success is
a script whose silence means nothing.

`scripts/drill.sh` rehearses a restore against a **real container** and tears it
down, touching nothing live. `PRAGMA integrity_check` says the file is a valid
SQLite database; it does not say the app can run on it, and those are different
claims.

### The admin panel moved into the app

`templates/admin.html` is gone, replaced by `/admin` in the SPA. Accounts can now
be **suspended rather than deleted** - deleting removes history permanently, and
suspending is the safer first response when somebody loses a device. The check
runs on every authenticated request, so an already-open session stops working
too.

### Smaller things

- **`.gitattributes` pins LF** on scripts, the Dockerfile, the Caddyfile and the
  unit files. The runbook carried a manual `sed -i 's/\r$//'` after every copy;
  that worked until somebody forgot, and a shebang ending in a carriage return
  fails by naming a file that is plainly right there.
- **`restore.sh` never chowned the restored file.** The container runs as UID
  10001, so a database restored by root is one the app can read and not write -
  which does not fail at restore time, it fails hours later on somebody's first
  save.
- **Free chat had no memory.** Every message started a fresh conversation, so the
  assistant could not answer "make that 120 grams instead" - it had already
  forgotten what "that" was.

### Three bugs a browser found that the test suite did not

Worth recording, because all three were invisible to fifty passing tests and
visible within thirty seconds of driving the real UI.

Each turn's proposal **superseded** the last, so a multi-turn check-in ended with
a card holding only the final topic and everything earlier silently dropped.
`ProposalCard` seeded its editable draft with `useState(() => ...)`, whose
initialiser runs once, so it rendered the first card forever while the server
accumulated behind it. And the conversation resumption above.

## v1.0.0 - First production release

Deployed to AWS Lightsail with Docker Compose, Gunicorn and Caddy-managed HTTPS
at `neurallog.adityamore.dev`, with every push to `main` running the tests,
publishing an image and deploying it. The ten-phase redesign (R1-R10) complete,
plus the security work that had to land before the app was reachable - see
[SECURITY.md](../security/SECURITY.md) and [DEPLOYMENT.md](../operations/DEPLOYMENT.md).

Entries below this point are the development phases that built it, newest first.

## R10 - Polish

### Polish

- **Route-level code splitting.** The single chunk holding every page had reached
  589kB, so opening the app downloaded the recipe builder and the onboarding flow
  before it could render Home. It is 336kB now (172kB -> 105kB gzipped). Home and
  Today stay eager - they are the daily loop, and a spinner there would be a worse
  trade than the bytes.
- **Responsive review**, as a probe rather than by eye: 12 pages x 5 breakpoints
  (390/640/768/1024/1280), checking `scrollWidth` against `clientWidth`. No page
  scrolls sideways at any of them.
- **Accessibility audit** across every page - accessible names, form labels, image
  alt text, heading structure. One finding: two `<h1>`s on every shell page,
  because `TopBar` headed the greeting and `PageHeader` headed the page. The bar
  is chrome that persists across routes, so it is a `<p>` now.
- **Level-ups are celebrated**, wherever you are. Derived from the gamification
  summary rather than from a save response, because a level-up is caused by XP and
  since R7 every workspace awards it - wiring it into the checklist's response
  would have congratulated you for ticking boxes and stayed silent for a two-hour
  training session. Respects reduced motion, and a first observation is a starting
  point rather than an increase, so it does not fire on every page load.
- **The LazyMotion comment now says what actually happens.** It claimed the motion
  features were "loaded as a separate chunk after first paint"; the build had been
  saying otherwise (`INEFFECTIVE_DYNAMIC_IMPORT`) and they land in the eager
  vendor chunk. The wording is corrected rather than the claim quietly left.

### The weekly volume target now scales with training frequency

Strength was measured against a flat 12,000 kg x reps a week for everyone.
Because it is a trailing-window measure, someone on a deliberate twice-a-week
programme is asked to produce a four-day week's volume and scores permanently low
for executing their plan perfectly - the engine measuring the plan rather than
the adherence.

The target is now `per_session_strength_volume x training_days_per_week`, clamped
to 2-6 days, and onboarding collects the frequency. Undeclared reproduces the old
12,000 exactly, so **nobody's history moved when this shipped** - a test pins that
default.

Part of the denominator is therefore self-declared, which is not a departure:
the opportunity denominator has always worked that way, since your Path decides
which attributes have a denominator at all and you choose your Path. The clamp is
what closes the hole - without a floor, "I train once a week" would turn one
session into a free 100.

Cardio and mobility stay absolute: they are weekly time budgets rather than
per-session work products.

## R9 - Onboarding

The seven-step first-run flow, the Profile page and Settings. Full write-up in
[ONBOARDING.md](../workspaces/ONBOARDING.md).

- **Onboarding sets targets, never scores.** Body metrics produce baselines, and
  baselines produce the denominators the engine already measures against - so the
  questionnaire genuinely changes what your first logged day scores. It does not
  write attribute scores: a claim is capped at half the range and an attribute
  reports `calibrating` until three days of history exist, and seeding Strength at
  signup would walk past both rules. A test pins it.
- **Non-blocking.** A banner on Home, not a redirect. Declining is permanent - a
  prompt that reappears after being declined is nagging - and the flow stays
  reachable from Profile and Settings.
- **Seven steps, declared server-side** so the API and UI cannot disagree about
  what each writes. Saving is partial and per step; skipping discards that step.
- **Baselines** return `None` rather than guessing, and name what is missing so
  the last step says "add your height and this fills in". BMI carries no
  category: it cannot see muscle, and the standard bands would call a lifter at
  15% body fat overweight.
- **Closed sets are rejected, not coerced.** `resolve_targets` falls back to
  `moderate` for an unknown activity level, so a typo would have quietly become a
  1.55 multiplier on someone's calorie target.
- **Profile and Settings** replace their placeholders, closing the last of the
  cutover parity table. Each target shows whether it is `set` or `estimated`.

Two things R9 deliberately did not change, both checked against the code rather
than assumed: Discipline's schedule-consistency signal still measures the spread
of your own bedtimes rather than adherence to a declared one, and
`weekly_strength_volume` is still flat for everyone. Both are scoring decisions
rather than onboarding ones, so `training_days_per_week` is not collected at all
rather than stored unused.

Shared primitives gained `Field`/`TextInput`/`Select`/`ChoiceGroup`, `Button`
gained `iconPosition` (a forward arrow belongs after the label), and `ApiError`
now carries the response body so field-level validation can reach the field.

## R8 - Analytics

Long-range trends across every workspace. Full write-up in
[ANALYTICS.md](../workspaces/ANALYTICS.md).

- **Eleven metrics, one response**, spanning discipline, XP, training, learning,
  nutrition, sleep and lifestyle - with period filters from 7 days to all time,
  and every window compared against the equal-length window before it.
- **Unobserved is not zero.** A day with no record carries `null` from SQL to the
  chart; averages divide by observed days, the trend line gaps rather than being
  drawn through the absence, and every figure prints the denominator it was
  computed with ("averaged over 9 of 30 days").
- **No comparison without something to compare against.** An empty previous
  window produces no delta and no arrow, rather than "+100%".
- **An adherence heatmap**, one square per day, coloured by Path completion
  rather than XP - XP is capped and multiplied, so it would brighten toward the
  right for reasons unrelated to the days themselves. Clicking a square opens
  that day, so Today now reads its date from the URL.
- **Attribute movement**: the radar's existing previous-period overlay, filled
  with where each attribute stood when the window opened.
- **Excel export** surfaced on the page, pointing at the endpoint the classic
  dashboard already used.

It caught a real bug in live data. The engine writes `daily_score = 0` for every
day the checklist was not submitted, so on that table a zero means "no answer"
and also means "answered No to everything". A user who had logged two days -
scoring 100 and 95 - was being told their 30-day average was **13.0**. The metric
now joins through `daily_log`, which only has a row for a day actually submitted,
and reads 97.5 across 2 observed days.

**Home's 14-day trend had the same bug** and is fixed with the same join, in
`scoring.store.get_daily_scores()` - it had been drawing a flat line along the
bottom for every unlogged day, which reads as "you scored nothing" rather than
"you did not log". Its subtitle now reports coverage too.

`TrendChart` draws dots on sparse series, because a line is drawn *between*
points: a single observed day surrounded by nulls had nothing to connect to and
rendered as nothing at all.

Two shared primitives gained `min-w-0` (`Reveal`) and `max-w-full`
(`PageHeader`'s action slot) - the `min-width: auto` trap, fourth occurrence.

## Interface pass - design language and the cutover

Six phases of redesign were unreachable in normal use. `/login` redirects to `/`,
which served the classic Jinja dashboard, so signing in always landed there - the
new workspaces were only visible to someone who typed `/app` by hand. Reported as
"I don't see the workout library, nutrition option etc", which was accurate.

- **`/` now serves the SPA.** The classic dashboard moves to `/classic`, `/app`
  redirects so existing bookmarks work, and a root catch-all serves the shell for
  client-side routes - a refresh on `/training/session/12` no longer 404s. Unknown
  paths under `/api`, `/static` and `/assets` 404 instead, decided before the auth
  check so a mistyped API path doesn't answer 302-to-login.
- **The design tokens were retuned to Apple's design language** - true black
  ground, frosted translucent chrome with `saturate(180%)`, a tighter bimodal type
  scale, larger radii, pill buttons, one easing curve. Done at the token layer, so
  all ten workspaces inherited it at once. The category accents were left alone:
  they are data identity, not chrome.
- **The custom PNG artwork is gone**, replaced by Lucide everywhere. It was line
  art drawn for a light ground and needed a pale disc behind every glyph to be
  visible, which rendered a checklist as a column of white circles. `ItemIcon`
  replaces `ArtworkBadge`, takes an accent colour, and infers a glyph from the
  question text when the server's icon key is `default` - otherwise four stock
  items drew the same placeholder.
- **A new sign-in page** in the same language, self-contained rather than pulling
  in the classic light stylesheet.
- **Three horizontal-overflow bugs at 390px**, all the `min-width: auto` trap:
  a `DataTable` inside a `Card`, the Training routine rows, and the Today summary
  card. `min-w-0` now lives in `Card` itself, since this was its third occurrence.

## R7 - Gamification depth

XP had only ever come from the daily checklist. Four phases of workspaces awarded
nothing, and the leaderboard ranked people on box-ticking. Full write-up in
[XP.md](../progression/XP.md).

- **A per-action XP ledger** (`xp_transactions`) replaces day-granularity XP as
  the authority. `daily_xp` is kept as a rollup because the leaderboard reads it.
  Each row records the reason, the multiplier, whether a cap reduced it, and
  whether it was measured or claimed.
- **Every workspace earns.** Training, learning, nutrition and lifestyle all pay,
  sized by what is actually in them.
- **Evidence beats a claim.** Ticking "I trained" on a day you also logged pays
  40%, because the sets are already being paid for that behaviour. Not zero - the
  checklist is still the daily ritual.
- **Caps and floors.** Per-source daily caps, a whole-day ceiling, and floors so
  a three-minute study session or a warm-up-only workout earns nothing.
  `capped_from` is recorded, so hitting a cap is visible rather than unexplained.
- **A configurable level curve**, defaults reproducing the old hard-coded one
  exactly - a test pins that so nobody's level moved.
- **23 achievements across six categories**, up from 8, covering the workspaces
  that had nothing. They became data - a metric and a threshold - rather than
  lambdas, which is what lets a locked one report "8 of 10".
- **The Achievements page**: category filters, tier styling, progress on every
  locked achievement, an XP breakdown by source, the evidenced-vs-claimed split,
  and the ledger itself with reasons and caps.
- **Unlocking no longer waits for a checklist submission.** Logging your first
  workout unlocks it there and then.

### Bugs found

- **The rollup fed itself.** `_write_rollup` wrote the day's full base into
  `daily_xp.base_xp`, which `recompute_day` reads back as the CHECKLIST base. A
  workout's XP was read back as a checklist award on the next rebuild and
  survived deleting the workout, reappearing relabelled.
- **The leaderboard would have under-reported.** Badge XP is written after the
  day is rebuilt, so `daily_xp` was short by exactly the unlock - ledger 94,
  rollup 84.
- **Rebuilding history stamped today's streak on every past day.** Found by a
  user coming out 1 XP lighter than they went in, because their streak had since
  lapsed. `calculate_current_streak` now takes an `as_of` date.
- **Achievement metrics disagreed with the XP floors.** A warm-up-only workout
  unlocked "Rack Pulled" while earning nothing. Both now read `xp_config`.
- **The rebuild script did not unlock anything.** Seven logged workouts with
  "Logged your first workout" still locked, reading "7 of 1" - progress was
  right, and unlocking simply never ran because it happens on write paths.

### Also

`docs/operations/CI.md` corrected: required approvals were dropped from 1 to 0. They never
protected against outsiders - only write access does - so on a one-maintainer
repo the rule gated nobody but the maintainer, who cannot approve their own PR.
Everything else stayed, including the force-push block.

## R6 - Goals and Habits

The Paths JSON system moved into SQL, and goals were built on top. Full write-up
in [HABITS.md](../workspaces/HABITS.md).

### R6a - the migration

The riskiest change so far: Paths are the one feature used every single day, and
three different clients consume them.

- **It was a move, not a rewrite.** `load_user_paths()` returns byte-for-byte the
  payload it always did, so the Jinja app at `/`, `static/js/app.js` and the SPA's
  Today page all kept working untouched. The 245 tests predating the migration
  passed against the new storage without modification.
- **The string ids were carried across**, not replaced with integers -
  `daily_log.path_id`, `users.selected_path` and every client already reference
  them. Verified on the real database: 40 of 40 item ids survived.
- **The import is lazy, per-user and recorded** in `habit_imports`. Without that
  marker, a later edit removing a path would be silently undone on the next load.
- **`habit_completions` does not replace `daily_log.payload_json`.** The snapshot
  stays the authority for scoring - it is what makes rescoring safe - and the new
  table is the queryable index a JSON blob cannot be. Written in one transaction.
- **Schedules**: daily, weekdays, specific days, N times a week. Every migrated
  item became `daily`, which is what a path item has always been.
- **Per-habit streaks and adherence**, which is what the conversion was for.

Two bugs the new tests caught:

- A freshly registered account had no habits at all until it happened to hit a
  path endpoint. Registration now seeds them.
- The streak counter treated a logged "No" the same as "nothing logged yet". The
  first is a miss and breaks the streak; the second is just 09:00.

### R6b - goals, milestones, tasks

- **Nothing here feeds an attribute**, enforced structurally: `goals_api.py` is
  the only workspace blueprint with no recompute function injected, and a test
  asserts that declaring a goal achieved and completing every milestone moves no
  score. A goal is an intention plus a number you type in.
- **Progress has a source** - habits, milestones, metric or none - and the UI
  always shows which. Linked habits outrank a typed-in metric, so a goal claiming
  10 of 10 sessions while the habit behind it was never done reads 0%.
- **`none` returns null, not 0%.** Plenty of real goals have no number, and 0%
  would read as failure where the honest answer is "nothing to measure".
- **Abandoned is a status, not a deletion.** Goals you gave up on are the most
  informative in hindsight.
- Adherence divides by days elapsed rather than days the habit was due, so a
  once-a-fortnight habit cannot read as perfect while the goal goes nowhere.
- Tasks are deliberately thin - no projects, subtasks or dependencies.

### Caught in verification

- **`/api/habits` returned 40 habits**, because the four stock paths share most of
  their items and the list showed "What time did you wake up?" four times. It is
  now scoped to the path you are following, with `?all=1` for everything.
- **The goal cards broke the page on a phone.** Grid items default to
  `min-width: auto`, so a card would not shrink below its header and pushed the
  document into horizontal scroll - the same trap R5 hit with topic rows. The DOM
  probe that found it is worth reaching for on every new page.

### Operational

A database backup was taken before the migration. The existing `*.db` ignore rule
did not cover `.bak`, so it was briefly staged for commit; `.gitignore` now covers
database backups.

## R5 - Learning

Knowledge and Focus stopped running on checklist data alone. Full write-up in
[LEARNING.md](../workspaces/LEARNING.md).

- **Three tables** (`migrations/005_learning.sql`) - areas, topics and sessions,
  plus `weekly_study_minutes` on `user_profile`. Deliberately shallow: a deeper
  tree is a thing to maintain rather than a thing that helps you study.
- **`producers.learning_ratios()`** - study minutes feed Knowledge over a trailing
  window; block depth feeds Focus.
- **`learning_api.py`** - areas, topics, sessions and a composed dashboard.
- **Learning workspace** - a persistent session timer, manual logging, weekly
  goal, study-time trend, topic distribution, streak and block depth.

### The Focus signal

The brief asked for Focus to come from a self-reported focus rating. R4 had
already established why that is wrong, so Focus is derived from the *shape* of
study time instead - one two-hour block is deeper work than four half-hour ones
for the same total, and that is observable. The rating is recorded and charted,
and a test asserts it never reaches the producer.

Depth is a **duration-weighted mean block length**, `sum(d^2)/sum(d)`. The three
obvious statistics are all wrong: total minutes is Knowledge again, longest block
lets one good session hide a fragmented week, and a plain mean lets a stray
five-minute session drag a great day down - 120 minutes plus a 5-minute glance
scores 62, worse than the 120 alone. Weighting by duration asks "for a randomly
chosen minute of study, how long was the block it belonged to".

Sessions less than 15 minutes apart merge into one block; blocks are pooled per
day so they cannot span midnight; overlapping sessions do not double-count.

Knowledge and Focus join `MEASURABLE_ATTRIBUTES`. Only Discipline and Consistency
remain outside it now - the checklist is already direct evidence of discipline,
and nothing self-reports consistency at all.

### Bugs found in verification

- **The study-time chart lied by omission.** The endpoint returns only days with
  sessions, so the line ran straight from one study day to the next and a rest day
  read as continuity. Gaps are now filled with zero - but only between the first
  and last logged day, since extending the fill backwards would invent a history
  of not studying before you started.
- **A topic row broke the page on a phone.** Grid items default to
  `min-width: auto`, so the row refused to shrink below its three buttons and
  pushed the whole document into horizontal scroll. A DOM probe comparing
  `scrollWidth` against `clientWidth` located it immediately, and the same probe
  cleared Home, Today, Training, Nutrition and Lifestyle.
- **A ref was read during render** in the session timer. The ref was redundant -
  the effect already depends on the stored value and can close over it.
- **The "not scored" badge wrapped onto two lines** here and on Lifestyle.

### Streaks

Consecutive days studied, derived rather than stored. A streak counts as unbroken
if you studied yesterday even with nothing logged today - at 09:00 you have not
studied yet, and a counter that reset overnight would report a lost streak every
single morning.

## R4 - Nutrition and Lifestyle

Recovery stopped being `unobserved`, and `locked` is now empty: every attribute
has a data source. Full write-up in [NUTRITION.md](../workspaces/NUTRITION.md).

- **Seven tables** (`migrations/004_nutrition_lifestyle.sql`) at the grain of one
  thing eaten at one meal. `food_entries` deliberately does not denormalise
  macros - they are the food's per-100g values times grams, computed on read, so
  correcting a food corrects every meal that used it.
- **233-food curated library** in `data/foods.json`, per 100g because that is the
  only basis on which recipes compose. Chosen over an external API: no network
  dependency on every search, no rate limits, nothing extra to provision on AWS.
- **Recipes.** Describe a cooked dish, pick the ingredients, and it becomes one
  entry in the food picker. A recipe *is* a food (`source = 'recipe'`), so logging
  a dish and logging an ingredient are the same operation downstream. Macros are
  always derived, and editing a dish rescores every meal already logged with it.
- **Cooked weight is stored separately from the raw ingredient sum**, because rice
  absorbs water and roasting drives it off. Dividing by the raw total for a dish
  that lost a third of its mass would under-report every portion of it.
- **Sleep, hydration, steps, sunlight, mood, stress, energy, journal.**
- **Energy balance** against a Mifflin-St Jeor TDEE, with a `sources` map marking
  every number as set / estimated / unknown, and `tdee()` returning None rather
  than guessing.
- **`user_profile` arrived in R4 rather than R9**, since energy balance cannot
  exist without it. R9 expands the table rather than creating it.

### Scoring

Four new measured signals: sleep duration to Recovery, sleep schedule consistency
to Discipline, steps to Stamina, water and calorie adherence to Discipline.

- **Recovery joined `MEASURABLE_ATTRIBUTES`; Discipline deliberately did not.**
  Sleep is now loggable, so an unevidenced Recovery claim gets the 0.5 ceiling.
  But the checklist is already direct evidence of discipline, so sleep consistency
  and adherence are additional evidence rather than the only possible evidence -
  capping it would punish someone for not using a workspace.
- **Sleep is scored per night while steps use a trailing window.** Not an
  inconsistency: a rest day is not a failure, but a night you did not get is a
  real gap in recovery on that day. You cannot bank sleep.
- **Sleep consistency uses a circular spread.** As raw minutes past midnight,
  bedtimes of 23:50 and 00:10 look 23 hours apart, so the most disciplined
  possible sleeper would have scored the worst possible consistency.
- **Calories are scored two-sided.** A one-sided "more is better" reading would
  call a 4,000 kcal day against a 2,000 target perfect adherence.
- **`merge_measured()`** averages by weight where producers overlap. Two now feed
  Discipline and two feed Stamina; a plain dict update would have let whichever
  ran last silently win.
- **Mood, stress, energy and sleep quality are never scored.** They are
  self-reported feelings, and an app that scored them would be paying you to
  report feeling good.

### Bugs found and fixed

- **"Today" was UTC, not local.** `new Date().toISOString().slice(0, 10)` is the
  obvious way to get today's date and it is wrong: west of UTC it rolls over to
  tomorrow in the evening. At 20:02 in UTC-5 the Nutrition page asked for
  2026-09-15 and showed an empty day the API had 2,152 kcal of data for. Training
  had it too, where it would have dated a new workout tomorrow. `Today.tsx` had
  already solved this in R2 with a comment explaining why, and R3 and R4 each
  wrote the UTC version again - so all four now share one helper in
  `frontend/src/lib/date.ts`.
- **`entry_macros()` was handed a `sqlite3.Row`**, which has no `.get()`, so every
  request for a day with a logged meal raised AttributeError.
- **A partial profile PUT hit NOT NULL constraints.** "Just set my calorie target"
  merged `activity_level` and `goal` to None, which failed for any user without a
  profile row - i.e. on everyone's first edit.
- **`TrendChart` drew a 1-5 mood rating on an axis up to 8**, which makes a good
  week look like a mediocre one. It now takes an optional fixed `domain`.

## R3 - Training

The first feature that feeds the attribute engine measured data instead of
self-report. Full write-up in [TRAINING.md](../workspaces/TRAINING.md).

- **Six new tables** (`migrations/003_training.sql`) at the grain of the
  individual set. `workout_sessions` deliberately has no `UNIQUE(user_id, date)` -
  a morning lift and an evening run are two sessions. The exercise library uses
  two *partial* unique indexes, because SQLite treats `NULL`s as distinct and a
  plain `UNIQUE(user_id, slug)` would allow ten copies of every shared exercise.
- **85-exercise library** in `data/exercises.json`, synced on startup. Exercises
  removed from the file are archived, never deleted - someone may have logged sets
  against them.
- **`scoring/producers.py`**, the seam that turns sets into the same
  `(attribute, ratio)` shape the checklist produces. Agility is no longer `locked`:
  mobility work feeds it.
- **Routines** - named, ordered plans with target sets and reps. Starting one
  inherits its name and pre-fills the session. The plan is never persisted as
  training data; only what you actually lift is saved, and so only that is scored.
- **Training UI** - dashboard (volume trend, muscle balance, records, sessions,
  measurements), focused set logging, library picker, rest timer.

### Scoring problems found and fixed

- **The app paid you to lie.** With self-report capped at 0.75, ticking the
  "Workout" checkbox scored 75 while honestly logging a light week scored 62. The
  breakeven is `(4C−1)/3` - 67% of target at C=0.75, 33% at C=0.5. The ceiling is
  now 0.5 for measurable attributes only, and a test asserts every level of real
  training beats claiming it.
- **Starting was punished.** The first training day was measured against a full
  week's target, scoring a genuine session at 27%. The target is now pro-rated by
  the observed window.
- **Deleting all workouts left Strength at 100.** `recompute_scores()` returned
  early with no source data, orphaning the derived rows. `_prune_orphaned_scores()`
  removes rows whose source is gone.
- **Consistency scored a 5-day lapse as 100%.** The window was anchored to the
  last log rather than to today, so stopping looked identical to never starting.

### Training UI defects caught in verification

- **`StatCard` truncated its own value.** The hint was `shrink-0` while the value
  was allowed to truncate - exactly backwards - so a 16,710kg total rendered as
  "1".
- **Four-figure chart values rendered as "000"**, overflowing the axis gutter.
  `TrendChart` now compacts at 1,000 (`4.5k`) and the tooltip shows the full
  number.
- **The logging form remounted its inputs on every render.** Server sets were
  remapped through a key-minting function outside `useMemo`, so React saw fresh
  keys each pass and would have dropped focus mid-typing.
- **"Last time" quoted the session back at you.** Reopening a saved workout showed
  its own sets as previous performance, and its own lifts as the all-time best.
  `/api/exercises/<id>/history` now takes `?exclude_session=<id>`.
- **Routine-seeded sessions would have saved blank sets.** Planned rows counted
  toward "working sets" before anything was typed, and would have persisted as
  real logged sets on finish.

### Tooling

- `scripts/shoot.mjs` gained `SHOOT_EVAL`, which runs a snippet in the page before
  capture - modals, drawers and timers only exist after a click, so there was no
  URL that rendered them. It reports exceptions, which immediately caught a
  malformed snippet that had been silently producing empty screenshots.

## R2 prerequisites - scoring integrity fixes

Found while mapping the codebase for R2's attribute engine. All three are bugs in
already-shipped behaviour that would have poisoned any score derived from it.

- **Completion was measured wrong.** The client computes `completion_percent` as
  *answered* / total, and the wizard refuses to advance without an answer - so it
  reported 100% for a day answered entirely "No". The `perfect-day` badge keyed off
  it, so it fired on days that were nothing of the sort (the live account holds one
  such badge, earned on a 53%-complete day). Completion is now computed server-side
  in `compute_completion_percent()` from `_item_is_completed` and item weights; the
  client's number is ignored for scoring.
- **Stock Paths never received the shipped weights and icons.** A per-user path file
  is written once and never re-seeded from `DEFAULT_PATH_LIBRARY`, so accounts
  created before weights/icons existed kept `weight=1, icon='default'` on every
  item - flattening XP (a weight-3 item scored like a weight-1 one) and showing the
  same fallback artwork on every wizard step. `repair_default_path_items()` now
  re-attaches them on load, matching by exact item name and only touching items that
  still look untouched, so deliberate user edits to a stock Path survive.
- **Migrations never ran under gunicorn.** `init_db()` was called only under
  `if __name__ == '__main__'`, so a WSGI-served deployment would start against an
  unmigrated database. It now runs at import time (it is idempotent).
- **`pytest` did not work as documented.** Bare `pytest` failed with 32
  `ModuleNotFoundError` - only `python -m pytest` worked, because it puts the cwd on
  `sys.path`. Added `pytest.ini` with `pythonpath = .` so the documented command is
  the working one.

## Redesign R1 - Foundation

First phase of the product redesign (see [ROADMAP.md](ROADMAP.md)). Builds the
foundation the remaining nine phases sit on, without breaking the running app.

- **Frontend stack**: React 19 + Vite + TypeScript SPA in `frontend/`, served by
  Flask at `/app`. The classic Jinja app keeps serving `/` until R2 flips it. In
  dev, Vite proxies `/api` to Flask so the existing session cookie works unchanged -
  no CORS, no auth rewrite.
- **Design system**: dark charcoal token set (surfaces, ink, one brand accent, six
  category accents), Inter self-hosted, a six-step type scale with tabular numerals.
  Replaces the light theme from the previous visual pass. See
  [DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md).
- **App shell**: collapsible sidebar on desktop, thumb-reachable bottom tab bar plus
  overflow sheet on mobile, ten routed sections with honest "arrives in phase N"
  placeholders.
- **Component library**: Card, MetricCard, StatCard, ProgressCard, ProgressRing,
  AttributeBadge, ArtworkBadge, Button, Badge, EmptyState, Skeleton, Modal,
  ConfirmationDialog, DataTable, QueryBoundary, plus lazy-loaded radar and trend
  charts. Browsable at `/app/_design`.
- **Data layer**: typed fetch client + TanStack Query. `QueryBoundary` makes
  loading/error/empty/retry structural rather than per-component. The client detects
  Flask's *redirect*-to-login (rather than a 401) and bounces to sign-in properly.
- **Migrations**: numbered SQL files + a `schema_migrations` ledger replace the
  ad-hoc `CREATE TABLE IF NOT EXISTS` block. Resolves `migrations/` from `__file__`,
  not cwd - the test suite chdirs, so a cwd-relative path would break everything.
  See [DATA-MODEL.md](../architecture/DATA-MODEL.md).
- **Icons**: Lucide for UI chrome; the custom PNG artwork kept for achievements and
  attributes, now on a light disc since near-black line art disappears on a dark UI.
- **Performance**: Recharts (~300kB) split into its own lazy chunk - main bundle
  dropped from 716kB to 316kB.
- **Tooling**: `scripts/shoot.mjs` captures authenticated SPA screenshots over the
  DevTools Protocol (injects the session cookie, which plain headless `--screenshot`
  cannot).
- Tests: 16 -> 22, covering the migration ledger, idempotency, data preservation,
  and the SPA mount point.

## Visual redesign - light theme & icon system

Not one of the numbered roadmap phases - a UI pass that cuts across all of them.

- **Theme**: replaced the "Batman Dark Noir" look (animated conic-gradient spinning
  button borders, neon text-shadow glows, heavy colored box-shadows, dark gradient
  header) with a light, minimal theme - flat cards, a single restrained red accent,
  soft 1-2px shadows, no glow/animation effects.
- **Consolidation**: `login.html` had its own full inline `<style>` block (a second,
  slightly different copy of the theme) and never linked `style.css`; `admin.html`
  linked it but also carried its own inline `<style>` block. Both are gone now - one
  shared stylesheet, one set of tokens.
- **Icon system**: wired the custom-generated artwork in `artifacts/` in as real
  per-item icons instead of sitting unused on disk. `scripts/build_icons.py`
  (Pillow, dev-time only) auto-detects each source image's subject and crops a
  square around it, producing the 256x256 set in `static/images/icons/`. Every
  default-Path checklist item now carries a matching `icon` key (`ICON_KEYS` in
  `app.py`); custom items get an icon-picker (a grid of the same images) instead of
  a free-text emoji field. Rendered as small circular badges (`.icon-badge`/
  `.icon-badge-sm`) in the wizard, the header (replacing the 👤︎/🛡 emoji), the
  admin users table, and the custom-item list/preview.
- **Fix**: found while touching this code - `renderCustomItems()` (a dead leftover
  from an earlier "inline checklist form" implementation, targeting a
  `#customItemsContainer` that no longer exists in the DOM) was still being called
  from the real add/edit/delete custom-item paths and threw a `TypeError` every
  time, silently preventing the modal from closing and the visible list from
  refreshing after adding, editing, or deleting a custom item. Removed the dead
  function (and `removeCustomItem()`/`generateCustomItemInput()`/
  `toggleCustomSubResponse()`/`selectCustomRating()`, only ever called from it) and
  fixed the three call sites to refresh via the real `displayCustomItems()`.
- **Fix**: `.step-icon img { transform: scale(4) }` - a hack that blew up a 50px
  image 4x, presumably compensating for undersized source art - removed now that
  icons are generated at a proper resolution.

## Phase 2 - Gamification system

- **Add**: `daily_xp` and `user_badges` SQLite tables (`init_db()`), created
  alongside the existing ones.
- **Add**: per-item `weight` (1-5) on Path checklist items (`normalize_checklist_items`,
  Path editor UI); default Paths tuned with heavier weights on
  workout/study/deep-work items. See `docs/progression/GAMIFICATION.md` for the full scoring spec.
- **Add**: `calculate_daily_xp()`, `compute_level()`, `award_daily_xp()`, and
  `evaluate_badges()` in `app.py` - the scoring engine, hooked into the existing
  `/api/activities` "Daily Checklist" submission path.
- **Refactor**: pulled the streak-counting loop out of `/api/stats` into a shared
  `calculate_current_streak()`, since the XP engine needed the same logic.
- **Add**: `GET /api/gamification/summary` (XP/level/streak/badges) and
  `GET /api/leaderboard/<overall|monthly>` endpoints.
- **Add**: a Level/XP banner, Badges modal, and Leaderboard modal on the main
  dashboard (`templates/index.html`, `static/js/app.js`, `static/css/style.css`); a
  "badge unlocked" toast on checklist submission.
- **Add**: `tests/test_gamification.py` covering XP weighting, level thresholds, the
  streak multiplier, same-day resubmission (no double-counting), badge unlocks, and
  both leaderboards. Shared test fixtures moved to `tests/conftest.py`.

## Phase 1 - Foundation

- **Fix**: `handleDailyChecklistSubmit()` in `static/js/app.js` referenced
  `completionPercent`, a variable only ever declared inside an unrelated function
  (`populateWizardFromActivity()`). Submitting the daily checklist threw a
  `ReferenceError` client-side. Now computed locally from the answered/total custom
  item counts, same formula as before.
- **Fix**: `templates/index.html` had two elements with `id="checklistWizard"` - a
  dead static block of hardcoded checklist markup (wake time / coffee / breakfast /
  exercise / lunch / dinner radios) left over from before the dynamic wizard was
  introduced, and the real container the wizard populates. `getElementById` only
  ever found the first (dead) one. Removed the legacy block, along with the
  now-unused `toggleSubOptions()` / `getRadioValue()` helpers that only served it.
- **Change**: `SECRET_KEY`, Flask debug mode, and the SQLite DB path now come from
  environment variables (`python-dotenv` + `.env`) instead of being hardcoded in
  `app.py`. See `.env.example`.
- **Add**: `pytest` smoke tests (`tests/test_app.py`) covering registration/login,
  activity CRUD, the daily checklist submission path, and the paths API.
- **Add**: `gunicorn` to `requirements.txt` in preparation for Phase 3 (AWS).
- **Add**: this `docs/` set (`ARCHITECTURE.md`, `ROADMAP.md`, `CHANGELOG.md`) and a
  rewritten root `README.md`.
