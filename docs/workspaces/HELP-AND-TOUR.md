# Help and the walkthrough

A new member lands on Home with a dozen workspaces in the sidebar, an assistant
in the corner and no idea which of it matters on day one. The answer is short:
check in every day, and talk to Pulse when typing is slower than saying. The
walkthrough shows exactly that, in place, in about two minutes. Help is where
the rest of the answers live, for when a question comes up later.

## The walkthrough

An overlay that dims the page and spotlights the real element each step is
about, with a card beside it: title, text, step counter, Back, Skip step, Next,
Skip tour, and a link to the privacy policy.

| Step | Spotlights (`data-tour`, first visible wins) | Page |
|---|---|---|
| `welcome` | nothing, centred card | any |
| `home` | `home-today`, the Home hero | `/` |
| `checkin` | `home-checkin`, the Start check-in button | `/` |
| `workspaces` | `nav-main` (sidebar), else `bottom-nav` (phone) | any |
| `pulse` | `pulse-launcher`, the Ask Pulse button | any |
| `pulse-try` | centred card with a message composer | any |
| `history` | `today-history`, the History link on Today | `/today` |
| `achievements` | `nav-achievements`, else `topbar-level` (phone) | any |
| `settings` | `nav-settings`, else `nav-more` (phone) | any |
| `help` | `nav-help`, else `nav-more` (phone) | any |
| `done` | nothing, centred card | any |

The steps are data, in `frontend/src/components/tour/steps.ts`. Nav ids come from
`tourId()` in `navigation.ts`, so a new nav item is a valid target for free.

### Never a trap

- **Skip tour, Skip step and Escape work on every step.** Escape and Skip tour
  end it at once and record `skip`.
- **Missing elements don't block.** The sidebar is `display: none` on a phone,
  and the Pulse launcher doesn't render when Pulse has no API key. A step looks
  for its targets for 1.5 seconds and then shows a centred card.
- **The page can't change under a step.** A transparent layer catches clicks,
  but there is no focus trap and no scroll lock.

### The Pulse step sends nothing by itself

The card holds an editable message ("I had oats and a coffee for breakfast")
and two alternatives. Only **Send to Pulse** opens Pulse with it. Then the tour
records `pulse_complete` and pauses. Closing Pulse resumes it on the next step,
and a "Tour paused" pill on desktop offers Resume or Skip. If Pulse is off, the
step says so and Send is disabled.

### When it starts

`TourHost` (in the app shell) starts it once, on Home, when both hold:

- `GET /api/onboarding` says `should_prompt: false`: onboarding was finished or
  declined. `/welcome` is outside the shell, so the tour can't cover it.
- `GET /api/tutorial` says `should_start: true`: not finished, not skipped.

Both must be an explicit answer, so a failed request starts nothing. That is
also why the browser suites without a `/api/tutorial` fixture never see it.
A closed tab resumes at `last_step`. Help's "Replay the tour" fires `startTour()`
(`tourBus.ts`), which records `restart` and begins again.

## Progress on the server

`tutorial_api.py`, table `user_tutorials` (migration 037), one row per account.

```
GET /api/tutorial
  -> {version, last_step, completed_at, skipped_at, pulse_completed_at, should_start}

PUT /api/tutorial  {event, step?}
  event: 'step'           step is a short slug; stored as last_step
         'complete'       completed_at (first time only), last_step = 'done'
         'skip'           skipped_at (first time only)
         'pulse_complete' pulse_completed_at (first time only)
         'restart'        clears last_step and skipped_at, keeps the rest
  -> the state, plus newly_earned: [{code, name}]
```

`complete` and `pulse_complete` run `evaluate_badges` (injected from `app.py`),
so an achievement that reads this table unlocks and pays XP straight away.
`restart` never clears `completed_at` or `pulse_completed_at`: an earned
achievement stays earned. The row is deleted with the account.

## The Help page

`/help`, `frontend/src/pages/Help.tsx`. Four quick cards (the tour, Pulse,
connected apps, privacy), a search box, then topic groups in the two-column
grid the other pages use: getting started, the check-in, workspaces, Pulse,
achievements and XP, history and the lock, connected apps, data and privacy,
and an FAQ.

- Answers are plain strings, so search reads them. Every word must match.
  While searching, matches start open.
- "Try it" links deep-link into the app. The privacy policy is a server page,
  so it's a plain `<a href="/privacy">`.
- Pulse example messages each have their own Send button, shown only when
  Pulse is on.

## Tests

- `tests/test_tutorial.py`: the contract, validation, per-account isolation,
  the achievements hook and deletion.
- `frontend/tests/help-and-tour.mjs`: the whole tour at 1280 px, the phone
  fallbacks at 402 px, the Pulse step's send-only-on-press, Escape, replay from
  Help, search, and that the tour stays away during onboarding or after a skip.
