# Pulse, next: memory, initiative, better answers, a real pantry

Pulse can already log a day from a sentence, and every change it makes can be
undone. What it cannot do yet is *know you*: it forgets your usual breakfast
between chats, it never speaks first, it answers "am I sleeping better?" from
whatever it happens to read, and it has no idea what is in your kitchen. This
plan fixes those four things, and puts speed and cost first throughout. A
faster, cheaper Pulse gets used more, and the rest of the plan depends on that.

Built for the app as it is: about ten people, one 1 GB Lightsail box, SQLite,
no queue. Nothing here needs a new server, a vector database or an agent
framework (see "Why not LangGraph" at the end).

## Workstreams at a glance

| # | Workstream | Owner branch | Migration | Must not touch |
|---|---|---|---|---|
| E | Speed, cost and quality | `pulse-e-speed` | `031_ai_traces.sql` | food/inventory, memory, proactive code |
| A | Memory and personalisation | `pulse-a-memory` | `032_ai_memory.sql` | agent loop internals beyond one hook |
| B | Proactive Pulse | `pulse-b-proactive` | `033_pulse_notes.sql` | agent loop, food code |
| C | Better answers | `pulse-c-insights` | none planned (`035` if needed) | food code, memory |
| D | Inventory, dishes, meal photos | `pulse-d-pantry` | `034_pantry.sql` | agent loop, memory, proactive |
| F | MCP server for Claude Desktop / ChatGPT | later | - | - |

Each workstream lands on its own branch and is merged into `pulse-next`, which
is tested locally before anything goes near `main` (and `main` deploys).

### Shared rules every workstream follows

- **New Pulse tools live in their own module** (`assistant/memory_tools.py`,
  `assistant/insights.py`, ...). They register with the existing `@tool`
  decorator and are imported by one line at the bottom of `assistant/tools.py`.
  This keeps the four branches from fighting over a 2,400-line file.
- **Reads are free; writes are proposals.** Anything that changes a person's
  data goes through `propose_*`, the action log and Undo, exactly as today.
  Background work (workstream B) never writes; it can only leave a note.
- **Code computes, the model talks.** Sums, trends, correlations and portion
  arithmetic are Python. The model chooses what to ask for and phrases the
  answer.
- **Every model call is recorded** in `ai_usage` with its feature name and
  counts against the person's budget. No call is made without a budget check.
- **Tests run against a fake client.** No test spends money.
- **Per-user isolation is tested**, not assumed: each new table gets an
  "alice cannot read or change mallory's" test.
- **No new secrets in chat or git.** Keys go in `.env` on the box, created by
  the owner.

## E. Speed, cost and quality (do this first)

This matters most. Today a turn sends about 9k tokens of fixed prefix (the
instructions plus 39 tool definitions). Provider prompt caching already
discounts most of it (85% cached in the local usage log), which works out to
about $0.0026 per model call and $0.006 per turn. The goal is to keep that
discount, cut the number of calls, and use the expensive model only for
judgement.

1. **A model router.** Three tiers, all configurable through the environment:
   - *luna* (cheap): extraction, classification, memory extraction, daily
     notes, and turns that are clearly a single simple log ("2 eggs for
     breakfast") or a read ("what did I eat today?");
   - *terra* (default): conversation, planning, corrections, anything
     ambiguous;
   - *sol* (rare): reserved, off by default.

   The router is a small function: deterministic rules first (card taps never
   reach a model, which is already true), then a luna classification only when
   the rules cannot tell. It escalates to terra on a tool error or a failed
   validation, never the other way round.
2. **Keep the cache warm.** The prefix should be byte-identical across calls
   and across users: instructions and tool schema first, with anything per-user
   or per-day (today's date, memories) moved into the first input message
   rather than `instructions`. A test asserts that the prefix does not change
   between two users.
3. **Fewer round trips.** Parallel tool calls in one response, plus cheap
   "obvious next read" prefetches: `get_day` for the subject date is attached
   up front instead of being the first round trip of nearly every turn.
4. **Stream the reply text.** Status events already stream. Stream text
   deltas too, but keep tool-call arguments buffered until complete (a
   half-parsed call is how a wrong row gets written). Behind a flag until
   proven.
5. **Traces.** `031_ai_traces.sql`: one row per turn (user, feature, model,
   route reason, tool calls in order, per-call latency, tokens, cache hits,
   cost, outcome). An Admin "Pulse traces" view, plus thumbs up/down on
   replies stored against the trace.
6. **An evaluation suite.** `tests/pulse_evals/`: about 40 scripted
   conversations ("bowl of oats and a banana", "make that 60 g", "delete
   yesterday's run", "plan two weeks of Spanish") replayed against a
   scripted fake client. They assert the tool sequence, the router's choice
   and that nothing is written without a proposal. A second, opt-in mode
   (`PULSE_EVAL_LIVE=1`) runs the same scenarios against the real API and
   reports cost and accuracy. It is never run in CI.

**Done when:** median turn cost and latency are measured before and after
(using the eval suite, live mode, run by the owner), simple logs run on luna,
the cache-prefix test passes, and traces show on Admin.

## A. Memory and personalisation

### What Pulse remembers, and where

Memory is a table, not a model feature. `032_ai_memory.sql`:

```
ai_memories(id, user_id NOT NULL, kind, text, source, evidence,
            confidence, pinned, archived, created_at, updated_at, last_used_at)
-- kind: preference | routine | fact | goal_context | dislike
-- source: 'said' (you told it) | 'inferred' (it noticed) | 'manual' (you typed it)
```

Every row carries `user_id`, and every query is scoped by it, the same as
every other table in the app. That is what "separate memory for every user"
means here: there is no shared memory, no shared embedding space and no
provider-side memory (`store=False` stays). Deleting your account deletes
your memories, and a test covers that.

### How memories are made

- **Told:** "remember I'm vegetarian" calls `remember(text, kind)`, which
  saves immediately (it is your own statement) and can be undone.
- **Noticed:** when a conversation closes, one luna call reads it and proposes
  at most three new memories, each with the evidence it came from. Inferred
  memories start unconfirmed and show on the memory page for you to keep or
  dismiss. Repetition in the logs (the same breakfast five weekdays running)
  is found by SQL, not by the model.
- **Edited:** a "What Pulse remembers" page, linked from Settings, lists
  memories by kind. You can edit, pin, dismiss or delete any of them, and
  "Forget everything" clears the lot.

### How memories are used

Up to about 25 confirmed memories (pinned first, then most recently used),
roughly 400 tokens, go into the first input message of each turn, never into
`instructions`, so the shared cached prefix stays shared. `recall(query)`
searches older memories when needed.

### Searching your own history

"When did I last sleep eight hours?" is SQL; workstream C's tools answer it.
"What did I write about stress in October?" is text search, and SQLite's
built-in **FTS5** handles it for free with no embeddings: an index over
journal entries and notes with a `search_journal(query, from, to)` tool. At
ten people's worth of text, FTS5 is faster and cheaper than vectors. Embeddings
(`sqlite-vec` plus a small embedding model at about $0.02 per million tokens)
stay as an upgrade if keyword search proves too literal.

## B. Proactive Pulse

### Is this OpenAI's "dots"?

The same idea, far smaller. dots are always-on agents with their own cloud
computer and browser, running "proactive research" over your connected apps
with read-only tools, plus scheduled checks, and leaving consequential actions
to you. Pulse borrows the safety shape and leaves out the infrastructure:

- **Nothing runs continuously.** The weekly letter's pattern is reused: a
  once-a-minute daemon thread per worker, a lease in SQLite, catch-up after
  downtime.
- **Two kinds of trigger.** *Scheduled*: a morning brief and an evening
  wrap-up at the times you choose. *Event*: a streak at risk at 8 PM, no
  lunch logged by 3 PM, a study plan session due today, a goal deadline
  this week.
- **Most of it costs nothing.** Event checks are SQL rules. Only the morning
  brief (and, optionally, the evening wrap-up) calls a model, luna, about
  $0.001 a day per person.
- **Background Pulse is read-only.** It leaves a *note*. It never logs
  anything. A note can carry a suggested action ("Log your usual
  breakfast?"); tapping it opens Pulse with the proposal, and Undo applies as
  always.

### Where notes appear

- **In the app:** `033_pulse_notes.sql` (`pulse_notes`, plus per-user
  `pulse_preferences`: on/off per kind, brief time, quiet hours, time zone).
  The notes show as a quiet inbox in the Pulse panel and a dot on the
  launcher.
- **On the phone (opt-in):** Web Push. The app becomes installable (a
  manifest and a service worker). This needs VAPID keys, generated once by the
  owner into `.env` with a script, plus the `pywebpush` dependency. On iPhone,
  web push only works once the app is added to the Home Screen, and the
  settings say so.
- **Limits:** at most three notes a day, none in quiet hours, one per kind
  per day, and every kind can be switched off.

## C. Better answers

1. **Read-only analytics tools** (`assistant/insights.py`), all computed in
   SQL/Python:
   - `get_trend(metric, from, to, bucket)`: sleep hours, kcal, protein,
     training volume, study minutes, steps, mood, weight, XP;
   - `compare_periods(metric, a, b)`: this week vs last, this month vs last;
   - `correlate(metric_a, metric_b, lag_days)`: with an honest effect-size
     label and a minimum-days rule ("not enough data" is an answer);
   - `get_records(kind)`: personal bests, longest streaks.
2. **A chart card.** The tool returns data plus a chart spec; the panel draws
   a small line or bar chart with the app's existing chart components and the
   design system's colours. The model writes one or two sentences around it.
3. **Read-back after saving.** After a proposal is applied, the server reads
   the rows back and the reply confirms the stored values, not the intended
   ones. A mismatch is surfaced, never hidden.
4. **Honesty rules in the prompt and in code:** no causal claims from
   correlations, unlogged days are not zeros, and the data range is stated
   with every number.

## D. Inventory, dishes and meal photos

### What exists today

The app already has the pieces: 248 shipped library foods (`foods.user_id IS
NULL`), custom foods per user, recipes stored as foods (`source = 'recipe'`)
with ingredient rows, and a label scanner. What is missing is the *shape*. It
is all one list, nothing says what you keep at home, and a dish looks like any
other food.

### The new shape

- **Inventory**: the foods you have or keep around, both things you eat as
  they are (an apple, a pack of noodles) and things you cook with (onions,
  toor dal, miso).
  - `034_pantry.sql`: `pantry_items(user_id, food_id, added_at, hidden,
    note)`.
  - **Defaults:** every account starts with about 60 common staples drawn
    from the library, across vegetables (onion, tomato, cabbage, lettuce, bell
    pepper, ...), fruit (apple, orange, banana, ...), dairy (whole, low-fat
    and skimmed milk, cheese, yogurt, ...), grains, legumes, proteins, oils
    and spices. They are seeded for existing accounts by the migration and for
    new accounts at registration. A default can be hidden but not deleted, so
    it can come back.
  - **Your own items:** scan a label, type it in, or add from the library.
    They are grouped by category, with a cuisine tag (Indian, Japanese,
    Italian, ...) for cooking items.
  - **Logging:** any inventory item can be logged directly with a portion
    ("1 apple", "1 pack of noodles", from the item's serving size).
- **Dishes**: something you made from inventory items. Storage stays as it is
  (a dish is a food with ingredients, so logging stays uniform), but the API
  and UI treat dishes separately: `/api/inventory` and `/api/dishes`, a Dishes
  section with its own builder that picks ingredients from your inventory
  (and the defaults), servings, and a per-serving nutrition panel. A dish is
  logged by servings or grams to breakfast, lunch, dinner or a snack.
- **Nutrition page:** three clear areas: *Today's meals*, *Inventory*
  (searchable, by category, add/scan) and *Dishes*. The food picker labels
  results as Inventory, Dish or Library.
- **Pulse:** `search_foods` prefers your inventory and dishes, then the
  library. New tools are `propose_inventory_item` and `propose_dish`.

### Meal photos

"Photo of my plate" → one vision call → a list of recognised items matched to
inventory, dishes or library foods, each with an estimated grams and a
confidence → the existing meal proposal card with every portion editable →
Save, with Undo.

- The model only names items and estimates portions; nutrition comes from the
  matched food rows.
- The model is configurable (`OPENAI_VISION_MODEL`, default terra), since
  portion-judging is judgement rather than transcription.
- Images are processed in memory and never stored, like labels.
- About $0.006 a photo on terra.

## Cost for ten people

Per person per month, assuming an active user: 10 Pulse turns a day, 3
conversations closing, 2 meal photos, a daily brief.

| Item | Model | Per person / month | Ten people |
|---|---|---|---|
| Chat today (as measured) | terra | ~$1.90 | ~$19 |
| Chat after the router (about half of turns on luna) | mixed | ~$1.10 | ~$11 |
| Memory extraction (90 conversations) | luna | ~$0.05 | ~$0.50 |
| Memories in context (+400 tokens, mostly cached) | - | ~$0.15 | ~$1.50 |
| Journal search (FTS5) | none | $0 | $0 |
| Daily brief + event notes | luna + SQL | ~$0.03 | ~$0.30 |
| Meal photos (60) | terra | ~$0.36 | ~$3.60 |
| Analytics answers | normal turns | included above | - |
| **Total** | | **~$1.70** | **~$17** |

That fits inside the current $3 per person monthly cap. Real usage will be
lower: most people do not send ten messages a day. The traces from workstream
E replace these estimates with measured numbers within a week of launch.

## Order of work

1. **E, A, B, C and D are built in parallel**, each on its own branch.
2. **Merge into `pulse-next` in this order:** E first (the router and traces
   everything else reports through), then D, A, C, B. Conflicts are expected
   only in the import lines at the bottom of `tools.py`, the system prompt,
   Settings, and the Pulse panel's card switch.
3. **Integration pass:**
   - full pytest, the eval suite and the eight browser suites;
   - a live eval run by the owner (costs cents);
   - local testing on a phone.
4. **Release** as v2.3.0 after the owner's go-ahead.

## F. Later: an MCP server

Once the above has shipped: expose the same tool registry over MCP, behind a
per-user token, so Neural Log can be used from Claude Desktop or ChatGPT. The
proposal-and-Undo rule carries over unchanged. Planned separately.

## Why not LangGraph

Pulse's loop is about 100 lines, and its safety layer (ownership checks, the
7-day lock, proposals, the action log, Undo) is the valuable part. LangGraph
would give checkpointing, interrupts and multi-agent routing, which Pulse
already has in simpler forms (conversations in SQLite, cards, proposals), at
the cost of a heavy dependency on a 1 GB box and a rewrite of tested code. It
becomes worth revisiting for workflows that pause for days (a coaching plan
that adapts week by week) or for several specialised agents. Even then, the
first move would be an explicit state machine in our own code.
