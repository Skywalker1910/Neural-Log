# Roadmap

Neural Log began as a daily checklist with XP attached. It now covers training,
food, sleep, study, goals, and the analytics that connect them, with an
assistant, Pulse, that can log, plan and answer questions across all of it.

This tracks where that's headed, in order. The build phases (R1 to R10, then
Ship) are all done and the app has been live since v1.0.0. What follows them is
release by release; [CHANGELOG.md](CHANGELOG.md) has the detail of each.

## Status

| Phase | What | Status |
|---|---|---|
| - | Foundation - bug fixes, config hardening, tests, docs | Done |
| - | Gamification - XP, levels, streaks, badges, leaderboards | Done |
| - | Visual pass - light theme, custom icon set | Superseded by R1 |
| R1 | Redesign foundation - toolchain, design system, shell, migrations | Done |
| R2 | Home + Today - attributes, radar, daily score, streaks | Done |
| R3 | Training - routines, exercise library, set logging, analytics | Done |
| R4 | Nutrition + Lifestyle - macros, hydration, sleep, mood | Done |
| R5 | Learning - subjects, sessions, knowledge analytics | Done |
| R6 | Goals + Habits - milestones, routines, streak sources | Done |
| R7 | Gamification depth - achievements, XP ledger, attributes | Done |
| UI | Interface pass - design language, the `/` cutover, standard icons | Done |
| R8 | Analytics - long-range trends, calendar, comparisons | Done |
| R9 | Onboarding - profile, baselines, BMR/TDEE, goal setup | Done |
| R10 | Polish - responsive, animation, a11y, performance | Done |
| Ship | **Harden, then deploy to AWS** — security prerequisites | Done |
| Ship | **Harden, then deploy to AWS** — package and deploy | Done |
| v1.0.0 | First production release | Shipped 2026-09-17 |
| v1.1.0 | The assistant (proposes, never writes) and backups that leave the instance | Shipped 2026-09-20 |
| v1.2.0 | The weekly letter, books, and the 7-day edit lock | Shipped 2026-12-15 |
| v2.0.0 | Pulse, the agentic assistant: changes land at once, with Undo | Shipped 2026-12-16 |
| v2.1.0 | Study plans, Learning redesign, goals/tasks/habits/routines with Pulse | Shipped 2026-12-16 |
| v2.2.0 | Security review, classic dashboard retired, phone fixes | Shipped 2026-12-17 |
| v2.3.0 | Pulse memory, notes, trend answers, inventory, dishes, plate photos | Shipped 2026-12-18 |
| v2.3.1 | Inventory category tiles, Analytics quadrants, docs grouped by area | Shipped 2026-12-18 |
| v2.3.2 | Check-in saves fixed | Shipped 2026-12-18 |
| v2.4.0 | MCP server: Neural Log in Claude and ChatGPT, behind its own sign-in | Shipped 2026-12-18 |
| v2.5.0 | Settings in zones, data download and account deletion, privacy policy, Help and a hands-on tour, Technology badges, time zones and the Sunday 8 AM letter | Shipped 2026-12-20 |
| v2.6.0 | Email through Amazon SES: request access and invitations, confirmed addresses, forgot password, the Sunday letter by email, product news, account and security notices | Shipped 2026-12-21 |
| v2.6.1 | HEAD requests never write: confirmation links survive mail scanners | Shipped 2026-12-21 |
| v2.7.0 | The admin center as its own app: one device, password and TOTP, zones | Shipped 2026-12-21 |
| v2.8.0 | Admin center branding and a Devices zone | Shipped 2026-12-21 |
| v2.8.1 | Pulse notes expire; only the most pressing show | Shipped 2026-12-22 |
| v2.9.0 | Every email redesigned; the weekly letter as a newspaper | Shipped 2026-12-22 |
| v2.9.1 | Pulse logs on your own today; only mainstream and institutional email can join | Shipped 2026-12-22 |
| Next | **UI improvements** - more pages with fewer boxes | In progress |

Shipping is last. It used to carry a re-platform with it - Next.js 16 on Amplify
SSR with DynamoDB - and as of 2026-09-17 it does not. The app deploys as it is,
Flask and SQLite included. [DEPLOYMENT.md](../operations/DEPLOYMENT.md) has the full reasoning;
the short version is that the argument which made the storage rewrite *mandatory*
expired when migration 011 moved Paths out of `artifacts/` and into SQL, and what
was left was a choice between $0/month and an app that was live.

The decision to keep the app on Flask + SQLite for the whole build was right for
its own reasons and those still hold: the data model kept moving all the way
through R6, so porting after R2 would have meant redesigning DynamoDB keys in
every phase. It just turns out the port at the end was not the small mechanical
job it was billed as - 71 endpoints, 35 tables, a scoring engine and 441 tests,
with analytics date-ranges and a leaderboard being the shapes DynamoDB handles
worst.

The re-platform is not cancelled, it is unblocked from the deploy. It becomes a
migration to make later if the bill justifies it, with a working app in hand
rather than a rewrite standing between the app and its users.

## Done before the redesign

**Foundation.** Fixed the wizard's `completionPercent` crash, removed duplicate
`#checklistWizard` markup, moved `SECRET_KEY`/debug/DB path into environment
variables, added a pytest smoke suite.

**Gamification.** Weighted checklist items award `weight * 10` XP; a level curve of
`50 * (level-1)^2` cumulative; a streak multiplier of +2%/day capped at +50%; eight
badges; overall and monthly leaderboards. Full spec:
[GAMIFICATION.md](../progression/GAMIFICATION.md).

**Visual pass.** A light minimal theme and a custom icon set generated from hand-made
artwork. The theme was replaced by R1's dark design system; the artwork survives, now
reserved for achievements and attributes.

## R1 - Redesign foundation (done)

The old frontend was 1,791 lines of string-template DOM code in one classic script.
Ten workspaces built that way is how you get the dead-code bugs the foundation phase
had to clean up. R1 replaced the *frontend* stack without touching the backend's
working endpoints:

- **React + Vite + TypeScript** SPA in `frontend/`, served by Flask at `/`. Flask
  serves the JSON API alongside the frontend; the legacy Jinja surfaces moved to
  `/classic` and were retired in December 2026.
- **Design system** - dark charcoal tokens, Inter, a type scale, category accents.
  See [DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md).
- **App shell** - sidebar on desktop, bottom tab bar on mobile, ten routed sections.
- **Component library** - cards, metrics, rings, tables, modals, empty states,
  skeletons, chart wrappers.
- **Data layer** - typed API client plus TanStack Query, so loading/error/empty/retry
  is structural rather than per-component.
- **Migrations** - numbered SQL files and a ledger table, replacing ad-hoc
  `CREATE TABLE IF NOT EXISTS`. See [DATA-MODEL.md](../architecture/DATA-MODEL.md).

The SPA now serves `/`. The classic Jinja app lived on at `/classic` until it was
retired in December 2026 (see *Retiring the Jinja app* below).

## R2 - Home and Today

The phase that makes the redesign worth using.

- **Scoring engine** - a single configurable module deriving the eight attributes
  (Discipline, Knowledge, Strength, Stamina, Agility, Recovery, Consistency, Focus)
  and the daily/discipline scores from logged behaviour. Formulas live in one place
  with adjustable weights, and use rolling averages so one missed day doesn't crater
  a score.
- **Home** - level, XP, discipline score, streaks, the attribute radar, today's
  progress, weekly trends, active goals, recent achievements, quick actions.
- **Today** - the full day as sections and a timeline; complete, skip, reschedule.
- **Seed data** - realistic demo data behind an explicit demo mode, so dashboards can
  be developed and reviewed without waiting weeks for real history.

- **Motion system** - the animation layer every later phase builds on, added here
  rather than saved for R10 so eight phases of UI are not retrofitted at the end.
The flip of `/` from the Jinja app to the SPA was planned for this phase and has
been **moved** - see *Retiring the Jinja app* below. Today replaces the checklist
wizard, but the wizard is only part of what that page does.

The Flask endpoints are now load-bearing for the whole build rather than throwaway
(the port moved to the end), so they are built properly - just not elaborately.

## Retiring the Jinja app

`/` stays on the legacy Jinja dashboard until the SPA can actually replace it. The
checklist wizard is the obvious feature, and Today covers that - but the same page
also carries Path management, custom checklist items, profile and password, the
badges and leaderboard modals, milestone insights, and Excel export. Flipping after
R2 would have traded a complete app for a prettier one missing most of its surface.

Parity is reached phase by phase, not in one step:

| Legacy feature | Replaced in |
|---|---|
| Daily checklist wizard | R2 (done - Today) |
| Stats, streaks, progress chart | R2 (done - Home) |
| Path management, custom items | R6 - Goals and Habits |
| Badges | R7 - Gamification depth (done - Achievements) |
| Leaderboard | Not ported - the API and its opt-out remain, with no screen |
| Excel export | R8 - Analytics (done - Settings) |
| Milestone insights | Not ported - retired with the classic dashboard |
| Profile, password, settings | R9 - Onboarding (done) |
| Admin dashboard | Done - `/admin` in the SPA |

**This plan was wrong, and the interface pass corrected it.** Waiting for parity
assumed the two apps were equally discoverable. They were not: `/login` redirects
to `/`, so signing in normally always landed on the classic dashboard, and the only
way to reach the redesign was to type `/app` by hand. Six phases of work were
invisible to the person they were built for, who reasonably reported the new
workspaces as missing.

Discoverability beat parity. `/` is now the SPA; the classic dashboard keeps its
own address at `/classic` for the handful of features that still only exist there,
and `/app` redirects so existing bookmarks keep working. Both still share one
database, so anything logged in either shows in both.

Retiring the Jinja templates was going to fall out of the Ship re-platform for
free, because a rewrite would have deleted them anyway. Once Ship deployed the
Flask app as it is, that became a separate job, finished in December 2026: the
admin panel had already moved to `/admin` in the SPA and export to Settings, so
the classic dashboard was removed and `/classic` now redirects to `/`. Milestone
insights and the leaderboard's only screen went with it; see
[REFACTOR_REPORT.md](REFACTOR_REPORT.md).

## R3 - Training

Done. See [TRAINING.md](../workspaces/TRAINING.md) for the full write-up.

Shipped: an 85-exercise library synced from `data/exercises.json`, set-by-set
logging with previous-performance hints and a timestamp-driven rest timer,
routines with target sets and reps that pre-fill a session, volume and
muscle-balance analytics, personal records, and body measurements.

This is also the phase where the attribute engine stopped running on self-report
alone. `scoring/producers.py` turns logged sets into measured signals for
Strength, Stamina and Agility - and Agility stopped being `locked`, because
mobility work now feeds it. Two scoring problems surfaced and were fixed here: a
perverse incentive where ticking a checkbox outscored an honestly logged light
week, and a ramp-up penalty that scored a genuine first session at 27% by
measuring one day against a full week's target.

Exercise demo animations remain designed-for but unshipped - no copyrighted
media.

## R4 - Nutrition and Lifestyle

Done. See [NUTRITION.md](../workspaces/NUTRITION.md) for the full write-up.

Shipped: a 233-food curated library, per-meal logging with macros and fibre, a
recipe builder that turns a cooked dish into a reusable food, hydration and step
tracking, sleep with duration and schedule consistency, mood/stress/energy, a
journal, and energy balance against an estimated TDEE with every estimate labelled
as one.

Recovery stopped being `unobserved` - sleep duration finally gives it data - and
Discipline gained its first measured signals in sleep consistency and target
adherence. `locked` is now empty: every attribute has a source.

The line this phase had to draw is between behaviour and feeling. Mood, stress,
energy and sleep quality are recorded and charted but never scored, because an
app that scored them would be paying you to report feeling good.

`user_profile` landed here rather than in R9 as planned, because energy balance
cannot exist without it. R9 expands the table rather than creating it.

## R5 - Learning

Done. See [LEARNING.md](../workspaces/LEARNING.md) for the full write-up.

Shipped: areas and topics, study sessions with a persistent timer and manual
logging, study-time trend, topic distribution, weekly goals, streaks, and block
depth. Knowledge and Focus stopped running on checklist data alone.

### The two decisions this phase turned on

**Focus is measured from the shape of study time, not from a rating.** The brief
asked for a self-reported focus rating, but R4 established that scoring a feeling
pays you to report feeling good. So Focus comes from uninterrupted block length
instead - one two-hour block is deeper work than four half-hour ones for the same
total, and that is observable. The rating is still recorded and charted; a test
asserts it never reaches the producer.

**Depth is a duration-weighted mean block length**, `sum(d^2)/sum(d)`. Total
minutes is just Knowledge again; longest block lets one good session hide a
fragmented week; a plain mean lets a stray five-minute session drag a great day
down. Weighting by duration asks "for a randomly chosen minute of study, how long
was the block it belonged to", which is the question Focus is actually asking.

Scope was held to the roadmap: no resource tracking (books, courses with progress)
and no spaced repetition. Both were considered and deliberately left out to keep
R5 the size of R3 and R4.

## R6 - Goals and Habits

Done. See [HABITS.md](../workspaces/HABITS.md) for the full write-up.

This is where the Paths JSON system converted into `habits` / `habit_completions`,
and it was the riskiest phase so far: Paths are the one feature used every day,
and they were consumed by the Jinja app at `/`, its `static/js/app.js` and the
SPA's Today page.

The conversion was deliberately a MOVE. `load_user_paths()` returns the same
payload it always did, so all three clients kept working untouched. The signal
that it worked is that the 245 tests predating the migration passed against the
new storage without modification, and that 40 of 40 item ids on the real account
survived.

Also shipped: real schedules (daily, weekdays, specific days, N times a week),
per-habit streaks and adherence, goals with categories, deadlines, milestones and
linked habits, and thin one-off tasks.

Nothing in Goals feeds an attribute, and that is enforced structurally -
`goals_api.py` is the only workspace blueprint with no recompute function
injected. A goal is an intention plus a number you type in; scoring it would pay
you to declare progress rather than make it. What *is* evidenced is the habits
underneath, so a goal linked to habits derives its progress from their real
completions and the UI always says where the number came from.

## R7 - Gamification depth

Done. See [XP.md](../progression/XP.md) for the full write-up.

The gap was bigger than the brief suggested: XP came only from the daily
checklist, so four phases of workspaces awarded nothing and the leaderboard
ranked people on box-ticking.

Shipped: a per-action XP ledger replacing day-granularity XP, every workspace
earning, evidence paying more than a claim, per-source daily caps and floors so
farming is pointless, a configurable level curve, 23 achievements across six
categories with real progress reporting, and the Achievements page.

The two decisions this phase turned on: **evidence beats a claim** - logging real
sets pays full while ticking "I trained" on the same day pays 40%, because the
sets are already being paid for that behaviour - and **caps make farming
pointless rather than merely difficult**, with `capped_from` recorded so a cap is
visible rather than an unexplained number.

Achievements stopped being lambdas and became a metric plus a threshold, which is
what lets a locked one say "8 of 10" instead of sitting greyed out.

## Interface pass

Not in the original plan. It happened because the redesign was unreachable in
normal use - see the cutover note above - and because the visual language had
drifted from what was asked for.

- **`/` serves the SPA.** The classic dashboard moves to `/classic` (since
  retired), `/app` redirects, and a catch-all serves the shell for client-side routes so a refresh
  on `/training/session/12` works. Unknown paths under `/api`, `/static` and
  `/assets` return 404 rather than the shell, decided *before* the auth check -
  otherwise a mistyped API path answers 302-to-login and a `fetch()` follows it
  and tries to parse the sign-in page as JSON.
- **Apple's design language**, applied to the tokens rather than page by page, so
  all ten workspaces inherited it at once. True black, frosted chrome, tight
  display type, pill buttons, one easing curve. See
  [DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md).
- **The custom PNG artwork is gone**, replaced by Lucide throughout. It was line
  art drawn for a light ground, so every glyph needed a pale disc to survive on a
  black UI.
- **A new sign-in page** in the same language, self-contained rather than linked
  to the classic light stylesheet.
- **Three horizontal-overflow bugs** fixed at 390px, all the same `min-width: auto`
  trap. `min-w-0` now lives in `Card` itself.

## R8 - Analytics

Period filters from 7 days to all time, trend charts across every tracked dimension,
a calendar heatmap where each day is coloured by adherence and clicking a date opens
that day's log, and period-over-period comparison. Full write-up in
[ANALYTICS.md](../workspaces/ANALYTICS.md).

The phase is really about one distinction. Every other workspace answers "what did
I do today"; this one answers "am I getting better", and the easy way to answer it
is to treat a day you did not log as a day you scored zero. Nine logged nights
summed and divided by thirty reports an average of 2h20m, which describes nothing
that happened. So unobserved days stay `null` all the way to the chart, averages
divide by observed days, and every figure carries the denominator it was computed
with.

That rule caught a real bug in live data: the engine writes `daily_score = 0` for
every unsubmitted day, so a user who had logged twice - scoring 100 and 95 - was
being shown a 30-day average of 13.0.

The Excel export and milestone insights that the parity table assigned to this
phase were reachable here rather than rebuilt: Export is a link in Settings,
pointing at the endpoint the classic dashboard already used. Milestone insights
were never rebuilt and went with the classic dashboard.

## R9 - Onboarding

The seven-step first-run flow, plus the Profile and Settings pages. Full write-up
in [ONBOARDING.md](../workspaces/ONBOARDING.md).

Every phase before this assumed the numbers it scores against already existed.
They did not: `user_profile` is created lazily, so an account could reach
Analytics with no height and no targets, and the engine would honestly report
nearly everything as unobserved - which reads as "this app is broken" rather than
"you have not told it anything yet".

The brief asked for behavioural scores to "start conservative and from
questionnaire answers". That is satisfied by the **targets**, not by the scores.
Onboarding sets the denominators the engine already measures against; it never
writes an attribute score, because a questionnaire answer is a claim and the
engine caps claims at half the range and reports `calibrating` until three days
of real history exist. A test pins that boundary.

Non-blocking by choice: a banner on Home rather than a redirect, and declining is
permanent, with the flow left reachable from Profile.

## R10 - Polish

Responsive review at every breakpoint, level-up animation, accessibility pass and
performance work - all measured rather than eyeballed. See the Performance and
Accessibility sections of [DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md).

It also fixed the weekly volume target, which had been flat for everyone and so
scored a deliberate twice-a-week programme permanently low. See
[TRAINING.md](../workspaces/TRAINING.md).

Two brief items were deliberately not done, because nothing demonstrated the
need: pagination (the XP ledger already takes a `limit`, and no other list is
unbounded in practice at 2-5 users) and further empty states (every data-backed
section already renders through `QueryBoundary`; the pages without an
`EmptyState` are ones that cannot be empty - Settings, Today's checklist, the
23-item achievement catalogue).

## Ship - Harden and deploy

The last phase, in two parts. See [DEPLOYMENT.md](../operations/DEPLOYMENT.md) for the host and
[SECURITY.md](../security/SECURITY.md) for what had to change first.

**Harden (done).** Everything that was fine on localhost and is not fine on a
domain. No hard-coded secret fallback - production refuses to boot without a real
`SECRET_KEY`. Registration defaults to invite-only in production, and the admin
bit is assigned by name rather than won by whoever registers first. Login rate
limiting, 10 per username and 30 per address in a 15-minute window, counted in a
table so it survives multiple gunicorn workers. CSRF as `SameSite=Lax` plus a
double-submit token, enforced in every environment so the whole suite exercises
it. `GET /logout` no longer signs you out. Structured JSON errors with the
traceback going to the log. And a leaderboard opt-out, because listing everyone's
name, XP and streak to everyone else was never something anybody agreed to.

**Deploy (done).** A Lightsail instance runs the Dockerized Flask/Gunicorn app
with SQLite on the instance disk and Caddy terminating TLS. Deployment is
automated: CI builds and tests the container image, and a merge to `main`
deploys it and verifies the running commit (see [CI.md](../operations/CI.md)).
Nightly backups, an S3 upload with write-only credentials, and restore tooling
are in place; see *Operations still open* below for what is not.

The legacy Jinja app was retired in December 2026; its admin surface had already
moved to `/admin`. See [REFACTOR_REPORT.md](REFACTOR_REPORT.md).

## After shipping: v1.0.0 to v2.3.0

Once the app was live, work moved from phases to releases, each tagged in git
and published as a GitHub release. In short:

- **v1.1.0** added the assistant, which proposed changes and wrote nothing until
  you pressed Save, and nightly backups uploaded to S3.
- **v1.2.0** gave the records back: a weekly letter every Sunday, books on a
  shelf, and a 7-day edit lock so the history you read is a history and not a
  draft. See [HISTORY-AND-LOCKS.md](../workspaces/HISTORY-AND-LOCKS.md).
- **v2.0.0** turned the assistant into Pulse, which makes the change, takes you
  to it and offers Undo. Only deletions wait for a tap.
- **v2.1.0** let Pulse plan: study plans, goals, tasks, habits, routines and
  targets, and redesigned Learning.
- **v2.2.0** was an outside-eyes pass: a security review and penetration test
  ([SECURITY_REVIEW.md](../security/SECURITY_REVIEW.md)), the classic dashboard
  retired ([REFACTOR_REPORT.md](REFACTOR_REPORT.md)), and phone fixes.
- **v2.3.0** made Pulse remember, leave short notes, answer trend questions
  with charts, and read a plate photo, and gave Nutrition an inventory and
  dishes. The plan behind it is [PULSE_ROADMAP.md](../pulse/PULSE_ROADMAP.md).

## Next

### UI improvements (in progress)

With Pulse's feature set settled for now, the next stretch is about the
interface: pages that grew one feature at a time have become crowded. Done so
far, released as v2.3.1:

- **Inventory as category tiles.** One short tile per category, one open at a
  time, tiles that never move, and each item's rarer actions behind a More menu.
- **Analytics in quadrants.** The numbers in one list on the left, Adherence
  and Attributes on the right, the line chart across the bottom.
- **A documentation restructure.** Docs grouped into folders by category, each
  with an architecture README and diagrams.

More pages will follow the same pattern: fewer boxes, the detail one tap away.

### An MCP server

Shipped in v2.4.0. Neural Log can be used from Claude and ChatGPT
as well as from Pulse inside the app. Pulse's tools already enforced ownership,
the 7-day lock and re-validation (see [ASSISTANT.md](../pulse/ASSISTANT.md)), so
the work was authentication: Neural Log is its own OAuth server, and an app acts
for an account only after its owner signs in and presses Allow. See
[MCP.md](../pulse/MCP.md).

### Operations still open

Small, and about the deployment rather than the app. See
[BACKUPS.md](../operations/BACKUPS.md) and
[DEPLOYMENT.md](../operations/DEPLOYMENT.md):

- **Confirm backups leave the instance.** The S3 upload is built; Admin, System
  status shows whether the last snapshot actually left. Until it does, losing
  the instance loses the snapshots too.
- **A restore drill on the live instance.** `scripts/drill.sh` exists; it has to
  be run there.
- **Nothing pages anyone.** Backup and health status show on a page an admin has
  to open. There is no alerting or uptime monitoring.
- **One region,** and no off-site copy of the environment file.

## Beyond

Architected for, not built now: wearables (Apple Health, Health Connect, Garmin),
smart scales, calendar integration, nutrition APIs and barcode scanning. The
constraint these place on today's decisions is simply that structured logs must
stay structured - no free-text soup where an entity belongs.

Two items that used to sit here have shipped: natural-language logging ("studied
ML for 90 minutes and did a chest workout") arrived with the assistant in v1.1.0,
and AI-generated plans with Pulse in v2.1.0 (study plans, goals, routines).
Nutrition labels are read from a photo rather than a barcode.

A native iOS client is **not planned**. It was dropped once the cost was clear: the
Apple Developer Program is $99/year purely to distribute to a handful of friends, and
since iOS 16.4 a Home Screen web app can be installed and receive push notifications for
$0. A PWA covers what a habit tracker needs; the native-only features that would justify
the fee - HealthKit, widgets, Siri Shortcuts, background sync - are all in *Beyond*
rather than planned work. The clean API boundary is still worth keeping, because it is
what makes a PWA (or a later native client, if HealthKit ever becomes the point) possible.
