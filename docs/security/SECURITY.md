# Security

Until September 2026 Neural Log had only ever run on localhost, and localhost
forgives a lot. A secret
key committed to a public repo is fine when the only person who can reach the app
is the person who wrote it. Registration open to anyone is fine when "anyone"
means you. A login form you can guess at forever is fine when there is nothing on
the other side of the network to guess from.

All of it stops being fine the moment the app has a domain. This is the list of
what changed, and why each item is on it.

Implementation lives in [`security.py`](../../security.py); the tests are
[`tests/test_security.py`](../../tests/test_security.py). For the shape of the
whole system (trust boundaries, what a write passes through, and the Pulse
safety model) start with the [security architecture](README.md).

## One switch

Everything keys off `NEURAL_LOG_ENV`. Development is the default and production
is opt-in, which looks like the wrong way round and is not: the development path
has to work with no setup at all, so with production as the default, getting the
app to run locally would mean *relaxing* something — and a relaxation set once in
a shell is a relaxation nobody remembers. Opting in to strict means the
strictness is written down in the deploy config, where it can be read back.

The three controls that differ between the two, and why each one has to:

| Control | Development | Production |
|---|---|---|
| `SECRET_KEY` | fixed dev literal | required; the app refuses to boot without it |
| Cookie `Secure` flag | off — there is no TLS on localhost | on |
| Registration | open | invite code required |

Everything else — CSRF, rate limiting, the error shape, the leaderboard opt-out —
is identical in both. That is deliberate. A control that is off in development is
a control exercised only by production, and production is the worst place to
discover it was wrong.

## The seven

### 1. No hard-coded secret fallback

Flask signs the session cookie with `SECRET_KEY`. Anyone who knows it can mint a
cookie claiming to be any user id, so a published constant is not a weak key —
it is no key at all, and the constant was in this public repository.

The literal still exists, still published, and is now unreachable in production:
`resolve_secret_key()` raises `ConfigurationError` at import rather than falling
back. A boot that fails loudly is recoverable in thirty seconds; a boot that
succeeds with a guessable session key is a problem nobody notices until it
matters.

### 2. Registration is closed unless you say otherwise

`REGISTRATION_MODE` is `open`, `invite` or `closed`, and defaults to **invite** in
production. Forgetting to configure it therefore shuts the door rather than
opening it.

Invite rather than closed is the default for a practical reason. Closed is safer
and means every new friend is a shell session and a manual `INSERT`, which in
practice means the app never gets new users — the friction lands on the owner,
not on an attacker, because an attacker was never going to register anyway.

The code is compared with `secrets.compare_digest`, so a wrong guess takes the
same time whether the first character is wrong or the last one is.

### 3. Admins are not users

No sign-up, invitation or account setting can make anyone an admin. Admins are
rows in their own `admins` table, created from a shell on the server
(`python -m admin.cli`), and they sign in to a separate application on its own
host. Reaching it takes an enrolled device certificate, a password and a TOTP
code. [The admin center](../admin/ADMIN-CENTER.md) has the details. Until v2.7
an admin was an app account with an `is_admin` bit, first assigned to whoever
registered first and later to `ADMIN_USERNAME`; both rules are gone.

### 4. Login rate limiting

Ten failures per username and thirty per source address, inside a sliding
fifteen-minute window. Both are needed and they catch different things: the
per-username limit stops a dictionary run against one account, and the per-IP
limit stops credential spraying — one password guessed against a hundred
usernames never trips a per-account counter, and at 2–5 users the usernames are
the easy half of the guess.

Two details that are easy to get wrong:

- **The limit is checked before the password is.** Checking the password first
  would leak the answer — whoever is guessing learns they got it right, from a
  response that was supposed to tell them nothing.
- **The counter is a table, not a variable.** An in-process counter is the
  obvious cheap answer right up until the app runs under gunicorn with four
  workers, at which point there are four counters, each allowing the full quota,
  and the limit is silently four times what it says.

A successful login clears that account's failures, so the table holds "failures
since this last worked" rather than a login history — which is both the number
the limiter wants and less to leak. Only that account's: it used to clear every
failure from the caller's address too, which let anyone with an account reset
both limits by signing in to their own between guesses (fixed in the
[December 2026 review](SECURITY_REVIEW.md)). An unknown username is hashed
against a dummy, so the time a refusal takes does not reveal whether the account
exists. Rows older than the window are deleted on write, so it
stays the size of the window rather than the size of history.

### 5. CSRF, and `GET /logout`

Two layers, because the outer one is one header away from being wrong.

**`SameSite=Lax` on the session cookie** means the browser will not attach it to
a cross-site POST at all. In every browser released in years, that alone is most
of CSRF handled.

**A double-submit token** is the second lock. The server sets a `csrf_token`
cookie; the client echoes it in an `X-CSRF-Token` header; the two must match.
This works because of the same-origin policy, not because the token is secret: a
page on another origin can *cause* your browser to send a request carrying your
cookies, but it cannot *read* those cookies to copy one into a header. So a
request that echoes the cookie back must have come from a page on this origin.

That is also why this one cookie is deliberately **not** `HttpOnly`. It is the
only cookie the app's own JavaScript has to read, and it is not a credential —
knowing it grants nothing, because the session cookie is what authenticates and
that one stays unreadable.

`GET /logout` used to clear the session, which meant any page anywhere could sign
you out with an invisible `<img src="https://neurallog.../logout">`. A nuisance
rather than a breach, and also the plainest possible example of the rule the rest
of this section enforces: a request the user did not make should not change their
state. `POST` now does the signing out; `GET` renders a confirmation, so old
links and bookmarks still land somewhere sensible.

### 6. Session cookie flags

`HttpOnly` keeps the session cookie out of `document.cookie`, so an injected
script cannot read it. `SameSite=Lax` is described above. `Secure` means never
send it over plain HTTP — true in production, impossible on localhost, and the
one flag that has to vary by environment.

Sessions are permanent with a 30-day lifetime, so a friend checking in every few
days is not signed out between visits.

A session is a signed cookie, so the server has no list of sessions to delete.
Instead each cookie carries the account's `session_version` from when it was
issued (migration 030), and every request compares it. Changing your password,
or an admin resetting it, bumps the number and signs out every other session.
Signing out on one device still only clears that device's cookie.

### 7. Structured error responses

Flask's default 500 with debug off is a bare HTML page; with debug on it is an
interactive Python console. The first cannot be read by `fetch()` — it surfaces
three layers away as `unexpected token < in JSON at position 0` — and the second
is a remote shell.

Every error now returns the same JSON shape the client already knows how to read,
with the traceback going to the log instead of the response. The handler stands
aside under `TESTING` and `DEBUG`, because a catch-all that turns every bug into
a tidy 500 is exactly what you do not want while writing the bug: pytest would
report `assert 500 == 200` where it used to report the line number.

### Plus one: the leaderboard opt-out

Not a security control in the usual sense, which is why it was the easiest to
keep postponing. The leaderboard lists every account's name, XP and current
streak to every other account, and there was no way to decline. Among friends who
all opted into a shared tracker that is the feature — and it is still not
something anyone agreed to. "You can stop using the app" is not consent.

Settings → Privacy hides you. Opting out removes the row rather than anonymising
it: among five people, a blanked-out entry between two named ones is not
anonymous, because everyone can name you by elimination.

The response carries `viewer_hidden` so the page can say *you asked to be hidden*
rather than leaving someone to wonder why they are missing from a board they are
looking at.

### Plus two: usernames and response headers

A username is the one piece of one person's text that every other account sees,
on the leaderboard. Usernames are now 2-32 letters, digits, underscores or
hyphens, checked at registration, so no renderer has to be trusted to escape
them. There is no rename route any more: it went with the classic dashboard in
v2.2.0, so registration is the only place a username is set. Passwords need six characters on registration, as they already
did on change.

The app sends `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, a
referrer policy and a narrow Content-Security-Policy itself, rather than relying
on Caddy alone. Caddy still adds HSTS.

### Plus three: ownership, Pulse and account deletion

These came later, from the [December 2026 review](SECURITY_REVIEW.md) and the
releases since, and the [security architecture](README.md) covers them in
detail.

**Every id is checked for an owner.** A request that names another row (a
topic, a goal, a food, a routine) goes through `api_support.owns()` or an
equivalent scoped lookup, so an id from someone else's account finds nothing.

**Pulse cannot write what the person could not.** Its write tools queue a
proposal rather than writing. A card the person edits before saving is
reconciled against what was proposed (`assistant/store.py`, `_reconcile`): the
values may change, the number, type and order of actions may not. The appliers
then re-check ownership and the 7-day lock against the stored row's date. Model
numbers are not trusted for nutrition: a label is transcribed and the code does
the arithmetic, and a recognised food's nutrition always comes from its food
row. Photos are never stored, every model call is sent with `store=False`, and
each account has daily, monthly and per-minute limits on assistant use
(`assistant/usage.py`).

**Deleting an account deletes the person.** Every table is cleared explicitly,
because SQLite's foreign keys are not enforced here and cascades never fire.
That includes chat history, memories, Pulse notes and push subscriptions. The
spend ledger (`ai_usage`) stays, and Pulse traces stay with `user_id` set to
NULL; neither holds message content.

## How this is tested

`tests/test_security.py` covers each control directly — 30 tests — and
`tests/test_security_review.py` replays every attack from the
[December 2026 review](SECURITY_REVIEW.md). But the important coverage is not
there.

CSRF is a `before_request` hook, so **every test in the backend suite passes
through it**, and there are now more than 1,100 of them. `conftest.CsrfClient` is what makes them pass: a test client
that behaves like a browser the server has met before, holding the cookie and
echoing it back on writes. Delete the hook and the suite still passes. Delete the
token from the client and several hundred tests fail.

That arrangement is on purpose. A test about recipe servings should be about
recipe servings; the day it also has to thread a security token through by hand
is the day someone disables the token in tests.

## Real data never enters git

The repository is public, and the app holds people's training, meals, sleep,
habits and daily check-ins. The rule is simple: **nothing a real person entered,
and nothing that unlocks the deployment, is ever tracked by git.** That covers
databases and their backups, exports, the per-user files under `artifacts/`,
`.env` files, keys, and the credential manifests `synthetic_accounts.py`
writes.

`.gitignore` lists all of these, but it is advice: `git add -f` ignores it, and a
file tracked before the rule existed stays tracked. So `scripts/check_repo_hygiene.py`
enforces it. It runs in CI as **Repository hygiene**, and the container image is
not built until it passes, so a violation cannot reach production. It fails on
any tracked file in those places, and on any tracked content shaped like a live
credential: cloud keys, private keys, tokens, or a real-looking `SECRET_KEY`,
`OPENAI_API_KEY` or `REGISTRATION_CODE`.

### What history already holds

An audit of every commit on every branch in December 2026 found:

| What | Finding |
|---|---|
| Credentials | None. No API, cloud or private keys, tokens, or real secret values, ever. Nothing to rotate. |
| Databases, backups, exports, daily check-in logs, `.env` | Never committed. |
| Personal data | Two habit-settings files, `artifacts/paths/<user>.json` and `artifacts/checklist_items/<user>.json`: checklist questions, answer options, the selected Path and two custom habit names. No answers or logs. Tracked from the first commit until `7b04329` (2026-09-13). |
| Commit metadata | Author email on early commits. Commits now use a GitHub noreply address. |

The two files were left in history deliberately. They hold settings, not
activity. Rewriting would change every commit ID and break the links from pull
requests, release tags and the commit-tagged images the deploy relies on. And it
would not finish the job: GitHub keeps pull request #1's commits, which only
GitHub Support can purge. If something sensitive is ever pushed, the order is:
**rotate first** (a pushed secret is public the moment it lands), then rewrite
with `git filter-repo`, then ask GitHub Support to purge cached views and
pull-request refs.

## What is still not done

Honest list, in rough order of how much it would matter:

- **No password strength rule** beyond six characters, and no check against known
  breached passwords.
- **No `script-src` in the Content-Security-Policy.** The classic dashboard is
  gone, but the server-rendered sign-in page still carries an inline script,
  which needs a nonce or a move to a file first. See
  [SECURITY_REVIEW.md](SECURITY_REVIEW.md).
- **Signing out clears only this device's cookie.** There is no "sign out
  everywhere" button yet; changing the password is the way to end every other
  session.
- **Assistant budgets are per account.** There is no instance-wide cap, so total
  spend scales with the number of accounts.
- **No account recovery.** Forgetting your password means asking the owner to
  reset it. Email-based reset needs a mail sender and is its own attack surface.
- **No 2FA.**
- **No audit log** of administrative actions.
- **Registration codes are shared, not per-invite**, so one leaked code is one
  environment-variable change away from being fixed, but until then it is a code
  anyone who has it can use repeatedly.

## Related

- [README.md](README.md) — the security architecture, with diagrams
- [SECURITY_REVIEW.md](SECURITY_REVIEW.md) — the December 2026 review and penetration test
- [ASSISTANT.md](../pulse/ASSISTANT.md) — how Pulse works
- [DEPLOYMENT.md](../operations/DEPLOYMENT.md) — where the app runs and what it costs
- [ARCHITECTURE.md](../architecture/ARCHITECTURE.md) — how the app is put together
