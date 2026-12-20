# Books and the weekly feed

I want the things I record to be useful when I come back to them. A recipe needs
its method. An exercise needs a reminder of the movement. A week of numbers
needs a little perspective.

## The books

Training → Exercise book opens the full exercise collection at `/training/book`.
The index groups exercises into muscle chapters, with individual movements
underneath. Search and the chapter selector jump directly to a page. The old
`/exercises` address redirects here.

Nutrition → Recipe book lives at `/nutrition/book`. New dishes and edits use the
same recipe builder as the nutrition log. Ingredients and cooking methods are
successive pages. `/recipes` redirects to the new address.

Journal lives in Lifestyle at `/lifestyle/journal`; `/journal` redirects there.
Its index groups dated entries by month. Pick
a date to write or ask for a draft from that day's recorded activity, then save
the entry. Unsaved text survives turning pages within the journal; leaving the
journal's workspace or reloading still requires saving first.

Each workspace pairs its stats with a small book cover. Clicking the cover
expands it into a near-full-window reader. Escape or Close book returns to the
workspace, restores focus to the cover, and keeps the reader's current page and
journal drafts while that workspace stays mounted. The Library (`/library`)
puts four covers on one shelf (the three books and the weekly paper), opening
the same data rather than separate copies.

The visual reference is the collectible-album feel of [Panini Digital
Collections](https://apps.apple.com/us/app/panini-digital-collections/id6450683397/).
The cloth covers, animated illustrations, paper, and turning leaves are drawn
in the app. There are no borrowed album assets.

On a wide screen, the book opens as a spread. Drag horizontally to move a leaf,
release to complete the turn, or let a short drag fall back into place. On a
phone, one page fits the screen and a horizontal swipe turns it. Vertical
scrolling still works. Previous/Next buttons and arrow keys provide the same
navigation, and reduced-motion preferences remove animated turns. Opening the
cover has a slower, lifted turn; ordinary leaves follow the drag with a small
bend and moving shadows. The unused half of a closed spread stays transparent
throughout the opening gesture rather than flashing an empty white page.

Every book ends on a back cover: the front's cloth and frame, blind-stamped
with the Neural Log mark and a closing line. A wide book closes onto it the way
it closes onto its front, and the weekly letter ends on a back page with the
date of the next edition. Turning past the back returns to the cover.

On a phone, a book opened from its cover is a locked, full-screen window. The
page header, search, toolbar and Previous/Next row step aside so the book fills
the screen and nothing behind it scrolls; what remains is a close button, an
Index button and the page count. The first book you open plays a short swipe
lesson once. A page's own scroll area pans vertically only, so a sideways
swipe anywhere on the page, including across a journal entry you are not
editing, turns it rather than being claimed by the browser as a scroll.

Exercise demonstrations use illustrated poses, with specific push-up and
pulldown variants. Both the library and book offer play/pause, half speed, and a
position slider. These remain movement-pattern previews; the written
instructions supply the exercise-specific setup.

## Weekly posts

The feed is private to the signed-in user. **Every Sunday at 8:00 AM in each
person's own time zone** the app writes the letter for the week ending that
Sunday, for every active account, synthetic accounts included. Nobody has to open the Feed or ask. Opening the Feed still requests a
missing review as a fallback, and older weeks can be requested from the date
picker.

### Which week a Sunday-morning letter covers

Letters are keyed by a Sunday (`week_end`) and cover Monday to that Sunday,
as they always have. The 8 AM letter is the one for *that* Sunday, so it reads
Monday to Saturday in full plus whatever Sunday already holds, usually last
night's sleep. The other choice, the Monday-to-Sunday that ended a week
earlier, would make every letter eight days stale. Anything logged later on
Sunday is not in that letter; "Update with latest logs" on the Feed rewrites
it. Until 8 AM on Sunday the Feed's latest week (`latest_week_end`) is the
previous Sunday, and a week cannot be requested before its Sunday 8 AM: the
Feed and the scheduler share `weekly_reviews.due_week_end()`.

The time zone is the account's (`users.time_zone`, migration 039, read through
`time_zones.user_time_zone()`; America/New_York until chosen), set in
Settings under **Time zone** with `GET`/`PUT /api/account/time-zone`.

### The Sunday scheduler

`weekly_reviews.py`. There is no cron in the container and no job queue, so a
daemon thread in each Gunicorn worker (started from `post_fork` in
`gunicorn.conf.py`, never in the dev server or tests) checks once a minute
whether anyone's letter is due and not yet done.

- **Due**: per account, the most recent Sunday at 08:00 in that account's
  zone, so daylight saving moves the UTC hour, not the local one. Kolkata's
  letters are written at 02:30 UTC, London's at 07:00 or 08:00, New York's at
  12:00 or 13:00. If the box was down, a letter is written when it comes back,
  for the person's latest week only, never a backlog.
- **Once**: `weekly_review_accounts` (migration 039) records each account's
  attempts and outcome for each week, and `finished_at` once it needs nothing
  more. `weekly_review_runs` (025) stays as the per-week summary: accounts,
  written, templated, already written, no activity, failed, and `finished_at`
  once every account that has reached the week is done.
- **Retried**: an account that failed (an expired key, the provider down, a
  budget reached) is tried again after 15 minutes, then 30 minutes, 1, 2, 4
  and 6 hours, for up to 8 attempts, on its own schedule. Accounts already
  written are skipped without an AI call. This was added after the Dec 13,
  2026 run: an expired key failed ten accounts, and the week was recorded as
  done anyway.
- **Zone changes**: the due week is worked out from the zone at that minute.
  A change moves someone's Sunday morning by at most about a day, and a letter
  is keyed by its Sunday (`weekly_posts` is UNIQUE on account and week), so a
  change can neither skip a week nor write one twice.
- **The switch from 9 PM Eastern** (Dec 2026): migration 039 marks the last
  week the old job finished as done for every account. Old and new letters
  use the same Sunday keys, so a letter the old job wrote is found, not
  rewritten.
- **One worker**: a lease in `job_leases`, renewed per account and expiring
  after five minutes, so a recycled worker hands over instead of blocking.
- **One review per account**: it calls the same `write_review()` as the Feed,
  with the same row claim, budget check and evidence. The per-person rate
  limit is skipped, since no button was pressed.

Without an OpenAI key nothing runs and nothing is recorded, so configuring the
assistant midweek still gets that week written. To run the due week by hand:
`docker compose exec app python weekly_reviews.py`. Add `--retry` to try
every account's due week again, finished or waiting, e.g. right after
replacing a key; accounts with a letter are skipped without an AI call.

### Sparse weeks: the template edition

A week with **fewer than three recorded days** is not sent to the AI. With so
little to go on, a written review mostly says it cannot say much, and it
costs a call to say it. `weekly_template.py` prints the edition instead, in the
same report shape (`assistant/weekly.py`'s `validate()` accepts both):

- **Nothing recorded:** "A quiet week on the record". A short note, a nod to
  last week if it had entries, and the three easiest first logs (sleep, a
  meal, a session). Not written for a week that ended before the account
  existed.
- **One or two days:** "One day / Two days on the record". It lists what was
  recorded, which areas had nothing, and where to add them. It doesn't read
  trends into two data points.

Template editions need no key, budget or rate limit. They are stored with
`model = 'template'`, the API marks them `source: 'template'`, and the
newspaper byline says "printed from your records, no AI". "Update with latest
logs" on a template edition asks the AI once the week has three recorded days. Set
`NEURAL_LOG_WEEKLY_REVIEWS=0` to turn the scheduler off.

Reviews are printed as a newspaper, **The Weekly Letter**, and turned with the
same page engine as the books (`PersonalBook`, with `kind="newspaper"`). That
way dragging, swiping, the arrow keys, reduced motion and the contents page
behave the same in both places. Every edition is one spread:

- **Front page:** a dateline with the edition number and the week, the
  headline, the summary with a drop cap, the byline, the "Your week in numbers"
  chart with its metric chips, and the recorded data table.
- **Inside page:** "What's working" and "Room to grow" side by side, then
  "Take one small step", the coverage note, and "Update with latest logs".

Editions run oldest to newest, and the paper opens on the latest one. The cover
is the nameplate, with this week's lead and the three previous headlines. The
**Editions** contents lists every front page by month. On a wide screen the
front page has to sit on the left of its spread. When the contents take an odd
number of pages, an "editor's desk" page fills the gap so the front page stays
on the left.

Pages are newsprint, so `feed.css` points the app's colour variables
(`--color-ink`, `--color-line`, the surfaces) to ink-on-paper inside each page.
The chart, its tooltip and the utility classes follow without knowing about it.
This changes presentation only, not generation or privacy settings.

The existing OpenAI chat model writes a headline, a short review, strengths,
opportunities, and practical next steps. It receives seven days of recorded
nutrition, training, sleep, hydration, steps, mood, and learning observations,
plus the preceding week for comparison. Journal text and account identity are
excluded. [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
and server-side validation keep the response within the post format.

Charts and tables use the saved database snapshot, not numbers generated by the
model. Missing observations remain unknown. The prompt asks for cautious
comparisons and optional actions, with no diagnoses or prescribed diets.

Migration `022_weekly_posts.sql` stores one post per user and week. Reopening a
post reuses it. “Update with latest logs” explicitly requests a new review and
replaces the snapshot after success. A failed refresh leaves the previous post
available. The existing assistant budget and rate limits apply, with usage
recorded under `weekly_feed`. Generation has a 22-second timeout and no SDK
retries, within the current server request timeout. A pending request reserves
its week to avoid duplicate provider calls; abandoned reservations expire after
three minutes.

An instance without an OpenAI key can still use the books and read saved posts.
Empty weeks do not trigger model requests.

## How it's built

The books are frontend work over data the workspaces already serve. The feed
is one blueprint with two writers: the Feed page when you open it, and the
Sunday scheduler. Both go through the same `write_review()`.

```mermaid
flowchart LR
  subgraph SPA["React SPA"]
    feed["Feed: The Weekly Letter<br/>[pages/Feed.tsx]"]
    books["Exercise, Recipe, Journal books<br/>[pages/ExerciseBook.tsx, RecipeBook.tsx, JournalBook.tsx]"]
    shelf["Library and workspace covers<br/>[pages/Library.tsx, ui/BookPreview.tsx]"]
    engine["Page-turning engine<br/>[ui/PersonalBook.tsx]"]
  end

  subgraph API["Flask"]
    fapi["Feed API: write_review<br/>[feed_api.py]"]
    tmpl["Template edition<br/>[weekly_template.py]"]
    sched["Sunday 8 AM local scheduler<br/>[weekly_reviews.py]"]
    gun["Worker start hook<br/>[gunicorn.conf.py]"]
    ws["Exercises, recipes, journal days<br/>[training_api.py, nutrition_api.py]"]
  end

  subgraph Pulse["Pulse"]
    gen["Weekly review writer<br/>[assistant/weekly.py]"]
    usage["Budget and rate limits<br/>[assistant/usage.py]"]
  end

  openai(["OpenAI chat model"])
  db[("SQLite<br/>weekly_posts, weekly_review_accounts,<br/>weekly_review_runs, job_leases, plus the logs")]

  shelf --> books & feed
  books & feed --> engine
  books --> ws
  books -->|"journal entries and drafts"| fapi
  feed -->|"GET/POST /api/feed/posts"| fapi
  gun -->|"post_fork"| sched -->|"once a minute, under a lease"| fapi
  fapi -->|"under 3 recorded days"| tmpl
  fapi -->|"3 or more"| gen --> openai
  fapi --> usage
  fapi & sched & ws --> db
```

- `feed_api.py` builds the snapshot (this week and the one before, from the
  logs), decides template or AI, claims the `weekly_posts` row and stores the
  result. It also serves the journal's entries (`/api/journal/entries`) and its
  draft from a day's records (`/api/journal/summary`), which you review before
  saving.
- `assistant/weekly.py` calls the model with a strict JSON schema, a 22-second
  timeout and no retries, validates the result, and records usage under
  `weekly_feed`.
- `weekly_reviews.py` runs only under Gunicorn. Each account's state for a
  week lives in `weekly_review_accounts`, the week's summary in
  `weekly_review_runs`, and its lease in `job_leases`.
- The exercise and recipe books read the same endpoints as Training and
  Nutrition. The journal reads and saves `lifestyle_days` through the Lifestyle
  routes.

## Tests

Backend coverage is in `tests/test_weekly_posts.py`, `tests/test_feed_api.py`,
`tests/test_weekly_reviews.py`, `tests/test_time_zone.py` and `tests/test_weekly_template.py`. Provider
calls are replaced with deterministic responses, including failures and
malformed output, so no API key is needed.

The browser check (`frontend/tests/books-feed.mjs`, part of
`npm run test:browser` in CI) also uses synthetic data and does not contact
OpenAI. It covers library covers, expanding readers, focus restoration, nested
recipe editors, workspace layouts, desktop dragging, cancelled turns, chapter
links, searches beyond the old 30-exercise limit, journal draft retention, feed
generation and reuse, charts, a real touch swipe, mobile width, and reduced
motion. See [CI.md](../operations/CI.md) for how it runs.
