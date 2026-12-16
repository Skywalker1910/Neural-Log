# History and the 7-day edit lock

## Why

Every number Neural Log shows is computed from what you logged: the daily score, the eight attributes, XP, streaks, the leaderboard, the Sunday review. If last May's workouts could be rewritten today, so could all of those. A record has to settle at some point to mean anything.

A record also has to be correctable. You forget to log a night's sleep, or you enter 100 kg when you meant 10. A week is long enough to notice and short enough that nothing built on top of it has hardened.

So **logs can be changed for 7 days after their date; after that they are kept as recorded.**

## What is locked

| Locked after 7 days | Never locked |
|---|---|
| Daily check-ins | Goals and milestones |
| Workouts and their sets | Tasks |
| Meals (food entries) | Routines, recipes, custom foods |
| Sleep | Habits and survey questions |
| Lifestyle days (water, steps, mood, journal) | Profile and settings |
| Study sessions | |
| Body measurements | |

The left column records what happened. The right column holds plans and settings: changing them changes nothing that already happened.

There is no admin override. A lock you can lift on request is really a support ticket.

## Where it is enforced

`locks.py` is the rule. Every path that writes a log calls it, and a refused write answers **HTTP 423** with `{"code": "locked", "date": ..., "lock_days": 7}`:

- the SPA routes: `/api/days`, `/api/workouts`, `/api/nutrition/.../entries`, `/api/sleep`, `/api/lifestyle`, `/api/learning/sessions`, `/api/measurements`;
- the legacy `/api/activities` create and delete;
- the assistant, twice. It refuses to *queue* a locked day, so it can tell you why. It refuses again at *confirm*, because the card's date can be edited and a day can lock overnight. At confirm, an edit or deletion is checked against the stored row's date rather than the card's, and a logged entry with no valid date is refused, so blanking the date on the card does not skip the check.

Reading is never locked. In the app, a locked day opens read-only, with its controls disabled. A small lock icon sits in the top-right corner of that day's main box: the totals on Nutrition, the progress card on Today, the date strip on Lifestyle, and the session summary on a workout. The explanation is in the icon's tooltip and accessible name, not in a banner across every locked page (`components/ui/LockBadge.tsx`).

### Time zones

The server only knows UTC, and at 9 PM in New York it is already tomorrow in UTC. So the server allows one extra day. The browser applies the rule to your local date without that day, so it always locks at or before the server does. A button the app shows you will not bounce.

## History

Workspaces show the six most recent entries; **See all** (or **History**) opens `/history/<kind>`, one page for every kind of log:

- pick a date to see only that day, or clear it to see everything;
- newest or oldest first, 20 per page;
- each row links to where it is edited (the workout, that day's Nutrition or Lifestyle, the check-in for that date), or shows a lock once it is past the window.

Behind it is `GET /api/history/<kind>?from=&to=&sort=asc|desc&page=&per_page=` (`history_api.py`). It reduces every kind to the same row shape (`id, date, title, detail, href, locked`), so the client renders one list rather than seven.

## Tests

`tests/test_edit_lock.py` covers every write path, the assistant's two checks, plans staying editable, and History's paging, sorting and filtering. Most of the suite logs on fixed calendar dates, so `conftest.py` opens the window by default; tests about the lock opt back in with `@pytest.mark.edit_lock`.
