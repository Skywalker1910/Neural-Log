# Pulse: how it is built

Pulse is the assistant inside Neural Log. You tell it what happened in a
sentence, a tap or a photo of your plate, and it writes the rows you would
otherwise have typed. It also answers questions from your own data, remembers
what you tell it about yourself, and leaves short notes when a word would help.

This page is the map: the parts, how one turn moves through them, and why the
seams are where they are. The behaviour of each feature, and the reasoning
behind it, is in [ASSISTANT.md](ASSISTANT.md). The notes scheduler has its own
page, [PULSE_NOTES.md](PULSE_NOTES.md). The same tools reach Claude and
ChatGPT over MCP, behind Neural Log's own sign-in: [MCP.md](MCP.md). What
shipped when is in
[PULSE_ROADMAP.md](PULSE_ROADMAP.md). For the app around Pulse, see
[ARCHITECTURE.md](../architecture/ARCHITECTURE.md).

## The shape in one paragraph

Pulse is a plain Python package (`assistant/`) behind three Flask blueprints,
talking to one SQLite database and one model provider. There is no agent
framework, queue or vector store. A turn is a generator: pick a model, attach
what the model will obviously want to read, call the provider, run the tools it
asks for, repeat until it answers. Tools that read run at once. Tools that
write only *queue* an action, and the API layer applies the queue when the turn
ends, through one function that checks everything again, records what it
touched, and reads it back. That record is what Undo replays.

Three rules shape everything below:

1. **Reads run, writes queue.** No tool writes a person's data during a turn.
2. **Code computes, the model talks.** Sums, trends, portions, plan shapes and
   matching are Python. The model chooses what to ask for and phrases the
   answer.
3. **Nothing is invisible, nothing is final.** Every change is logged with the
   rows it touched, shown where it landed, and can be undone.

## Components

```mermaid
flowchart TB
  subgraph SPA["React SPA [frontend/src]"]
    panel["Chat panel<br/>[components/assistant/AssistantPanel.tsx]"]
    thread["Thread layout<br/>[components/assistant/chatThread.ts]"]
    cardsUI["Cards: Input, Proposal, PhotoMeal, Chart<br/>[components/assistant/*.tsx]"]
    inbox["Notes inbox<br/>[components/assistant/PulseNotesInbox.tsx]"]
    memPage["Memory page<br/>[pages/PulseMemory.tsx]"]
  end

  subgraph API["Flask blueprints"]
    aapi["Chat, proposals, undo, photos<br/>[assistant_api.py]"]
    papi["Notes, preferences, push<br/>[pulse_api.py]"]
    mapi["Memories, background sweep<br/>[memory_api.py]"]
  end

  subgraph Core["Agent [assistant/]"]
    agent["Agent loop<br/>[agent.py]"]
    router["Model router<br/>[router.py]"]
    context["Context and prefetch<br/>[context.py]"]
    tools["Tool registry and appliers<br/>[tools.py]"]
    mods["Workstream tools<br/>[memory_tools.py, pantry_tools.py, insights.py]"]
    cards["Server cards, taps<br/>[cards.py, recipes.py, study.py, planning.py]"]
    store["Conversations, proposals<br/>[store.py]"]
    actions["Action log, Undo<br/>[actions.py]"]
    readback["Read-back<br/>[readback.py]"]
    photo["Plate photos<br/>[meal_photo.py]"]
    memory["Memory, journal FTS5<br/>[memory.py]"]
    meter["Budget and traces<br/>[usage.py, traces.py]"]
    proactive["Notes scheduler<br/>[proactive.py, push.py]"]
  end

  db[("SQLite<br/>[ai_* tables, pulse_notes, app data]")]
  llm(["Model provider<br/>luna / terra / sol"])

  panel --> aapi
  inbox --> papi
  memPage --> mapi
  aapi --> agent
  aapi --> cards
  aapi --> store
  aapi --> photo
  agent --> router
  agent --> context
  agent --> tools
  tools --> mods
  store --> tools
  store --> actions
  store --> readback
  context --> memory
  mapi --> memory
  agent --> meter
  router --> llm
  agent --> llm
  photo --> llm
  memory --> llm
  proactive --> llm
  Core --> db
  papi --> db
```

The thread layout, the card components and the memory and notes pages are
display. Every decision about data is made on the server.

## The endpoints

All three blueprints are registered from `app.py` with the app's
`login_required` and database helper injected, so none of them imports `app`
back. Every route reads the user id from the session and passes it down
explicitly; nothing below the blueprint reads the session.

**`assistant_api.py`**

| Route | What it does |
|---|---|
| `GET /api/assistant/state` | `configured` (is there an API key), budget, unread note count, and any pending proposal so a Save button survives a reload |
| `GET /api/assistant/conversation?kind=&date=` | the live conversation the next message continues |
| `GET /api/assistant/thread?before=&limit=` | earlier messages across every conversation, newest first, paged by message id (1-50) |
| `POST /api/assistant/conversation/reset` | New chat: closes the live conversation and schedules a memory sweep |
| `POST /api/assistant/chat` | one turn, streamed as server-sent events (below) |
| `POST /api/assistant/traces/<id>/feedback` | thumbs up or down on your own reply |
| `POST /api/assistant/proposals/<id>/apply` | apply a held proposal, optionally with your edits |
| `POST /api/assistant/proposals/<id>/discard` | throw it away |
| `GET /api/assistant/actions` | your recent applied changes |
| `POST /api/assistant/actions/<id>/undo` | take one back |
| `POST /api/assistant/label` | a nutrition label photo, returned as a food to review; writes nothing |
| `POST /api/assistant/meal-photo` | a plate photo, returned as a pending `photo_meal` proposal |
| `GET /api/admin/ai-usage`, `/ai-actions`, `/pulse-traces` | spend, undo and correction rates, per-turn traces; admin only |

**`pulse_api.py`**: `GET /api/pulse/notes`, `POST /api/pulse/notes/<id>/read`,
`/dismiss`, `/read-all`, `GET`/`PUT /api/pulse/preferences`, and
`POST /api/pulse/push/subscribe` and `/unsubscribe`. Signing out forgets the
device's subscription; deleting the account deletes notes, preferences and
devices.

**`memory_api.py`**: `GET`/`POST /api/memories`, `PUT`/`DELETE
/api/memories/<id>`, `POST /api/memories/forget-all` (needs `{"confirm":
true}`), and `schedule_sweep`, which reads finished conversations for memories
on a background thread.

### The chat stream

`POST /api/assistant/chat` takes `message`, `kind` (`general` or `today`),
`date`, `auto_apply` and, for the workout card, `structured`. It answers with
one event stream:

| Event | Meaning |
|---|---|
| `status` | a tool is running (the panel shows "checking your day") |
| `text` | a reply delta, while the model writes |
| `done` | the whole reply, queued actions, any card, charts, budget and the trace id |
| `applied` | what was written, with Undo ids, read-back summaries and warnings |
| `proposal` | a change held for a tap (deletions) |
| `input_card` | the card to show next |
| `error`, `end` | |

Before any model is called, the endpoint tries to answer without one. A tapped
card whose next step is fixed (the next recipe question, a study plan answer, a
goal form, a ticked meal) is handled by `recipes.handle`, `study.handle`,
`planning.handle` or `cards.meal_tap`, and a tag that just asks for a card is
answered by `cards.card_for_tag`. A filled-in workout card arrives as
`structured` data and is queued by calling `tools.propose_workout` directly.
Those paths cost nothing and answer at once. Everything else goes to the agent.

## One turn

```mermaid
sequenceDiagram
  autonumber
  participant P as AssistantPanel.tsx
  participant A as assistant_api.py
  participant G as agent.py run_turn
  participant R as router.py
  participant C as context.py
  participant M as Provider
  participant T as tools.py
  participant S as store.py
  participant L as actions.py / readback.py

  P->>A: POST /api/assistant/chat
  A->>S: open_conversation, history, add_message
  A->>A: tap without a model? (cards, recipes, study, planning)
  A->>G: run_turn(history, message)
  G->>G: usage.check_budget, rate limit
  G->>R: route(message)
  R-->>G: luna / terra / sol, with a reason
  G->>C: prefetch (get_day or get_checkin_plan), first_message (date, memories)
  loop until no tool calls, a card, or 8 steps
    G->>M: responses.create (fixed instructions + tool schema, store=False)
    G-->>P: text events, relayed by the endpoint as SSE
    M-->>G: completed response
    G->>T: run each tool call in order
    T-->>G: read result, or "queued, not saved yet"
    Note over G,R: luna tool error or empty reply escalates to terra
  end
  G-->>A: done (reply, queued, card, charts, trace id)
  G->>G: traces.Trace writes one ai_traces row
  alt ordinary changes (auto_apply)
    A->>S: create_applied, apply
    S->>T: apply_action (date lock, ownership, values checked again)
    S->>L: record effect, read back stored rows
    A-->>P: applied (summary, warning, Undo id)
  else deletions
    A->>S: create_proposal (merged into this conversation's card)
    A-->>P: proposal
    P->>A: POST /proposals/id/apply (edited values)
    A->>S: reconcile shape, then apply as above
  end
  P->>A: POST /actions/id/undo
  A->>L: undo: delete created rows, restore "before" rows, rescore
```

### The agent loop (`assistant/agent.py`)

`run_turn` is a generator, so the endpoint can stream and the tests can consume
it directly with a scripted fake client and no Flask. It:

1. refuses early when the person is over budget or sending too fast
   (`usage.check_budget`, `usage.rate_limited`), and when there is no key;
2. routes the turn (`router.route`);
3. builds the input: the developer message from `context.first_message`, the
   stored history (user and assistant text only, at most
   `MAX_HISTORY_MESSAGES`), the prefetched read, then the new message;
4. calls the Responses API with `parallel_tool_calls`, low reasoning effort,
   `store=False` and a constant `prompt_cache_key`;
5. runs every function call in the response, in order, turning any failure into
   a tool result the model can read rather than an exception;
6. stops when the model answers without tools, when a tool showed a card (a card
   is a question, so it ends the turn), or after `MAX_TOOL_ITERATIONS` (8).

Reply text streams; tool-call arguments are only ever read from the completed
response. Two prompts live here: `SYSTEM_PROMPT` for free chat and
`TODAY_PROMPT` for the guided check-in.

### Which model (`assistant/router.py`)

| Tier | Default model | Used for |
|---|---|---|
| luna | `OPENAI_EXTRACTION_MODEL` | card taps with exact ids, short logs, plain reads, small talk, the router's own verdict, memory extraction, the morning brief |
| terra | `OPENAI_CHAT_MODEL` | corrections, deletions, plans, advice, recipes, the guided check-in, anything unclear |
| sol | `PULSE_MODEL_SOL` | off by default; when on, only a finished study-plan or goal form |

Rules run first and are free: a `[[meal=...]]` tag is luna, a `[[plan ...
details=1]]` tag is generation, "delete" or "make that" is a correction. Only a
message no rule can place goes to luna for a one-word `simple`/`complex`
verdict, and any failure there lands on terra. Escalation only goes up: a luna
turn that hits a tool error or ends empty finishes on terra. Every decision
carries a reason (`rule:simple_log`, `classify:complex+escalated:tool_error`)
that lands in the trace.

### What the model reads first (`assistant/context.py`)

The provider caches a request's prefix for as long as it matches byte for byte.
The prefix here is the tool schema and the instructions, about 8,500 tokens,
and it is identical for every person on every day. Everything that varies goes
into the input instead:

- **The first developer message** (`context_blocks`): the date with its
  weekday, then up to 25 confirmed memories (`memory.context_message`, about
  400 tokens). A test asserts the prefix is the same for two people on two
  dates.
- **The prefetch** (`prefetch`): free chat attaches `get_day` for today and the
  check-in attaches `get_checkin_plan`, as a second developer message placed
  after the history so it does not disturb the cached part. It is skipped for
  card taps and small talk, and never runs a write.

### The tool registry (`assistant/tools.py`)

A tool is a function registered with `@tool(name, description, parameters,
writes)`. The registry is a dict, `TOOLS`, and `schema_for_provider()` turns it
into strict JSON schemas. Every handler gets a `ToolContext` carrying the
connection and the user id explicitly, so a tool can never act as whoever
happens to be signed in, and the registry is testable without a request.

There are 50 tools: 31 that read or show a card, and 19 that queue a change.
Write tools validate, describe the change, and call `_queue`, which refuses a
locked date while the model can still explain why. Each action type has an
applier in `_APPLIERS`, and `apply_action` is the single way in: it checks the
date is real and unlocked, then dispatches.

Newer tool families live in their own modules, imported by one line each at the
bottom of `tools.py`, so they register on import and parallel work never fought
over one 2,400-line file:

| Module | Registers |
|---|---|
| `memory_tools.py` | `remember`, `forget`, `recall`, `search_journal` |
| `pantry_tools.py` | `get_inventory`, `propose_inventory_item`, `propose_dish` |
| `insights.py` | `get_trend`, `compare_periods`, `correlate`, `get_records` |
| `meal_photo.py` | no tools; registers the `photo_meal` applier |

The full tool list is in [ASSISTANT.md](ASSISTANT.md#fifty-tools-not-sixty).

### Cards (`assistant/cards.py` and friends)

A card is a question answered by tapping. The model shows one with
`present_card` (choice, multi-choice or form), or with the purpose-built
`present_meal_picker`, `present_sleep_card` and `present_workout_picker`, whose
options are a query rather than a guess. `cardkit.py` defines the card and
field shapes once. A tapped card comes back as an ordinary sentence ending in a
hidden `[[...]]` tag.

The meal picker (`cards.meal_picker`) offers the person's recent and usual
combinations for one meal from the last 120 days, plus single foods when there
are few combinations. It is multi-select: the server marks it `multi: true` and
gives each option its `items`; the panel combines the ticked ones into one
`[[meal=M date=D items=ID:GRAMS,...]]` tag, summing grams when a food appears
twice. When the words before the tag say exactly what the tag does,
`cards.meal_tap` queues the meal through `tools.propose_meal` with no model
call and shows the next meal's picker. Anything typed into "Something else"
makes the words say more than the tag, so the turn goes to the model instead.

If the model answers a logging request in plain text, `cards.input_card` shows
the right card anyway, so the panel never depends on the model remembering to.

## Proposals, the action log and Undo

`ai_proposals` holds a set of queued actions. Free chat creates one that is
applied at once (`store.create_applied`), except deletions, which are held on a
pending proposal for a tap (`store.create_proposal`). A held proposal from the
same conversation is extended rather than replaced, so a check-in builds one
card; one from another conversation is superseded, so there is never more than
one live Save button.

`store.apply` is the security boundary. An edited copy from the browser must
have the same number of actions, of the same types, in the same order
(`_reconcile`); only values may differ. Each action then runs through
`tools.apply_action`, which re-checks ownership of every id and the seven-day
lock as if the model had never seen the values. Actions stop at the first
failure and keep what already applied.

For every applied action:

- **`actions.record`** writes an `ai_actions` row with the applier's *effect*,
  `{"created": {table: [ids]}, "before": {table: [rows]}}`, and links each
  touched row in `ai_action_entities`.
- **`readback.read_back`** reads those rows back, scoped to the person, and
  returns `stored_summary` and, if something differs from what was asked,
  a `warning`. It never corrects and never fails the save.
- **An offer** from the effect (today only the recipe book offer after a photo
  dish) is passed to the panel.

**Undo** (`actions.undo`) deletes what was created and restores what was
overwritten, parents before children, only in tables listed in
`UNDOABLE_TABLES`, and only for rows the person owns. It is refused on a locked
day and once the row has been edited since, because undoing would silently
discard that edit. Recipes and foods Pulse created are archived rather than
deleted, so a meal logged with them in the meantime keeps its numbers. Edits on
the workspace pages are counted as corrections against the action that wrote
the row, which is how Admin ranks where Pulse guesses wrong.

## Metering and traces

Every provider call, including the router's verdict, memory extraction, the
morning brief and photos, goes through `usage.record` into `ai_usage` with a
feature name and an estimated cost, failures included. `usage.check_budget`
enforces a daily and a monthly cap per account before any call is made.

`traces.Trace` is filled in as a turn runs and written once at the end to
`ai_traces`: route and reason, every model used, tools in order with timings,
tokens, cached tokens, cost, latency, time to first text and outcome. It holds
no content. The thumbs under each reply are stored on it, and Admin lists the
traces with medians and the model split. A trace that cannot be written is
skipped.

## Memory

`assistant/memory.py` keeps `ai_memories`: one short sentence per memory, with
a kind, a source (`said`, `inferred`, `manual`) and a status (`confirmed`,
`suggested`, `dismissed`).

- **Said** memories come from the `remember` tool and apply as an action with
  Undo.
- **Inferred** ones come from `memory.sweep`, scheduled by `memory_api` when a
  conversation ends. One luna call per finished conversation suggests at most
  three, each with a quote of the person's words that must actually appear in
  the transcript; `ai_memory_scans` makes sure a conversation is read once.
  `detect_patterns` finds repetition in the logs with SQL and no model. All of
  them wait as suggestions until kept on the memory page.
- **Journal search** is SQLite FTS5: `journal_fts` indexes
  `lifestyle_days.journal`, kept in step by triggers. Every typed word is
  quoted before it reaches `MATCH`, and every search joins back to
  `lifestyle_days` on the user id.

The memory page (`/settings/memory`, `PulseMemory.tsx`) lists memories by kind
with suggestions on top to keep or dismiss, and supports edit, pin, delete and
"Forget everything".

## Notes and push

```mermaid
flowchart TB
  subgraph Worker["Each Gunicorn worker [gunicorn.conf.py post_fork]"]
    start["proactive.start<br/>[assistant/proactive.py]"]
    loop["Once a minute: run_due"]
  end

  lease{"Holds the lease?<br/>[job_leases: pulse_notes]"}
  skip["Do nothing this minute"]
  users["For each active user:<br/>check_user with their preferences"]
  gate{"Enabled, outside quiet hours,<br/>under 3 notes today?"}
  window{"Kind inside its window,<br/>not written today, switched on?"}

  subgraph Writers["What writes a note"]
    rules["SQL rules: streak, lunch, study, goal, task<br/>[proactive.RULES]"]
    brief["Brief and wrap-up<br/>[proactive.scheduled_note]"]
    template["Template fallback<br/>[brief_template, wrapup_template]"]
  end

  luna(["luna, budget-checked<br/>[usage.py]"])
  notes[("pulse_notes<br/>UNIQUE user, kind, local date")]
  push["Web Push<br/>[assistant/push.py, pywebpush]"]
  sw["Service worker<br/>[frontend/public/sw.js]"]
  inbox["Notes inbox in the panel<br/>[PulseNotesInbox.tsx, pulse_api.py]"]

  start --> loop --> lease
  lease -- no --> skip
  lease -- yes --> users --> gate
  gate -- yes --> window
  window -- event kind --> rules
  window -- scheduled kind --> brief
  brief --> luna
  brief -- over budget or failed --> template
  rules --> notes
  brief --> notes
  template --> notes
  notes -- push enabled --> push --> sw
  notes --> inbox
```

The scheduler reads a person's data and writes exactly one kind of row, a note.
A note's button only opens Pulse with a prefilled message or the check-in, and
whatever follows is an ordinary turn with Undo. `pulse_api.py` serves the inbox
and settings, and `/api/assistant/state` carries the unread count for the dot on
the launcher. The rules, windows, limits and push details are in
[PULSE_NOTES.md](PULSE_NOTES.md).

## Plate photos

```mermaid
sequenceDiagram
  autonumber
  participant P as AssistantPanel.tsx
  participant I as lib/imageCapture.ts
  participant A as assistant_api.py
  participant Ph as meal_photo.py
  participant M as Vision model
  participant S as store.py
  participant C as PhotoMealCard.tsx
  participant N as nutrition_api.py

  P->>I: prepareImage: 1400 px, JPEG (strips EXIF)
  P->>A: POST /api/assistant/meal-photo (from_chat=1)
  A->>A: magic-byte check, 8 MB cap
  A->>Ph: read_plate
  Ph->>Ph: check_budget, rate limit
  Ph->>M: record_plate (strict schema, store=False)
  M-->>Ph: is_food, dish_name, items with grams and per-100 g estimate
  Ph->>Ph: match_item: aliases, then their dishes, inventory, library
  Ph->>Ph: unknown item becomes a new food (pantry.clean_food), else suggestions
  Ph->>Ph: _queue_proposal: pending photo_meal in ai_proposals, superseding any other
  A->>S: "Photo of my plate" and Pulse's reply into the thread
  A-->>P: proposal, items, unmatched, reply
  P->>C: one dish or separate items, edit portions, add or remove
  C->>A: POST /proposals/id/apply (edited action)
  A->>S: store.apply, then _apply_photo_meal
  S->>S: new foods and their inventory rows (pantry.py)
  S->>N: for a dish, create_recipe, then archive it
  S->>S: log the meal, record effect, read back
  A-->>P: applied, with a recipe book offer
  P->>N: RecipeBookOffer "Add to my recipe book?" POST /api/dishes/id/keep
```

`assistant/meal_photo.py` makes one vision call with a strict `record_plate`
tool and does everything else in code:

- **Matching.** A small alias table maps names the model uses to the
  catalogue's (cilantro to coriander leaves, scallion to spring onion, prawns,
  jalapeño and so on). Then the name is matched to the person's own dishes, then
  the catalogue with their inventory preferred, using the strict matcher recipe
  suggestions use (`recipes.match_food`). A matched item's nutrition always comes
  from its food row.
- **New foods.** An item that matches nothing becomes a new food from the
  model's per-100 g estimate, validated by the same rules as a food typed by
  hand. Only an item whose estimate is unusable is left for the person to pick,
  with up to four suggestions.
- **The `photo_meal` action.** One proposal holding the date, meal, `as_dish`,
  the dish name and the items. It is pending like a deletion, so nothing is
  written until Save. Its applier re-checks every food id and portion, creates
  new foods and their inventory rows, and logs either the items or one line for
  the dish.
- **The dish.** Logged as one dish, the ingredients become a recipe that starts
  archived: out of the recipe book and the food list, because one lunch is not a
  recipe. The applier's effect carries an offer, the panel asks "Add it to your
  recipe book?", and yes calls `POST /api/dishes/<id>/keep`, which unarchives
  it. One Undo takes back the meal, the recipe and the new foods together.

The same card and endpoint serve the Nutrition page's photo button
(`components/nutrition/MealPhoto.tsx`). The photo is held in memory for one
request and never stored; only the words "Photo of my plate" go into the
thread.

## The frontend

| File | Role |
|---|---|
| `AssistantLauncher.tsx` | the "Ask Pulse" button with the unread dot; renders nothing when `configured` is false; opens Pulse from a tapped push (`?pulse_note=`) |
| `AssistantPanel.tsx` | the panel: streams a turn (`api/assistant.ts` `streamChat`), shows drafts, cards and confirmations, follows a single change to its page, sends photos, resolves proposals and undoes |
| `chatThread.ts` | lays every conversation end to end: date chips, "New chat" and check-in dividers, a time on every message; pages back through `/api/assistant/thread` |
| `InputCard.tsx` | choice, multi-choice and form cards, and the multi-select meal picker that builds the combined `[[meal=...]]` tag; hands workouts to `WorkoutRowsCard.tsx` and quizzes to `QuizCard.tsx` |
| `ProposalCard.tsx` | a held change (a deletion, or any proposal saved without auto-apply), editable before Save |
| `PhotoMealCard.tsx` | a plate photo's meal: one dish or separate items, editable dish name, portions, ingredients added from `FoodPicker` or removed, "New, estimated" marks |
| `RecipeBookOffer.tsx` | the "keep this dish" question after a photo dish is saved |
| `ChartCard.tsx` | draws an insights chart spec with the app's `TrendChart` or `MiniBarChart` |
| `ReplyFeedback.tsx`, `ViaAssistant.tsx` | thumbs on a reply; the sparkle on rows Pulse wrote |
| `PulseNotesInbox.tsx` | the notes at the top of a free chat; a note's action sends its message or opens the check-in |
| `pages/PulseMemory.tsx` | What Pulse remembers, at `/settings/memory` |
| `components/settings/PulseNotesSettings.tsx` | note kinds, times, quiet hours, push on this device (the time zone is on the account) |

The panel never trusts its own memory of what happened: after an applied
change it invalidates every cached query, because a saved meal moves macros,
scores, XP and the streak.

## Data

| Table | Migration | Holds |
|---|---|---|
| `ai_conversations`, `ai_messages` | 020 | conversations by kind and date; user and assistant text |
| `ai_proposals` | 020 | queued action sets and their result |
| `ai_usage` | 020 | one row per provider call, with estimated cost |
| `ai_actions`, `ai_action_entities` | 027 | applied changes, their effects, the rows they touched |
| `ai_suggestions` | 028 | recipe suggestions a tap refers to by id |
| `ai_traces` | 031 | one row per turn, no content |
| `ai_memories`, `ai_memory_scans`, `journal_fts` | 032 | memories, which conversations were read, the journal index |
| `pulse_notes`, `pulse_preferences`, `push_subscriptions` | 033 | notes, per-person settings, devices |
| `pantry_items` | 034 | the inventory Pulse reads and adds to |

Every table is scoped by `user_id`, every query filters by it, and isolation is
tested per table rather than assumed. Deleting an account deletes all of it.

## Testing without spending anything

The tool layer is ordinary Python over the ordinary database, so the part that
decides what happens to your data is tested exhaustively for free. The agent
loop, the router, memory extraction, the brief and plate photos are tested
against scripted fake clients, and push against a fake sender. The 48 scripted
conversations in `tests/pulse_evals/` run through the real loop, router and
tools and must produce exactly the expected tools, route and queued changes.
Nothing in the suite reaches the network; only the eval suite's opt-in live
mode does, and it refuses to run in CI.

## Why not an agent framework

The loop is about a hundred lines, and the valuable part is the safety layer
around it: ownership checks, the date lock, proposals, the action log and Undo.
A framework would bring checkpointing and multi-agent routing that Pulse
already has in simpler forms (conversations in SQLite, cards, proposals), at
the cost of a heavy dependency on a 1 GB box and a rewrite of tested code. See
[PULSE_ROADMAP.md](PULSE_ROADMAP.md#why-not-langgraph).
