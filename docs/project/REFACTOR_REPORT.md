# Refactor report: December 2026 cleanup

## Why this pass happened

The classic Jinja dashboard at `/classic` stopped being supported, and its last
links (on the sign-in page and in Settings) were removed. That left a 1,600-line
script, a stylesheet, a 30 MB pile of images and a handful of endpoints that no
screen could reach any more. At the same time the leaderboard was a known
bottleneck on the 1 GB instance (see [BENCHMARKING.md](../operations/BENCHMARKING.md)), several
list endpoints ran one query per row, and helpers had been copied from module to
module as the app grew.

The rule for everything below: no behaviour change a user could notice, except
that `/classic` is gone and some pages answer faster. API shapes are unchanged.
Migrations were only appended, never edited. Security-sensitive logic was left
alone for the parallel security review, apart from mechanical moves.

## Summary

- The classic dashboard is retired. `/classic` (and anything under it) redirects
  to `/`. Its templates, script, stylesheet, icon set, source art and six
  endpoints that only it called are gone.
- About 4,700 lines removed and 650 added across the branch (tests and docs
  included). Backend code went from 19,749 to 19,304 lines, frontend source from
  20,975 to 20,854, and the server-rendered pages and their static files from
  4,161 to 632. About 30 MB of tracked images are gone, and the Docker image
  sheds the 27 MB of source art it used to ship.
- The leaderboard is about ten times faster on a 1,000-account database
  (1,571 ms to 162 ms overall, 1,458 ms to 120 ms monthly).
- Goals, routines and study plan lists no longer run a query per row: 42 to 15
  statements for ten goals, 12 to 3 for ten routines.
- The app's first download is 34 kB smaller (361.1 kB to 327.1 kB; 110.8 kB to
  101.3 kB gzipped), because the Pulse panel now loads on its own.
- Backend tests: 789 before, 790 after. Two tests of removed endpoints were
  dropped; three were added. Frontend unit tests: 23 before, 25 after. All eight
  browser suites pass.

## What was removed, and how we know it was dead

Every item was checked by searching the backend, templates, tests, scripts and
the SPA for its name, route or file path.

| Removed | Proof it was dead |
|---|---|
| `/classic` route and `templates/index.html` | Nothing links to it since the sign-in page and Settings dropped their links. The route now redirects to `/`. |
| `static/js/app.js` (1,600 lines), `static/css/style.css` | Loaded only by `templates/index.html`. The sign-in page is self-contained. |
| `static/images/` (old logo and 12 raster icons) | Referenced only by `templates/index.html`. The SPA uses Lucide icons and its own logo. |
| `scripts/build_icons.py` and 13 PNGs of source art in `artifacts/` (27 MB) | The script only generated `static/images/icons/`; the art was only its input. Both remain in git history. |
| `GET/POST /api/activities`, `DELETE /api/activities/<id>` | Called only by `static/js/app.js`. The SPA logs days through `PUT /api/days/<date>`, which writes the same `activities` row. |
| `GET /api/milestones/<days>` ("milestone insights") | Called only by `static/js/app.js`. (Not to be confused with `PUT/DELETE /api/milestones/<id>`, the goal milestones, which stay.) |
| `PUT /api/user/profile` (rename account, pick a Path) | Called only by `static/js/app.js`. Paths were retired in migration 011, and the SPA has no rename. |
| `GET /api/admin/users/<id>/activities` | Called by nothing: not `Admin.tsx`, not the classic page, not tests. |
| `GET /api/stats` | Called only by `static/js/app.js`. The SPA's `useStats` hook existed but was never used. Also dropped from `scripts/benchmark.py`'s read mix. |
| Eight SPA query hooks: `useStats`, `usePaths`, `useWeeklyFeed`, `useUpdateFoodEntry`, `useLearningSessions`, `useGoals`, `useDeleteMilestone`, `useTasks` | Defined, never imported (knip, then grep). The endpoints behind them stay where something else uses them. |
| Nine SPA types (`Stats`, `ActivityByDate`, `PathsResponse`, `Path`, `Activity`, `WeeklyFeed`, `LearningSessionsResponse`, `GoalsResponse`, `TasksResponse`) | Referenced only by the removed hooks. |
| `components/ui/WorkspaceStory.tsx` and its CSS (`.workspace-story`, `.story-action`, `.story-nutrition`, `.story-lifestyle`) | Never imported. The CSS classes appear nowhere else. |
| `nutritionTableConfidence` (`lib/imageCapture.ts`) | Never imported. |
| `habits.save_paths` and `_save_habits` (about 105 lines) | No callers since Paths became read-only in migration 011. |
| `habits.TIME_BUCKET_CREDIT`, `analytics_api.METRICS_BY_KEY` | Never read (the scorer has its own copy of the credit ladder). |
| `assistant/cards._exercise_card` (the old muscle picker) | Superseded by `_area_card`; only two tests called it. Those tests now check `_area_card`, which makes the same promises (nothing pre-ticked, opens in the person's weight unit). |
| An unused `import scoring` in `training_api.py`, unused imports in `scripts/benchmark.py` and three test files, an unused local in the export | `ruff --select F`. |
| A `/classic` entry in the Vite dev proxy | The route only redirects now. |

### Kept on purpose

- **Excel export** (`/api/export/excel`): Settings links to it.
- **`static/js/csrf.js`**: the sign-in page posts with `fetch()` and needs it.
- **The `activities` table, the `milestones` table and the JSONL audit trail.**
  `PUT /api/days` still writes `activities` and appends to
  `artifacts/checklists/<user>.jsonl`. `milestones` is no longer written, but its
  rows are kept as history and account deletion still clears them.
- **`get_user_paths_file_path`**: no longer written, but account deletion still
  removes any pre-R6 `artifacts/paths/<user>.json` file, so it stays.
- **`GET /api/paths`** and the 410 answers for the retired Path writes: small,
  and the test suite reads the survey through `GET /api/paths`.
- **`habits.backfill_completions`**: no production caller, but it is a tested
  repair tool for rebuilding the per-habit index from `daily_log`.
- **The leaderboard API and `useLeaderboard`**: see the next section.

### What the classic dashboard took with it

- **Milestone insights are lost.** At 10, 25, 45, 70 and 100 days the classic
  page showed totals of the `activities` table: entry count, average progress
  score, distinct activity types, total duration and a per-type distribution.
  The SPA has nothing equivalent at those day marks. Analytics covers the same
  ground in more depth (period totals, comparisons, the heatmap, attribute
  movement), and the consistency achievements mark the streak milestones, but no
  screen says "here is your day-45 summary".
- **The leaderboard has no screen.** Its only UI was a modal on the classic
  dashboard. `GET /api/leaderboard/<overall|monthly>`, the `useLeaderboard` hook
  and the Settings opt-out all still work, so adding a card is small, but today
  nobody can see the board. This needs the owner's decision.
- **Account rename** went with `PUT /api/user/profile`. The SPA never offered it.

## What was refactored

| Before | After | Why |
|---|---|---|
| Eleven blueprints each defined the same five-line `_auth` wrapper (and the assistant an `_admin` one) to apply app.py's injected `login_required` at request time. | `api_support.deferred()`; each module says `_auth = deferred(lambda: _login_required)`. | One copy of the auth glue. Endpoint names and behaviour are identical, and the decorators keep their old names so no route changed. |
| `goals_api._owned` and `learning_api._owns`: the same "does this row belong to this user" query. | `api_support.owns()`, imported under the old names. | One ownership check to review. The logic is byte-for-byte the old one. |
| `cards.py`, `study.py`, `recipes.py` and `planning.py` each built cards, fields, slugs and short dates their own way. | `assistant/cardkit.py`: `choice_card`, `field`, `slug`, `short_date`. Each module keeps its local names (`_card`, `_field`, `_slug`, `_short`) as thin bindings. | Cards cannot drift apart. `tools.py`, which calls `recipes._slug` and `study._slug`, is untouched. The sleep form's hand-written field dictionaries now use `field()` too. |
| `hoursMinutes` and `duration` lived in `components/learning/format.ts`; Analytics repeated `duration` inline; Lifestyle had a different `hoursMinutes` under the same name. | `lib/duration.ts`, with a unit test. Lifestyle's padded "7h 05m" format is renamed `sleepLength`. | One home for duration labels; two different formats no longer share a name. |
| `Admin.tsx` had the repo's one lint warning (a `useMemo` missing `revoke`). | `revoke` is a stable `useCallback`. | `npm run lint` is now clean. |

The `[[tag]]` parse and format helpers in the assistant modules are also
duplicated, but they were deliberately left alone: tag handling is in the
security review's scope, and moving it here would collide with that branch.

## What was optimized, with measurements

All numbers come from `scripts/measure_queries.py` (added in this pass), run in
process on a throwaway database: 1,000 accounts with 200 days of check-ins each,
half on a live streak and all visible on the leaderboard, plus one viewer with 10
goals, 10 routines and 5 study plans. Timings are the median of five requests on
a desktop CPU, so read them as ratios rather than as production figures; an
earlier run of the "before" leaderboard measured 2,064 ms.

| Endpoint | Statements before | after | Median before | after |
|---|---|---|---|---|
| `/api/leaderboard/overall` | 1,004 | 1,004 | 1,571 ms | 162 ms |
| `/api/leaderboard/monthly` | 1,004 | 1,004 | 1,458 ms | 120 ms |
| `/api/goals/summary` | 44 | 17 | 12.5 ms | 5.6 ms |
| `/api/goals` | 42 | 15 | 10.3 ms | 4.9 ms |
| `/api/routines` | 12 | 3 | 6.5 ms | 5.7 ms |
| `/api/learning/plans` | 12 | 8 | 4.2 ms | 6.1 ms |

The small endpoints are within noise on time; the statement counts are the
point, because each statement is a round trip into SQLite that grows with the
list.

**The leaderboard.** It is still one streak query per account, but each one is
now cheap:

1. `calculate_current_streak` walks a user's dates newest-first and stops at
   the first gap. It used to read and parse every check-in the account had ever
   logged. The query streams off the covering `(user_id, date)` index, so the
   cost is the length of the current streak, not of the history.
2. Dates parse through `date.fromisoformat` when they are in canonical
   `YYYY-MM-DD` form, falling back to `strptime` otherwise. The set of accepted
   dates is exactly the same; a new test pins that equivalence, and another pins
   the streak's edge cases (gaps, duplicates, junk rows, `as_of`).
3. Migration 030 adds a covering `(user_id, date, total_xp)` index on
   `daily_xp`, so the XP sums never touch the table: the overall sum dropped from
   about 60 ms to 16 ms in isolation.
4. The monthly board filters by a date range instead of `LIKE '2026-12%'`. They
   select the same rows, but only the range can use the index: about 4 ms.

These four changes took the leaderboard from about 1.6 s to 0.16 s. What remains
is reading one row per streak day for accounts on a live streak. Storing each
user's streak when a check-in is saved would remove even that; see follow-ups.

**N+1 queries.** `_goal_payloads`, `_routine_payloads` and `_plan_items` load
the child rows for a whole list in one `IN (...)` query each, then group them in
Python. The single-row versions (`_goal_payload`, `_routine_payload`,
`_plan_payload`) call the batched ones, so there is one implementation. Per-goal
habit progress and per-plan minutes studied this week still run per row, because
each depends on that row's own date window.

**Indexes (migration 030).** Besides the covering `daily_xp` index:
`routines` had no index at all, so it gets `(user_id, archived)`. `daily_xp`,
`daily_log` and `daily_scores` each had an explicit `(user_id, date)` index on top
of the identical one SQLite builds for their `UNIQUE(user_id, date)`. SQLite
never picks a duplicate over its twin, so the duplicates only cost work on every
check-in; they are dropped. `scripts/check_migrations.py` passes.

**Excel export.** The workbook is built in memory and streamed. It used to be
saved to `exports/` on the server first, leaving a copy of every export anyone
ever took on disk.

**The first download.** The Pulse panel (its cards, forms and streaming chat) was
in the entry chunk. It is now its own 32.9 kB chunk (10.1 kB gzipped). The shell
ships only the launcher button, which prefetches the panel once the instance
reports an API key, so opening it does not wait on the network.

| Chunk | Before | After |
|---|---|---|
| Entry (`index-*.js`) | 361.1 kB (110.8 kB gzip) | 327.1 kB (101.3 kB gzip) |
| Pulse panel | in the entry chunk | 32.9 kB (10.1 kB gzip), lazy |
| Recharts (`chartTheme-*.js`) | 306.2 kB, lazy | unchanged |

Recharts is the largest chunk, but it is already lazy and only loads on pages
with a chart. Most of the rest of the entry chunk is `react-dom`.

## Docs updated

- **README.md**: dropped the "Classic tools" feature and the `/classic` setup
  note; the leaderboard's missing screen is stated plainly; the project tree now
  shows the blueprints, `api_support.py`, `assistant/`, the remaining
  templates and static file, and the scripts that exist; the docs index gained
  ANALYTICS, ONBOARDING, BOOKS-AND-FEED, AWS-LIGHTSAIL and this report.
- **docs/architecture/ARCHITECTURE.md**: rewritten to describe the system as it is (it still
  described pre-R6 JSON Paths, `update_user_profile` and the classic app), in the
  motivation-first style.
- **docs/project/ROADMAP.md**: the parity table and the "Retiring the Jinja app" story
  now end with the retirement, and say plainly what was not ported.
- **DATA-MODEL.md, DESIGN-SYSTEM.md, HABITS.md, HISTORY-AND-LOCKS.md,
  ONBOARDING.md, DEPLOYMENT.md, SECURITY.md** (now grouped under
  `docs/architecture/`, `docs/workspaces/`, `docs/operations/` and
  `docs/security/`): removed references to `/classic`,
  `static/js/app.js`, the icon pipeline, `/api/activities` and `exports/`.
- **docs/pulse/ASSISTANT.md**: links `assistant/cardkit.py`. The tool count (39) was
  checked and is unchanged.
- **docs/project/CHANGELOG.md**: an "Unreleased" entry for this pass, released
  as part of v2.2.0.
- **Inline**: module docstrings and comments in `app.py`, `habits.py`, `locks.py`,
  `assistant/tools.py`, `static/js/csrf.js`, the two templates, `vite.config.ts`
  and `.github/pull_request_template.md` no longer describe the classic app as
  live.

## Lines of code

Counted with `wc -l` over tracked files at the branch base (`ddbcf55`) and at the
end of this pass.

| | Before | After | Change |
|---|---|---|---|
| Backend Python (excluding tests) | 19,749 | 19,304 (19,425 with the new measurement script) | -445 |
| of which `app.py` | 2,393 | 2,154 | -239 |
| Tests (Python) | 11,319 | 11,309 | -10 |
| Frontend source (`frontend/src`, .ts/.tsx/.css) | 20,975 | 20,854 | -121 |
| Server-rendered pages and static JS/CSS | 4,161 | 632 | -3,529 |
| Tracked images | about 30.5 MB | 0 | -30.5 MB |

## Security notes for the security review

Spotted during this pass and deliberately not fixed here. Notes 1 and 2 were
since fixed by the [security review](../security/SECURITY_REVIEW.md) (findings 9
and 1): account deletion now clears the assistant's records, and new usernames
cannot contain characters that would collide.

1. **Deleting an account leaves personal data behind.** `delete_user` in
   `app.py` clears most tables but not `ai_conversations` (and so not
   `ai_messages`), `ai_proposals`, `ai_actions` (and `ai_action_entities`),
   `ai_suggestions`, `ai_usage`, `weekly_posts`, `study_plans`,
   `study_plan_items`, or the user's custom `exercises`. Pulse transcripts and
   the weekly letters are the most personal of these.
2. **Audit-trail file names can collide.** `get_checklist_file_path` maps every
   character other than letters, digits, `-` and `_` to `_`, and registration
   does not restrict usernames, so `bob.smith` and `bob_smith` share one JSONL
   file. Each sees the other's submissions appended to it, and deleting one
   account deletes the other's audit trail. Usernames also have no length limit.
3. **Old exports may still be on disk.** Before this pass every Excel export was
   written to `exports/` relative to the working directory. In production that
   is inside the container, so a redeploy clears it, but any long-running
   container still holds every export taken since it started.
4. **The leaderboard lists every visible account,** with no limit. That is the
   design (with an opt-out), but with no screen showing it any more, it may be
   worth deciding whether the endpoint should exist at all.
5. Removing `PUT /api/user/profile` also removed the only way to rename an
   account, and with it a path that renamed files on disk from user input.

## Follow-ups recommended but not done

- **Decide the leaderboard's future:** add a leaderboard card or page to the SPA
  (the hook and API are ready), or retire the endpoint and the Settings opt-out.
- **Decide on milestone insights:** rebuild a "day N" summary in Analytics, or
  leave them retired. The `milestones` table could then be dropped.
- **Store each user's current streak** when a check-in is saved (BENCHMARKING.md
  already suggests it). That makes the leaderboard O(accounts) with no per-day
  reads, and Home and XP rebuilds would get cheaper too.
- **Page the leaderboard** (top N plus the viewer's own rank). It changes the API
  shape, so it was out of scope here.
- **Consolidate the `[[tag]]` parse/format helpers** in `assistant/study.py`,
  `recipes.py` and `planning.py` once the security review's tag-handling changes
  have merged.
- **Split the longest functions.** `delete_user` and the admin routes in `app.py`
  are long but security-sensitive; `home_summary` and several assistant tools
  are long but readable. They were left alone to keep this diff mergeable.
- **Untrack `frontend/tsconfig.tsbuildinfo`.** It is a TypeScript build cache
  that changes whenever files are added or removed, and it was committed here
  only because it was already tracked. (Done: it is no longer tracked.)
- **Drop the retired Path write stubs** (the 410 answers) and move the test
  suite's survey helper off `GET /api/paths`, once nothing old could call them.
- **Clean up pre-R6 files** under `artifacts/paths/` and
  `artifacts/checklist_items/` on the production volume, if any remain.
