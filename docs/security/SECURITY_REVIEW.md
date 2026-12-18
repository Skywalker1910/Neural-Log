# Security review and penetration test, December 2026

Neural Log holds people's training, meals, sleep, moods, journals and chat
transcripts with an assistant that can write to all of it. A handful of friends
use it on a public domain. [SECURITY.md](SECURITY.md) lists the controls the app
was built with. This review asked a different question: if one of those friends,
or a stranger, wanted to read someone else's data, change it, become admin or
knock the app over, could they?

Several could. The two that mattered most were a username that ran script in the
admin's browser and a login limit that any account holder could reset at will.
Most of the rest were the same small mistake in different places: an id from the
request looked up without asking whose row it was. Everything found is fixed
except the items in [Not fixed](#not-fixed), each of which says why.

## How it was tested

The code was read end to end for the usual classes of bug: authentication and
sessions, registration and invites, brute force, CSRF, ownership checks on every
route that takes an id, admin routes, SQL built from strings, XSS, open
redirects, path traversal, headers, error leakage, mass assignment, resource
exhaustion and the 7-day edit lock. Pulse, the assistant, got its own pass:
forged `[[...]]` tap tags, edited proposals, undo, budgets and prompt injection.

Each suspected issue was then tried against a local server on port 5001 with a
throwaway copy of the demo database and no OpenAI key, using two accounts,
`alice` (the victim) and `mallory` (the attacker). Pulse paths that need the
model were driven through the scripted fake provider the test suite already
uses. Nothing was sent to the production host or any other external host, and
resource issues were shown with one crafted request rather than a flood.

Every fix has a regression test in
[`tests/test_security_review.py`](../../tests/test_security_review.py), named for
the attack. All of them failed before the fix and pass after it.

## Summary

| # | Issue | Severity | Status | Where |
|---|---|---|---|---|
| 1 | Stored XSS through the username, run in the admin's browser | High | Fixed | `security.py`, `app.py` register and profile |
| 2 | Login rate limit reset by signing in to your own account | High | Fixed | `security.clear_login_failures` |
| 3 | Another account's custom foods readable through recipe ingredients | Medium | Fixed | `nutrition_api._load_ingredients` |
| 4 | Study session refiled under another account's topic | Medium | Fixed | `learning_api.session_detail` |
| 5 | Pulse: an edited proposal could use another account's food | Medium | Fixed | `assistant/tools.py` appliers |
| 6 | Pulse: an edited proposal could edit or delete a locked entry | Medium | Fixed | `assistant/tools.py` appliers |
| 7 | Changing a password left stolen sessions signed in | Medium | Fixed | `app.py`, migration 030 |
| 8 | Excel exports shared a per-second filename and piled up on disk | Low | Fixed | `app.export_excel` |
| 9 | Deleting an account left its chat transcripts and other records | Low | Fixed | `app.delete_user` |
| 10 | `ADMIN_USERNAME` was a standing promotion, not a bootstrap | Low | Fixed | `security.grants_admin` |
| 11 | A single-use invite code could be spent twice by racing it | Low | Fixed | `app.register`, `security.redeem_invite_code` |
| 12 | Registration had no password minimum, and bad bodies crashed it | Low | Fixed | `app.register`, `app.login` |
| 13 | One bad goal date made the Goals page a permanent 500 | Low | Fixed | `goals_api` |
| 14 | Login response time revealed whether a username exists | Low | Fixed | `app.login` |
| 15 | A workout could point at another account's routine | Low | Fixed | `training_api.workouts` |
| 16 | No security headers unless Caddy is in front; no CSP | Low | Partly fixed | `security.init_security_headers` |
| 17 | Non-numeric `?limit=` and similar query values return 500 | Low | Not fixed | several `int(request.args...)` |
| 18 | `GET /api/milestones/<n>` writes a row with a full activity dump on every call | Low | Resolved: the route went with `/classic` | was `app.get_milestone` |
| 19 | The legacy `/api/activities` accepts any date string and 500s on a missing one | Low | Resolved: the route went with `/classic` | was `app.activities` |
| 20 | Ten wrong passwords lock the real owner out for 15 minutes | Low | Not fixed, by design | `security.py` |
| 21 | No global spend cap on the assistant, and the per-minute limit is check-then-call | Low | Not fixed | `assistant/usage.py` |
| 22 | Signing out does not revoke the cookie on the server | Info | Not fixed | `app.logout` |
| 23 | Excel export writes cells starting with `=` as formulas | Info | Not fixed | `app.export_excel` |
| 24 | Logs can be dated in the future | Info | Not fixed | every log route |

## Findings

### 1. Stored XSS through the username (High, fixed)

**Why it matters.** A username is the one piece of one person's text that every
other account sees, on the leaderboard. The classic dashboard at `/classic`
builds the leaderboard table with `innerHTML` and no escaping
(`static/js/app.js`, `loadLeaderboard`). So a username was HTML, and it ran in the
browser of everyone who opened that page. The CSRF token is readable by script
on purpose, so injected script can do anything the viewer can. If the viewer is
the admin, that includes `POST /api/admin/users/<id>/toggle-admin` for the
attacker's own account.

**Demonstrated.**

```
PUT /api/user/profile   {"username": "<img src=x onerror=alert(document.cookie)>"}
-> 200
GET /api/leaderboard/overall   (as alice)
-> entries[0].username == "<img src=x onerror=alert(document.cookie)>"
```

Registration accepted the same name. The SPA escapes it, because React does;
the classic page does not.

**Fix.** Usernames must match `^[A-Za-z0-9_-]{2,32}$`, on registration and on
rename. Fixing it on the server closes it for every renderer, including any
future one, rather than relying on each to escape. Accounts created before the
rule keep their names and can still save their profile; only a *new* name is
checked. The same rule also makes the per-user files under `artifacts/` one per
account: the old filename sanitiser mapped `a.b` and `a_b` to the same file, so
deleting one account could delete the other's.

`/classic` has since been retired (v2.2.0), which removed the vulnerable page.

**Tests.** `test_a_username_cannot_carry_markup`, and, since the rename route
was removed with the classic dashboard,
`test_there_is_no_rename_route_left_to_smuggle_markup_through`.

### 2. Login rate limit reset by signing in to your own account (High, fixed)

**Why it matters.** The login limit allows ten failures per username and thirty
per address in fifteen minutes. That is what makes a six-character password
survivable. A successful sign-in cleared the failure record with
`DELETE ... WHERE username = ? OR ip = ?`, which deleted every failure from that
address, including those against *other* usernames. Anyone with an account could
guess nine times, sign in to their own account, and repeat without end.

**Demonstrated.** Twenty-five wrong passwords for `alice` from one address,
with a sign-in to `mallory` after every ninth, never got a 429.

**Fix.** A successful sign-in clears only that username's failures.

**Test.** `test_signing_in_to_your_own_account_does_not_reset_a_lockout_on_someone_elses`.

### 3. Another account's custom foods readable through a recipe (Medium, fixed)

**Why it matters.** Custom foods and recipes are private, and their names can be
personal: a clinic's shake, a family recipe. A recipe's ingredients were looked
up by food id with no owner check, and the new recipe echoed each ingredient's
name and macros back. Walking the ids listed every account's private foods.

**Demonstrated.**

```
POST /api/foods     (alice)    {"name": "Alice secret clinic shake", "kcal_per_100g": 99}  -> id 260
POST /api/recipes   (mallory)  {"name": "probe", "ingredients": [{"food_id": 260, "grams": 100}]}
-> 201, ingredients[0].name == "Alice secret clinic shake"
```

**Fix.** `_load_ingredients` takes the user id and resolves only library foods
and that user's own, for the recipe page and for Pulse's recipe save.

**Test.** `test_a_recipe_cannot_borrow_another_accounts_custom_food`.

### 4. Study session refiled under another account's topic (Medium, fixed)

**Why it matters.** Creating a study session checked that the topic was yours.
Editing one did not. A session moved onto someone else's topic showed that
topic's and area's names in the attacker's list. It also wrote to the victim's
page: area and topic totals sum sessions by topic, not by owner.

**Demonstrated.**

```
PUT /api/learning/sessions/<mallory's session>   {"topic_id": <alice's topic>}   -> 200
GET /api/learning/sessions   (mallory)  -> topic_name "Alice private topic", area_name "Alice private area"
GET /api/learning/areas      (alice)    -> "Alice private area" total_minutes 600
```

**Fix.** The edit makes the same ownership check as the create.

**Test.** `test_a_study_session_cannot_be_refiled_under_another_accounts_topic`.

### 5. Pulse: an edited proposal could use another account's food (Medium, fixed)

**Why it matters.** When Pulse proposes a change, the person can correct its
numbers before confirming. The corrected copy comes back from the browser.
`store._reconcile` makes sure it has the same actions of the same types, but
every value in it is the person's to write. The tools check food ids when the
model proposes, but the appliers trusted whatever came back. So a meal or a food
correction could log another account's custom food, and the Nutrition page then
showed its name and macros.

**Demonstrated** (through the fake provider, in the test): propose a meal with a
library food, confirm it with `items[0].food_id` set to alice's custom food,
then read the day.

**Fix.** The appliers check their ids again when they run: foods must be the
library's or the person's own (`_apply_meal`, `_apply_edit_food_entry`), and so
must exercises (`_apply_workout`). The other appliers already did.

**Tests.** `test_an_edited_meal_cannot_log_another_accounts_food`,
`test_an_edited_food_correction_cannot_point_at_another_accounts_food`.

### 6. Pulse: an edited proposal could edit or delete a locked entry (Medium, fixed)

**Why it matters.** Logs lock seven days after their date, so XP, streaks and
weekly letters cannot be rewritten after the fact. At confirm, Pulse checked the
lock against the action's `date`, and that date is one of the values the person
can change. Edits and deletions act on a stored row whose own date was never
checked. Ask Pulse to delete today's entry, then confirm with the id of an entry
from last month and the date blanked or set to today, and the locked entry was
deleted.

**Fix.** Edits and deletions are checked against the stored row's date. Actions
that log an entry (meal, sleep, lifestyle, study, check-in, workout) must carry a
real `YYYY-MM-DD` date, so blanking it fails instead of skipping the check. Edits
also record the row's date in their undo effect, so undo is held to the same lock.

**Tests.** `test_blanking_a_proposals_date_does_not_skip_the_edit_lock` (three
variants), `test_a_logged_entry_with_no_date_is_refused`.

### 7. Changing a password left stolen sessions signed in (Medium, fixed)

**Why it matters.** Sessions are signed cookies valid for thirty days, and the
server keeps no list of them. A cookie copied from a shared computer stayed
valid after the owner noticed and changed their password. Changing your password
is usually a response to exactly that.

**Demonstrated.** Two sessions for one account; the first changed the password;
the second still read `/api/current-user` with a 200.

**Fix.** Migration `030_session_version.sql` adds `users.session_version`. Each
session carries the version it was issued under, and `login_required` and
`admin_required` compare it on every request. They already loaded the user's row,
so this costs no extra query. A password change bumps the version and keeps the
current session. An admin reset bumps it and signs the account out. Cookies
issued before the migration carry no version and read as 0, the column default,
so the deploy signs nobody out.

**Tests.** `test_changing_your_password_signs_out_every_other_session`,
`test_an_admin_password_reset_signs_the_account_out`,
`test_a_session_from_before_the_upgrade_keeps_working`.

### 8. Excel exports shared a filename and piled up on disk (Low, fixed)

**Why it matters.** Each export was saved to `exports/neural_log_export_<YYYYmmdd_HHMMSS>.xlsx`
and sent from there. Two people exporting in the same second wrote to the same
path, so one could be sent the other's workbook. And every export ever made,
which is a person's full activity history, stayed on the server, outside the
backups' retention rules.

**Fix.** The workbook is built in memory and streamed. Nothing touches disk.

**Test.** `test_the_excel_export_is_built_in_memory`.

### 9. Deleting an account left records behind (Low, fixed)

**Why it matters.** "Delete a user and all their data" deleted the tracked
tables but not the assistant's: chat transcripts, suggestions, proposals, the
action log, weekly letters, study plans and custom exercises. Several of those
hold the person's own words. The schema declares `ON DELETE CASCADE` on some,
but SQLite enforces foreign keys only when `PRAGMA foreign_keys` is on, and the
app never turns it on, so the cascades never ran.

**Fix.** `delete_user` deletes them explicitly. `ai_usage` stays. It is the
spend ledger, holds no content, and the admin's cost report reads it. (Since
v2.3.0 the same pass also clears memories, Pulse notes and push subscriptions,
and unlinks Pulse traces by setting their `user_id` to NULL.)

**Test.** `test_deleting_an_account_takes_its_assistant_history_with_it`.

### 10. `ADMIN_USERNAME` was a standing promotion (Low, fixed)

**Why it matters.** Registering with the name in `ADMIN_USERNAME` made the
account an admin, whenever it happened. If the owner renamed their account, or
the named account was deleted, the next person with an invite code who typed
that name became an administrator.

**Fix.** The name grants admin only while no account holds admin.

**Test.** `test_the_named_admin_cannot_be_reregistered_once_an_admin_exists`.

### 11. A single-use invite could be spent twice (Low, fixed)

**Why it matters.** The code was checked, the account created and committed, and
only then was the code marked used, with no check that the marking happened. Two
sign-ups racing on one code could both pass the check, and both were created.

**Fix.** The account and the claim on the code are one transaction. If the claim
does not land (someone else took the code since the check), the account is
rolled back and the request gets a 403. The shared `REGISTRATION_CODE` stays
reusable, as designed.

**Test.** `test_a_single_use_invite_cannot_be_spent_twice_by_racing_it`.

### 12. Weak and malformed registrations (Low, fixed)

**Why it matters.** Changing a password required six characters. Registering did
not, so `{"password": "a"}` made an account. A body that was not a JSON object
(`null`, a list), or a username that was not a string, raised in the handler and
returned a 500.

**Fix.** Registration applies the six-character minimum. Malformed bodies get a
400, on registration and on login.

**Tests.** `test_registration_holds_the_same_password_minimum_as_a_password_change`,
`test_a_malformed_registration_is_a_400_not_a_crash`,
`test_a_login_body_that_is_not_an_object_is_refused_not_a_crash`.

### 13. One bad goal date broke the Goals page (Low, fixed)

**Why it matters.** Goal dates were stored as given and parsed on every read. One
`POST /api/goals {"title": "g", "target_date": "soon"}` made every later
`GET /api/goals` a 500, until the row was fixed in the database by hand. The
damage was limited to the person's own account, but it was permanent.

**Fix.** `target_date` and `started_on` must be `YYYY-MM-DD` on create and update.

**Test.** `test_a_goal_with_an_unreadable_date_is_refused_rather_than_breaking_the_page`.

### 14. Login timing revealed usernames (Low, fixed)

**Why it matters.** The error message for a wrong password and an unknown user
was already the same. But an unknown user skipped the password hash, so the
refusal came back noticeably faster.

**Fix.** An unknown username is checked against a dummy hash.

**Test.** `test_an_unknown_username_still_costs_a_password_hash`.

### 15. A workout could point at another account's routine (Low, fixed)

**Why it matters.** `POST /api/workouts` stored any `routine_id`. Little leaked,
but undo and the routine page treat "a session was trained from this routine" as
history, so another account's routine could be made undeletable.

**Fix.** A routine that is not yours is dropped from the session.

**Test.** `test_a_workout_cannot_claim_another_accounts_routine`.

### 16. Security headers only from Caddy (Low, partly fixed)

**Why it matters.** Caddy sets HSTS, `X-Frame-Options`, `nosniff` and a referrer
policy in production. Run the app any other way and none of them are there.
There was no Content-Security-Policy anywhere.

**Fix.** The app now sends `X-Frame-Options: DENY`, `X-Content-Type-Options:
nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` and
`Content-Security-Policy: frame-ancestors 'none'; object-src 'none'; base-uri
'self'; form-action 'self'`. Caddy's copies replace them, so nothing doubles up.

**Not done:** `script-src`. That is the directive that would have contained
finding 1, but the server-rendered sign-in page carries an inline script, so it
needs a nonce (or a move to a file) before it can be turned on. The classic
page is gone and the sign-out page has no script. See the recommendations below.

**Test.** `test_responses_carry_the_security_headers_without_a_proxy`.

## Not fixed

**17. Non-numeric query values return 500.** `?limit=abc` on
`/api/gamification/ledger`, `/api/workouts`, `/api/sleep`, `/api/learning/sessions`
and a few others hits a bare `int()`. The JSON 500 handler catches it and leaks
nothing, but it logs a traceback per request. It is a dozen call sites across
files being refactored in parallel, so it is left for that work: a shared
`int_arg(name, default, low, high)` like `history_api._int_arg`.

**18. `GET /api/milestones/<n>` writes on every call.** Each GET inserts a
`milestones` row with a JSON copy of all the account's activities. Only that
account's own requests can trigger it, because `SameSite=Lax` keeps cross-site
image requests from carrying the session. It is a classic-dashboard endpoint and
goes when `/classic` is retired.

**19. Legacy `/api/activities` accepts any date.** `POST /api/activities` stores
the date as given and raises on a missing one. It is the classic wizard's
endpoint, also going with `/classic`. The SPA uses `PUT /api/days/<date>`, which
validates.

**20. The per-username lockout can lock the owner out.** Ten wrong guesses lock
an account for fifteen minutes, whoever made them. That is the cost of a
per-account limit, and the trade the original design made deliberately. With
finding 2 fixed, an attacker can do no better than this, and the owner can sign
in again after fifteen minutes. A CAPTCHA, or a per-device trust cookie, would be
the next step if it is ever abused.

**21. No global assistant spend cap.** Budgets are per account ($0.75 a day,
$3 a month by default), so total spend scales with the number of accounts. The
per-minute limit counts calls already recorded, so several turns started at once
all pass the check before any is recorded. Each turn is capped at
`MAX_TOOL_ITERATIONS` (8) model calls, so the overshoot is bounded, but it is not
zero. An instance-wide monthly cap is a product decision about how the owner
wants to fail. Should it stop everyone, or only the heaviest user?

**22. Signing out does not revoke the cookie.** `POST /logout` clears the
browser's cookie. A copy taken earlier stays valid until it expires or the
password changes (finding 7). A "sign out everywhere" button that bumps
`session_version` would close this. It needs a UI decision, so it is not added
here.

**23. Formulas in the Excel export.** openpyxl writes a string starting with `=`
as a formula. The export contains only the exporter's own data, so this can only
target yourself. Prefixing such cells with `'` would neutralise it, if exports
ever include anyone else's text.

**24. Future dates.** Logs can be dated tomorrow or next year, which earns XP
early. XP rests on self-reported data anyway, so this is an integrity note, not
a hole.

## Checked and sound

- **CSRF.** Every non-GET request needs the double-submit token, including login,
  register and the JSON API. Tried without the header: 403. The session cookie is
  `HttpOnly`, `SameSite=Lax`, and `Secure` in production.
- **Admin routes.** Every `/api/admin/*` route is behind `admin_required`, which
  re-reads `is_admin` and `is_active` from the database on each request. Tried as
  a normal user: 403 on all of them, including `toggle-admin` on yourself.
- **Ownership on id routes.** Goals, milestones, tasks, habits, survey questions,
  routines, workouts, food entries, recipes, learning areas, topics, sessions,
  study plans and items, proposals, actions and undo all scope their lookup to
  the session's user. The exceptions were findings 3, 4, 5 and 15.
- **Pulse tap tags.** `[[save_plan=]]`, `[[save_goal=]]`, `[[save_recipe=]]`,
  `[[pick_recipe=]]`, `[[quiz_done=]]`, `[[task_done=]]`, `[[study item= / topic=]]`,
  `[[repeat=]]` and `[[routine=]]` carrying another account's ids all find nothing.
  Each lookup includes `user_id`. A parametrised test covers all ten.
- **Undo** of another account's action: "No such action". `_restore` also refuses
  rows whose `user_id` is not the caller's.
- **Prompt injection.** Every tool reads only the caller's own rows and the
  shipped libraries, so no other account's text reaches the model. The one
  shared text is the core survey, which only an admin can edit. A person can
  steer the model with their own data, but only against their own account.
  Deletions still wait for a tap, and every change has Undo.
- **SQL injection.** Every value is bound. The f-strings in SQL interpolate table
  and column names from server-side constants or whitelists (`DELETABLE`,
  `UNDOABLE_TABLES`, `TARGET_RANGES`, `PROFILE_FIELDS`, `KINDS`), never request text.
- **XSS in the SPA.** No `dangerouslySetInnerHTML` or `innerHTML` in `frontend/src`.
  No `|safe` in the templates. Weekly letters and feed text render through React.
- **Open redirects.** There is no `next=` parameter. `/app/<path>` redirects
  only to same-origin paths. A backslash is percent-encoded by Werkzeug
  (`/app/\evil.example` -> `/%5Cevil.example`).
- **Path traversal.** `/assets/` uses `send_from_directory`. Root icons are a
  fixed list in the route converter. `../` and `%2f` variants either 404 or are
  normalised to a path that only redirects to sign-in. Per-user
  files are named from a sanitised username.
- **Error responses.** JSON 500s carry a fixed message; tracebacks go to the log.
- **Mass assignment.** No update handler writes `is_admin`, `is_active`,
  `user_id` or `password_hash` from the request body.
- **Request size.** `MAX_CONTENT_LENGTH` is 8 MB. Label photos are sniffed by
  magic bytes and never written to disk.
- **Proxy trust.** Caddy overwrites `X-Forwarded-For`, gunicorn's port is only
  exposed on the compose network, and `ProxyFix` trusts exactly one hop.
- **Passwords** are hashed with Werkzeug's default (scrypt). Invite codes are
  `secrets.token_urlsafe(12)` and compared in constant time.
- **Secrets.** `scripts/check_repo_hygiene.py` passes, and a search of every
  commit on every branch for API keys, cloud keys and private keys found none.
- **Leaderboard cost.** Still O(accounts) streak calculations per request, as
  measured in [BENCHMARKING.md](../operations/BENCHMARKING.md). Fine at this size; it is the
  first thing to cache if the user count grows.

## Recommendations

1. **Turn on `script-src 'self'`** once the Jinja pages either move their inline
   scripts to files or get per-request nonces. With `/classic` retired that
   leaves only the sign-in page. This is the change that would
   make the next XSS harmless.
2. **Enable `PRAGMA foreign_keys = ON`** in `get_db_connection`, after checking
   that existing rows satisfy the constraints. The schema already says what
   should cascade; today none of it does.
3. **Shared query-argument parsing** (finding 17), so a bad query value is a 400.
4. **An instance-wide assistant budget** (finding 21), and claim the rate-limit
   slot before calling the provider rather than after.
5. **"Sign out everywhere"** in Settings, bumping `session_version` (finding 22).
6. **Breached-password check** at registration and change, against a local list
   of the most common passwords. No network call needed.

## After merging with the cleanup

This review ran in parallel with the code cleanup ([REFACTOR_REPORT.md](../project/REFACTOR_REPORT.md)),
which retired the classic dashboard. Once the two were merged:

- **Finding 1 has no sink left.** The classic leaderboard that rendered usernames
  with `innerHTML` is gone, and so is the rename route (`PUT /api/user/profile`),
  which only the classic page called. A username is now set only at
  registration, where the character rule applies. The rule stays as defence in
  depth: the SPA's admin and leaderboard views render usernames as text.
- **Findings 18 and 19 are resolved by removal.** `/api/milestones/<n>` and
  `/api/activities` went with the classic page.
- **Two points from the cleanup's security notes are still open.** Audit-trail
  files are named from a sanitised username, so two *existing* accounts such
  as `bob.smith` and `bob_smith` would share one; new names cannot collide,
  because the rule allows no `.`. A server that ran the old Excel export may
  still hold old workbooks in `exports/`, which is worth deleting once on the
  box. The leaderboard also still returns every visible account in one
  response (see the refactor report's follow-ups).

