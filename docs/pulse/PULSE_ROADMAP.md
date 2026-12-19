# Pulse roadmap: memory, initiative, better answers, a real pantry

Before v2.3.0, Pulse could log a day from a sentence and every change it made
could be undone. What it could not do was *know you*: it forgot your usual
breakfast between chats, it never spoke first, it answered "am I sleeping
better?" from whatever it happened to read, and it had no idea what was in your
kitchen. This plan fixed those four things, and put speed and cost first
throughout, because a faster, cheaper Pulse gets used more and everything else
depends on that.

It was built for the app as it is: about ten people, one 1 GB Lightsail box,
SQLite, no queue. Nothing here needed a new server, a vector database or an
agent framework (see [Why not LangGraph](#why-not-langgraph)).

**Status:** workstreams E, A, B, C and D shipped in **v2.3.0**, together with
the continuous chat thread, the multi-select meal picker and plate photos that
become dishes. **F, an MCP server**, is built and described in [MCP.md](MCP.md). How the shipped parts
are built is in [README.md](README.md); how they behave is in
[ASSISTANT.md](ASSISTANT.md) and [PULSE_NOTES.md](PULSE_NOTES.md).

## At a glance

| # | Workstream | Migration | Status |
|---|---|---|---|
| E | Speed, cost and quality | `031_ai_traces.sql` | Shipped in v2.3.0 |
| A | Memory and personalisation | `032_ai_memory.sql` | Shipped in v2.3.0 |
| B | Proactive Pulse (notes and push) | `033_pulse_notes.sql` | Shipped in v2.3.0 |
| C | Better answers (insights, charts, read-back) | none needed | Shipped in v2.3.0 |
| D | Inventory, dishes, meal photos | `034_pantry.sql` | Shipped in v2.3.0 |
| - | One continuous chat thread | none | Shipped in v2.3.0 |
| - | Multi-select meal picker, no-model meal taps | none | Shipped in v2.3.0 |
| - | Plate photo to dish, with the recipe book offer | none | Shipped in v2.3.0 |
| F | MCP server for Claude and ChatGPT | `mcp-server` | **Built, not yet released** |

Each workstream was built on its own branch, merged into `pulse-next` in the
order E, A, D, C, B, and released together as v2.3.0.

### The rules every workstream followed

They still hold for anything added to Pulse.

- **New Pulse tools live in their own module** (`memory_tools.py`,
  `pantry_tools.py`, `insights.py`). They register with the `@tool` decorator
  and are imported by one line at the bottom of `assistant/tools.py`, which kept
  parallel branches from fighting over a 2,400-line file.
- **Reads are free; writes are actions.** Anything that changes a person's data
  goes through a `propose_*` tool, the action log and Undo. Background work never
  writes; it can only leave a note.
- **Code computes, the model talks.** Sums, trends, correlations and portion
  arithmetic are Python. The model chooses what to ask for and phrases the
  answer.
- **Every model call is recorded** in `ai_usage` with its feature name and
  counts against the person's budget. No call is made without a budget check.
- **Tests run against a fake client.** No test spends money.
- **Per-user isolation is tested**, not assumed: each new table has an "alice
  cannot read or change mallory's" test.
- **No secrets in chat or git.** Keys live in `.env` on the box, created by the
  owner.

## E. Speed, cost and quality (shipped)

This mattered most. A turn sent about 9k tokens of fixed prefix (the
instructions and every tool definition), every turn ran on the expensive model,
and nearly every turn spent its first round trip asking for `get_day`.

What shipped:

1. **A model router** (`assistant/router.py`). Three tiers, each set from the
   environment: *luna* for card taps, short logs, plain reads and background
   calls; *terra* for conversation, planning, corrections and anything unclear;
   *sol*, reserved and off by default. Rules decide first; a one-word luna
   verdict only when they cannot; any failure lands on terra; escalation only
   goes up.
2. **A warm, shared cache.** The instructions and tool schema are byte-identical
   across people and days; the date and memories travel in the first input
   message (`assistant/context.py`). A test asserts the prefix does not change
   between two people.
3. **Fewer round trips.** Parallel tool calls in one response, and `get_day`
   (or the check-in plan) attached up front instead of fetched.
4. **Streamed reply text**, with tool-call arguments still read only from the
   completed response. On by default (`PULSE_STREAM`).
5. **Traces** (`ai_traces`): one row per turn with the route and reason, tools
   in order, timings, tokens, cache hits, cost and outcome, plus thumbs up and
   down on replies. Admin, Pulse traces lists them.
6. **An evaluation suite** (`tests/pulse_evals/`): 48 scripted conversations
   replayed through the real loop against a fake client, asserting the tools,
   the route and the queued changes. An opt-in live mode reports real cost and
   accuracy and never runs in CI.

Offline, against the same 48 scripts, requests per turn fell from 2.56 to 2.04,
input tokens per turn from about 22,300 to 16,100, and estimated cost per turn
from $0.0069 to $0.0026, with 52% of turns on luna. The traces carry the live
numbers.

## A. Memory and personalisation (shipped)

Memory is a table, not a model feature. `ai_memories` holds one short sentence
per memory with a kind (preference, routine, fact, goal context, dislike), a
source (said, inferred, manual), a status (confirmed, suggested, dismissed),
the evidence it came from, and pin and last-used fields. Every row carries
`user_id` and every query filters by it: no shared memory, no shared embedding
space, nothing on the provider's side (`store=False` stands).

- **Told:** "remember I'm vegetarian" calls `remember`, saved at once as your
  own statement, with Undo.
- **Noticed:** when a conversation closes, one luna call suggests at most three
  memories, each quoting your words; repetition in the logs is found with SQL.
  Suggestions are never used until you keep them.
- **Edited:** What Pulse remembers (`/settings/memory`), linked from Settings:
  edit, pin, dismiss or delete any memory, or forget everything.
- **Used:** up to 25 confirmed memories, about 400 tokens, in the first input
  message of each turn, never in `instructions`. `recall` searches older ones.
- **Searching your own words:** "What did I write about stress in October?" is
  FTS5 over the journal (`journal_fts`) with `search_journal`. Embeddings
  (`sqlite-vec` and a small embedding model) remain the upgrade if keyword search
  proves too literal.

## B. Proactive Pulse (shipped)

The idea behind always-on agents such as OpenAI's dots, far smaller. Nothing
runs continuously: a once-a-minute daemon thread per worker with a lease in
SQLite, the same pattern as the Sunday reviews.

- **Event notes** are SQL rules with no model: a streak at risk, no lunch by
  3 PM, a study plan behind, a goal due this week, tasks due today.
- **Scheduled notes**: a morning brief at your chosen time and an optional
  evening wrap-up, one luna call each, with a template when the budget is spent
  or the provider fails.
- **Read-only**: a note's button only opens Pulse with a prefilled message or
  the check-in. A test runs two full days of the scheduler and checks every
  other table is unchanged.
- **Where notes appear**: an inbox at the top of the Pulse panel and a dot on
  the launcher; on the phone, opt-in Web Push from an installable app (a
  manifest and a push-only service worker). VAPID keys are generated once by
  the owner into `.env`.
- **Limits**: at most three notes a day, one per kind, none in quiet hours, and
  every kind can be switched off.

Details: [PULSE_NOTES.md](PULSE_NOTES.md).

## C. Better answers (shipped)

1. **Read-only analytics tools** in `assistant/insights.py`: `get_trend`,
   `compare_periods`, `correlate` and `get_records`, computed in SQL and Python,
   reusing the Analytics page's own queries where it defines a metric.
2. **A chart card.** Each tool returns a chart spec; the panel draws it with the
   app's `TrendChart` or `MiniBarChart`, and the model writes a sentence or two.
3. **Read-back after saving** (`assistant/readback.py`): the stored rows are
   read back after every applied action, the confirmation shows what landed, and
   a mismatch is shown in amber, never hidden.
4. **Honesty in code and prompt**: unlogged days are missing, not zero; every
   number carries its date range and count; correlations need 14 paired days
   and are never called causes.

No migration was needed.

## D. Inventory, dishes and meal photos (shipped)

The app already had library foods, custom foods, recipes stored as foods and a
label scanner. What was missing was the shape. It was all one list, nothing
said what you keep at home, and a dish looked like any other food.

- **Inventory** (`pantry_items`): every account starts with 66 common staples
  from the library, which can be hidden but not deleted, plus anything you add
  from the library, by hand or from a scanned label. Grouped by category.
- **Dishes**: built from inventory items, stored as recipes so logging stays
  uniform, served at `/api/dishes`, and logged by servings or grams.
- **Nutrition** has three areas: Today's meals, Inventory and Dishes. See
  [NUTRITION.md](../workspaces/NUTRITION.md).
- **Pulse** prefers your inventory and dishes in `search_foods`, and gained
  `get_inventory`, `propose_inventory_item` and `propose_dish`.

### Meal photos, as shipped

The plan was one vision call, items matched to your foods, and the ordinary
meal card. Real plates pushed it further:

- The model is asked for **every visible component**, dressings and garnishes
  included, with a per-100 g estimate for each, after a rice bowl came back as a
  third of its calories.
- Names are matched **in code**, after a small alias table, to your dishes, then
  your inventory, then the library. An unknown item becomes a **new food** in
  your inventory, marked as estimated, rather than being dropped.
- A composed plate can be saved as **one dish**: its own card
  (`PhotoMealCard.tsx`) offers one dish or separate items, with ingredients to
  add or remove. The dish's recipe starts archived, and Pulse then asks whether
  to keep it in your recipe book.
- It is a pending proposal held for Save, and one Undo takes back the meal, the
  recipe and the new foods.
- The vision model defaults to the chat model (`OPENAI_VISION_MODEL` overrides
  it); a photo costs under a cent. Images are processed in memory and never
  stored.

## Shipped alongside

- **One continuous thread.** The panel shows every conversation end to end, with
  date chips, dividers where a conversation ended, and a time on each message,
  loading 30 earlier messages at a time as you scroll up. The model still sees
  only the live conversation, so this costs nothing per turn.
- **A multi-select meal picker.** Tick black coffee, boiled eggs and oats, then
  "Log 3 items": one meal. A tick with nothing typed is queued by the server
  (`cards.meal_tap`) with no model call; anything typed into "Something else"
  rides along and goes to the model.
- **Plate photo to dish**, above, including a plate photo as an ordinary turn in
  the thread.

## Cost for ten people

The estimate the plan was judged against, per active person per month (10 Pulse
turns a day, 3 conversations closing a day, 2 meal photos, a daily brief):

| Item | Model | Per person / month | Ten people |
|---|---|---|---|
| Chat after the router (about half of turns on luna) | mixed | ~$1.10 | ~$11 |
| Memory extraction (90 conversations) | luna | ~$0.05 | ~$0.50 |
| Memories in context (+400 tokens, mostly cached) | - | ~$0.15 | ~$1.50 |
| Journal search (FTS5) | none | $0 | $0 |
| Daily brief and event notes | luna and SQL | ~$0.03 | ~$0.30 |
| Meal photos (60) | terra | ~$0.36 | ~$3.60 |
| **Total** | | **~$1.70** | **~$17** |

That fits inside the $3 per person monthly cap, and most people send far fewer
than ten messages a day. Admin, Pulse traces and Assistant spend replace these
estimates with measured numbers.

## F. An MCP server

The same tool registry over MCP, so Neural Log can be used from Claude or
ChatGPT. As planned, the safety layer below the tools (ownership checks, the date
lock, the action log and Undo) carried over unchanged, and the work was the
sign-in. Neither Claude nor ChatGPT accepts a pasted API key for an account like
this, so Neural Log became its own OAuth 2.1 server. An app only gets a token
after the account's owner signs in with their password and presses Allow, and
loses it on disconnect or a password change. One change from the plan: writes
over MCP apply at once rather than waiting for a Save, because the calling app
already asks before each one. How it works: [MCP.md](MCP.md).

## Why not LangGraph

Pulse's loop is about a hundred lines, and its safety layer (ownership checks,
the 7-day lock, proposals, the action log, Undo) is the valuable part.
LangGraph would give checkpointing, interrupts and multi-agent routing, which
Pulse already has in simpler forms (conversations in SQLite, cards, proposals),
at the cost of a heavy dependency on a 1 GB box and a rewrite of tested code. It
becomes worth revisiting for workflows that pause for days (a coaching plan that
adapts week by week) or for several specialised agents. Even then, the first
move would be an explicit state machine in our own code.
