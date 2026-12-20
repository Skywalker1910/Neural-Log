# Help and the walkthrough

A new member lands on Home with a dozen workspaces in the sidebar, an assistant
in the corner and no idea which of it matters on day one. The answer is short:
check in every day, and talk to Pulse when typing is slower than saying. The
walkthrough shows exactly that, in place, and has you try each for real. Help is where
the rest of the answers live, for when a question comes up later.

## The walkthrough

Twelve steps: seven that point at something, and five where you do the thing
for real. An overlay explains each one with a card: title, text, step counter,
Back, Skip step, Skip tour, and a link to the privacy policy.

| Step | Kind | Points at (`data-tour`, first visible wins) | Done when |
|---|---|---|---|
| `welcome` | plain | nothing, centred card | Next |
| `home` | plain | `home-today`, the Home hero (on `/`) | Next |
| `checkin` | practice | `today-checkin`, the check-in deck (on `/today`) | Save day succeeds: `day-saved` |
| `workspaces` | plain | `nav-main` (sidebar), else `bottom-nav` (phone) | Next |
| `pulse` | plain | `pulse-launcher`, the Ask Pulse button | Next |
| `pulse-try` | practice | `pulse-launcher`, then `pulse-panel` once Pulse is open | Pulse logs something: `pulse-applied` |
| `history` | practice | `today-history`, the History link (on `/today`) | the address becomes `/history…` |
| `achievements` | practice | `nav-achievements`, else `topbar-level` (phone) | the address becomes `/achievements` |
| `timezone` | practice | `settings-time-zone` (opens `/settings?zone=account`) | the zone closes through Save and close or Done: `settings-saved:account` |
| `settings` | plain | `settings-apps`, the Apps and integrations tile (on `/settings`) | Next |
| `help` | plain | `nav-help`, else `nav-more` (phone) | Next |
| `done` | plain | nothing, centred card | Finish |

The steps are data, in `frontend/src/components/tour/steps.ts`. Nav ids come from
`tourId()` in `navigation.ts`, so a new nav item is a valid target for free.
Settings tiles are `settings-<zone>`.

### Practice uses the real log

There is no sandbox. The welcome step says so: "Anything you try here is saved
to your real log; every step shows how to undo it." Once a practice step is
done, its card turns into a confirmation ("Nice, that's logged") with a line on
how to take it back: Update day on Today, Undo in Pulse, or picking another
time zone. History and Achievements only look, and say so.

A practice step learns that something happened from the app, never from a
button on the tour card:

- **Success handlers** fire `reportPractice(signal)` (`lib/practiceBus.ts`):
  `useSaveDay` fires `day-saved`; the Pulse panel fires `pulse-applied` when a
  turn applies changes or a held card is saved; a Settings zone fires
  `settings-saved:<zone>` when Save and close succeeds, or Done is pressed with
  nothing to save (that confirms what is there).
- **The address**, for steps that are about opening a page. The step remembers
  where it started and is done on arriving somewhere new that matches.

Practice never sends or saves by itself. The Pulse step's **Open in Pulse**
opens the panel with the message typed into Pulse's own composer (the `draft`
field of `openAssistant`); nothing goes to Pulse until its Send is pressed.
When `pulse-try` is done the tour records `pulse_complete`, as before.

On a practice step the page stays usable: there is a ring around the target
instead of a dimmed click shield, and no Next until it is done. Skip step is
always there. The card sits beside the target if it fits, else docks (the top
on a phone, the bottom corner away from the target on a desktop), and never on
an element marked `data-tour-keep-clear` (Settings' footer, Pulse's composer).
While waiting, the card folds to a single line with the chevron in its header.

### Nothing is left open

`TourHost` tidies the screen before every step and when the tour ends, whichever
button got there (Next, Back, Skip step, Skip tour, Escape):

- `closeAssistant()` (`lib/assistantBus.ts`) closes the Pulse panel.
- `tidyScreen()` (`tourBus.ts`) closes the phone's More sheet and Today's badge
  celebration; anything else that floats can listen to `onTidyScreen`.
- `?zone=` is dropped from the address, which closes a Settings zone and any
  setup guide inside it. A step with a `route` goes there instead.

A step that needs something open opens it itself: `timezone` has
`route: '/settings?zone=account'`, and `pulse-try` opens Pulse on its button.
The next step's tidy closes them. As a last guard, a step's spotlight waits (up
to 1.5 seconds) while the Pulse panel or a modal dialog that does not contain
the target is still on screen, so it never lands on a covered element while
the panel slides out.

### Never a trap

- **Skip tour, Skip step and Escape work on every step.** Escape and Skip tour
  end it at once, tidy up, and record `skip`.
- **Missing elements don't block.** The sidebar is `display: none` on a phone,
  and the Pulse launcher doesn't render when Pulse has no API key. A step looks
  for its targets for 1.5 seconds and then shows a centred card. With Pulse
  off, the Pulse practice says so and only Skip step moves on.
- **A plain step holds the page still**: a transparent layer catches clicks.
  There is no focus trap and no scroll lock on any step.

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
- `frontend/tests/help-and-tour.mjs`: the whole tour at 1280 px with every
  practice step done through the app's own buttons (Save day, Pulse's Send and
  Undo, the History link, the sidebar, Save and close); at 402 px, the bottom
  bar targets, docked and folded practice cards, Done as a confirmation, and
  Skip step on a practice step. It checks that Pulse is closed and the History
  link uncovered after the Pulse step, that the More sheet and Settings zones
  are closed by the tour, that Escape takes an open Pulse panel or zone with
  it, replay from Help, search, and that the tour stays away during onboarding
  or after a skip.
