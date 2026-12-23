# Pulse, the assistant

Pulse is the assistant inside Neural Log. It logs what you tell it, asks with
cards instead of questions, suggests recipes, and gives feedback from your own
data. The rest of this document calls it "the assistant" where the code does.

Logging a day by typing is fast if you already know where everything lives. It
is slow if you have to remember that sleep is under Lifestyle, open the right
date, find "oats" in a catalogue of 248 foods and convert a bowl into grams.

The assistant is for the second case: say what happened, once, in a sentence.

It is also the first thing in this app that costs money per use and the first
thing that can write to your data without you typing the numbers. Both of those
shaped it more than the conversation did.

This page is about behaviour: what Pulse does and why. How the parts fit
together (the endpoints, the agent loop, the tool registry, the action log, the
notes scheduler and the frontend), with diagrams, is in
[README.md](README.md).

## The one rule

**Nothing the assistant does is invisible, and nothing it does is final.**

It started out unable to write at all: every change waited on a card for you to
press Save. That was the right first version and the wrong long-term one. A
check-in became a stack of confirmations, and the Save button trained people to
tap without reading, which is the opposite of what it was for.

So it now applies what it hears, and the safety moved from *before* the change
to *around* it:

- **You are shown where it landed.** One change in free chat takes the page
  behind the panel there, with the new rows flashing once. Several at once, or
  anything during a check-in, get an **Open** link instead, so the page does not
  jump on every answer.
- **Every change has Undo.** Created rows are deleted, overwritten ones are put
  back exactly as they were. Undo is refused once you have edited the row since,
  because it would silently throw your edit away, and on a day that has locked.
- **Logs land on your own today, never tomorrow.** "Today" is the date in your
  account's time zone, not the server's (UTC is already tomorrow in the
  Americas every evening). Meals, workouts, sleep, lifestyle, study sessions
  and check-ins are records of what happened, so a future date is refused
  when proposed and again when applied; plans, tasks and goals may be dated
  ahead. A past day is used only when you name it.
- **Corrections are a sentence.** "Make the oats 60 g", "that was lunch",
  "remove the eggs" go through edit and delete tools on the same rows.
- **Deleting still waits for a tap.** A wrong edit is visible on the page you
  are taken to. A wrong delete leaves nothing there to see, so `propose_delete`
  is the one change held on a card with a **Delete** button.

Applying is not taken lightly: `recompute_after_change` runs, attribute scores
move, XP is awarded, a streak extends. That is exactly why every change is
logged with the rows it touched, below, and why the model is still told in as
many words not to claim something is saved before its turn ends: the turn can
still fail, and "logged it" followed by an error is worse than either.

## What it changed: the action log

`ai_actions` (migration 027) has one row per applied change, and
`ai_action_entities` links it to every row it created or overwrote. The applier
describes what it did as an *effect*, `{"created": {table: [ids]}, "before":
{table: [rows]}}`, and that one shape is enough for all three uses
(`assistant/actions.py`):

- **Undo** deletes what was created and restores what was overwritten, in
  parent-before-child order so a deleted workout comes back with its sets.
  `POST /api/assistant/actions/<id>/undo`.
- **Corrections.** An edit or delete of a linked row counts against the action
  that wrote it: from the Nutrition, Lifestyle, Learning, Training and Goals
  endpoints as `manual`, and from the assistant's own edit and delete tools as
  `assistant`. Lifestyle only counts a change to water, steps or mood, the
  fields the assistant writes.
- **The measure.** Admin shows, per action type, how many were applied, undone
  and corrected (`GET /api/admin/ai-actions`). A type that is revised often is
  where the assistant guesses wrong, and is the list to improve from. Not every
  revision is a mistake, so it is a ranking, not an error rate.

Rows written through the assistant carry `via_assistant` in the Nutrition,
Learning and Training lists, and show a small sparkle. Pages mark rows with
`data-entity="table:id"`, which is how the `?highlight=` link finds them.

A check-in has no effect recorded and cannot be undone from the chat: it goes
through `record_checklist_day`, which awards XP and writes the audit trail, and
unwinding that by hand is a worse bug than asking you to change it on Today.

## Cards the model chooses

Some questions are better answered by tapping. "What was breakfast?" has four
likely answers, all in your history; "how many hours a week?" is a slider.
`present_card` lets the model show one instead of typing the question, and the
turn ends there, the same as a typed question would. The answer comes back as
an ordinary message, so a card is a faster way to say something and never a
second way to save.

The model supplies only content. The kinds are a closed list the panel draws:

| Kind | Draws | Sends |
|---|---|---|
| `choice` | Option tiles, with an optional detail line | The tapped option, at once |
| `multi_choice` | Toggle tiles and a Send button | The picks, comma-separated |
| `form` | Fields: text, number, time, date, 1-5 rating, slider | `Label: value; Label: value` |

Any choice card can add a "Something else" box (`allow_other`). The older
check-in cards, picked by keyword in `assistant/cards.py`, still appear when the
model does not choose one.

## Cards built from your history

Two cards are not left to the model to compose, because the right options are a
query, not a guess.

- **The meal picker** (`present_meal_picker`). Breakfast, then lunch, dinner and
  snacks, starting at the first with nothing logged. It offers the last few
  combinations you had for that meal ("Recent") and the ones you repeat most
  ("Your usual"), each with its calories, plus "Skip for now" and a box for
  something else. People eat several things at a meal - black coffee, boiled
  eggs and oats - so its options are ticks, not one-tap answers: tick what you
  had and "Log 3 items" sends them as one meal. The server marks the card
  `multi: true` and gives each option its `items`; no other card is
  multi-select this way. "Skip for now" (`single: true`) still sends on one tap.
- **The sleep form** (`present_sleep_card`). Bedtime and wake time prefilled
  with your usual times, and a 1-5 quality rating.

A card answer is a sentence with a `[[...]]` tag on the end, such as
`Breakfast: Oats 60 g, Banana 120 g [[meal=breakfast date=2026-12-16 items=12:60,9:120]]`.
For the meal picker the client builds it from every ticked option, adding the
grams when the same food is in two of them. The panel never shows the tag.

When the words say exactly what the tag does, the server queues the meal itself
(`cards.meal_tap`), with no model turn: there is nothing to decide, so it costs
nothing and answers at once. Anything typed in "Something else" rides along in
the same message ("... Banana 120 g and also a black coffee [[meal=...]]"); the
words then say more than the tag, so the turn goes to the model, which searches
only the typed foods and adds them to the same meal. Either way the next meal's
picker follows in the same turn, and because the flow is still going, the change
gets an Open link instead of pulling the page away.

The panel never depends on the model remembering to show a card. If someone
asks to log meals or sleep and the model answers in plain text,
`cards.input_card` shows the picker or the form anyway. The same goes for the
next meal after a tap.

## Recipes, from idea to recipe book

"Suggest a protein-rich meal" starts a flow that never logs anything, because
someone choosing a recipe is about to cook, not reporting what they ate.

1. `start_recipe` takes what the request already said. Anything missing (which
   meal, the diet, the cuisine) is asked with a card, one at a time.
2. Those taps are answered by the server without a model turn
   (`assistant/recipes.py`), since the next question is fixed.
3. With everything chosen, the model writes two or three recipes with
   `present_recipe_options`. Ingredients are matched to the food catalogue
   strictly: the main noun must agree, so "rice" never becomes "Rice Cakes".
   An ingredient that matches nothing is marked "not counted" rather than
   swapped for something close. Each recipe is kept in `ai_suggestions`
   (migration 028) and the tap carries only its id.
4. Picking one shows its ingredients and method. "Add to my recipe book"
   writes the same recipe and food rows as the recipe page
   (`nutrition_api.create_recipe`), as an applied action with Undo, which
   archives it. The page does not move: they are cooking from the card.

Workout taps work the same way: a picked routine, a session to repeat or a
body area comes straight back as the exercise-rows card, without the model.

## Study plans, study logging and quizzes

**A plan** starts with "make me a study plan". `start_study_plan` asks for
anything missing with cards, all answered by the server
(`assistant/study.py`): the subject (offering ones they already study), their
level, and whether it is to learn the subject or prepare for an exam. A form
then takes the goal, hours a week, start date and end or exam date.

The model never chooses the shape of the plan. `get_plan_frame` works it out
from the numbers: the weeks, the minutes in each (a short last week gets
fewer), and the pace.

- **Thorough** when the hours are enough for the level. New material in order,
  every topic followed by practice, a review week every fourth week and a
  consolidation week at the end.
- **Crash course** when they are not (under 40 hours for a beginner, 15 for
  advanced, or two weeks or less). Only the highest-yield topics.
- **Exam revision** for an exam. About the first half learns, then revision
  rounds get harder, and the last week is mock tests.

The model fills in the topics with `present_study_plan`, which refuses a plan
with the wrong number of weeks or a week more than 30% off its minutes.
Saving it (migration 029) creates the subject as a learning area, each topic
as a learning topic, and the plan with its items, as one applied action. Undo
removes them, except a topic that has had study logged against it. Plans
live on Learning's own Study plans page (`/learning/plans`), with tabs for
plans on the go, finished and archived. Each shows the current week with
checkboxes, and its "This week" is the time actually logged on the plan's
topics, however it was logged. The Learning dashboard shows one line per
active plan, which opens it there.

**Logging study** offers this week's unfinished plan items and recent topics.
A tap asks only for the minutes and focus, then logs the session under its
topic and ticks the plan item off, without a model turn. A typed topic that
names one they already study is filed under it too.

**A quiz** ("quiz me on graphs", or the offer after logging a session) is 3 to
5 questions from `present_quiz`, answered on the card one at a time. Each
answer is marked at once with its explanation. The score goes back as a
message and is recorded without a model turn.

## Goals, tasks, habits, routines and targets

All five live in `assistant/planning.py`, built the same way as the rest: the
server answers whatever has a fixed next step, and the model is asked only for
what needs judgement.

- **Goals.** "Set a goal" asks the category with a card, then a form for the
  goal, its unit and target, where they are now, and the date. The model turns
  that into 2-8 milestones and up to 6 first steps with `present_goal`, which
  refuses a goal dated in the past or a measured goal with no target. Saving
  creates the goal, its milestones, and the first steps as tasks linked to
  it, as one action. Undo removes all three.
- **Tasks.** "Remind me to call the dentist Friday" is `propose_tasks`.
  "What's on my list" shows the open tasks as one card where several can be
  ticked at once; the tick is answered without a model turn.
- **Habits.** A habit is a personal question in the evening check-in. A
  named one is `propose_habit`; otherwise a small form asks the question and
  how it is answered (yes or no, a rating, a note) and the server adds it. A
  rating carries no weight, as on the survey page. Undo deletes it, or
  archives it if it has been answered since.
- **Routines.** Without a split, a card asks push, pull, legs, upper, lower or
  full body. `propose_routine` takes catalogue exercise names (exact, then
  the shortest name containing it) with sets and reps, and refuses names not
  in the catalogue. Undo deletes it, or archives it if they have trained from
  it.
- **Targets.** "Show my targets" is a form prefilled with the targets in force
  today (calories, protein, water, steps, sleep, weekly study), from the same
  resolver Nutrition uses. Only the numbers that changed are saved, each
  checked against a plausible range. "Set my protein to 150 g" is
  `propose_targets`. Saving or undoing rescores history, as the profile page
  does, because targets judge every day. `user_profile` is keyed by
  `user_id`, so undo restores it by that key (`_KEYS` in actions.py).

## What Pulse remembers

Pulse used to start every conversation from nothing. Tell it on Monday that you
are vegetarian and on Tuesday it suggests a chicken stir-fry; log oats every
weekday for a month and it still asks what breakfast was. Being asked to repeat
yourself is the fastest way to make an assistant not worth opening, so Pulse
now keeps a short list of things about you, and you can see and edit every one
of them.

Memory is a table, not a model feature (`migrations/032_ai_memory.sql`,
`assistant/memory.py`). Each memory is one short sentence with a kind
(preference, routine, fact, goal context, dislike), where it came from, and a
status.

### Separate for every person

Every row carries `user_id`, and every function in `assistant/memory.py` takes
one and filters by it, the same as every other table in the app. There is no
shared memory, no shared embedding space and nothing on the provider's side:
requests still go out with `store=False`. The tests in
`tests/test_assistant_memory.py` check that one account can never read, recall,
search, edit, pin, dismiss or forget another's memories or journal, through any
tool, endpoint or edited card.

### How a memory is made

- **You say it.** "Remember I'm vegetarian" calls `remember`. It is your own
  statement, so it is saved as confirmed when the turn ends, with an Undo chip
  like every other change Pulse makes (action type `remember`, table
  `ai_memories` in the action log).
- **Pulse notices it.** When a conversation ends (you tap New chat, or it goes
  idle for six hours and your next message starts a new one), a background
  sweep reads it with one extraction-model call and suggests at most three
  memories. Each suggestion quotes your own words as evidence, and one whose
  quote you never said is dropped. Repetition in your logs, such as the same food
  at breakfast on four of the last seven weekdays or the weekdays you train,
  is found with plain SQL and no model call.
- **You type it** on the memory page.

Suggestions are never used until you keep them. A dismissed suggestion is
remembered as dismissed, so the same one is not offered again.

### How a memory is used

Up to 25 confirmed memories, pinned first and then the most recently used,
capped at about 400 tokens, go into the first input message of every turn as a
developer message. They never go into `instructions`. The instructions and the
tool list are identical for everyone, which is what lets the provider cache
that 9k-token prefix, and one person's memories in there would make every turn
a cache miss. A test asserts the instructions are byte-identical for two people.

The prompt tells Pulse to use memories quietly rather than recite them: to
reach for your usual foods, and to skip a question a memory already answers. `recall` searches older memories when the block does not
hold what is needed, and marks what it finds as used, which keeps relevant
memories in the block.

### Searching your own journal

"What did I write about stress in October?" is text search, not SQL arithmetic.
SQLite's built-in FTS5 handles it with no embeddings and no extra service:
`journal_fts` indexes `lifestyle_days.journal`, kept in step by triggers on
insert, update and delete, and `search_journal(query, from, to)` returns dates
and short excerpts. Words match by stem and prefix, so "stress" finds
"stressful". Every word in a query is quoted before it reaches `MATCH`, so FTS
syntax typed into a question is searched for as text. Every search joins back
to `lifestyle_days` on id and user, so the index is never the scope.

If keyword search turns out to be too literal, embeddings (`sqlite-vec` and a
small embedding model) are the upgrade. At ten people's worth of text, FTS5 is
faster and costs nothing.

### The page

Settings links to **What Pulse remembers** (`/settings/memory`). It lists
memories by kind, with suggestions at the top to keep or dismiss, each
showing its evidence. Every memory can be edited, pinned or deleted, and
**Forget everything** clears the lot after a confirmation. The endpoints are
`GET/POST /api/memories`, `PUT/DELETE /api/memories/<id>` and
`POST /api/memories/forget-all` (which needs `{"confirm": true}`). Another
person's id answers 404.

### What it costs

Reading memories costs nothing beyond the roughly 400 tokens they add to a
turn, most of them cached after the first request. Patterns and journal search
are SQL. Only extraction calls a model: the extraction model (luna), about
1,300 input and 150 output tokens for a typical conversation, around $0.0004
each. It is recorded in `ai_usage` as feature `memory` and refused when the
person is over budget. Conversations with fewer than two messages from you, or
under 40 characters, are skipped without a call, and each conversation is read
once (`ai_memory_scans`), however many workers pass over it.

## How a turn works

```
you                 "bowl of oats and a banana, slept 11:30 to 6:45"
  .. route           luna: a plain log, by rule
  .. get_day         attached to the request up front, no round trip
  -> search_foods    oats and banana, both in one response
  -> propose_meal    prepared
  -> propose_sleep   prepared
  <- "Adding 80 g of oats and a banana... I took a bowl as 80 g."
  -> applied         both written, Nutrition opens with the rows flashing
```

Three requests to the provider, no taps, and Undo beside each change. The
reply streams into the panel as it is written. See
[Speed, cost and quality](#speed-cost-and-quality) for the route and the
attached read.

### The panel, and what it remembers

Pulse opens from the **Ask Pulse** button, bottom right: just the sparkle on phones, the sparkle and its label on wide screens, with a dot when Pulse has left a note. It slides in over whatever page you were on.

The server keeps a free chat going for six hours (`CHAT_RESUME_HOURS`), and a check-in for its date. So the panel loads that history from `GET /api/assistant/conversation?kind=&date=` and shows it, rather than an empty screen the model would still answer with context from. A check-in that is already under way picks up where it was, instead of starting over with "Let's run through today."

- **New chat** (the pencil-on-square in the header) calls `POST /api/assistant/conversation/reset`. That closes the open conversation without deleting it, so the next message starts with no history.
- **An empty chat offers starters.** Log today's meals, last night's sleep, a workout or a study session, suggest a recipe, set a goal, or "What have I logged today?". Each one sends at once, and each is a request rather than a sample answer ("Help me log today's meals."), so what comes back is the card that collects the details: the meal picker, the sleep form, the workout picker. Nothing is logged from the tap itself.
- **The composer** grows to a few lines. Enter sends and Shift+Enter adds a line. Escape closes the panel. The camera button beside it sends a photo of your plate (see [Photos of a plate](#photos-of-a-plate)).
- **A Save button survives a reload.** `/api/assistant/state` returns any pending proposal, so closing the tab mid-way does not lose it.

### One continuous thread

Pulse reads like a messaging app: every conversation you have had with it, end
to end, newest at the bottom. A date chip marks each new day, a thin line marks
where one conversation gave way to the next ("New chat", or "Check-in for Mon,
Dec 14" for a guided check-in, which can be about a different day from the one
it happened on), and every message carries its time.

- **Opening the panel** shows the live conversation and reads one page of
  earlier messages above it, staying at the bottom.
- **Scrolling up** reads 30 more at a time from
  `GET /api/assistant/thread?before=<message id>&limit=30` until "The start of
  your chats with Pulse". Paging is by message id, so new messages arriving
  never shift a page, and nothing is read until you scroll to it.
- **New chat** draws a line rather than clearing the screen. It still closes
  the conversation, so the next message starts without the old turns.

**It costs nothing per turn.** The thread is display only. The model still
receives the live conversation (at most `MAX_HISTORY_MESSAGES`) and your
confirmed memories, never the scrolled-back history. On the server a page is
one indexed query of about 30 short rows; at about 60 characters a message,
a year of heavy use by ten people is tens of megabytes on disk. Charts and
cards are not stored with messages, so older replies show their text.

### Why it asks about the right things

The first thing the model reads is always `get_day`, and it returns
`still_missing`. In free chat the server attaches it to the request, so the
model does not spend a round trip asking for it. Anything
already logged is not asked about. If you recorded your training this morning,
the assistant asks about food and sleep instead — because being asked to repeat
yourself is the fastest way to make a tool like this not worth opening.

### Fifty tools, not sixty

The app has sixty-odd endpoints. The assistant has fifty tools. A model given
sixty chooses worse than one given a short list of jobs, and most of those
endpoints are read paths that collapse into a single "what happened on this
day" call.

| Tool | Reads or proposes |
|---|---|
| `get_day` | everything recorded on a date, and what is missing |
| `get_checkin_plan` | what is worth asking about, in order, with reasons |
| `search_foods` | the catalogue, with serving and cup weights |
| `search_exercises` | the movement library |
| `get_survey_questions` | the check-in questions this account is asked |
| `propose_meal` | queues a meal |
| `propose_sleep` | queues a night |
| `propose_workout` | queues a training session |
| `propose_lifestyle` | queues water, steps, mood |
| `propose_study` | queues a study session |
| `propose_checkin` | queues answers to the daily check-in |
| `get_open_work` | active goals and outstanding tasks |
| `propose_tasks_done` | queues tasks as finished |
| `propose_goal_progress` | queues a new total on a measured goal |
| `get_recent_actions` | what the assistant itself changed lately, with row ids |
| `propose_edit_food_entry` | corrects one logged food's amount, meal or food |
| `propose_edit_study_session` | corrects one session's length or topic |
| `propose_delete` | removes a food, workout, study session or night; waits for a tap |
| `present_card` | shows a card to tap instead of a typed question |
| `present_meal_picker` | shows a meal's recent and usual choices from their history |
| `present_sleep_card` | shows the sleep form, prefilled with their usual times |
| `present_workout_picker` | shows their routines, recent sessions and body areas to log a workout from |
| `start_recipe` | starts recipe suggestions, asking for meal, diet and cuisine with cards |
| `present_recipe_options` | shows two or three recipes, matched to the catalogue, to choose from |
| `start_study_plan` | starts a study plan, asking subject, level and purpose with cards |
| `get_plan_frame` | the plan's fixed shape: weeks, minutes, pace and each week's purpose |
| `present_study_plan` | shows a week-by-week plan to save, checked against the frame |
| `get_study_plan` | their active plans, this week's items and progress |
| `present_quiz` | shows a 3-5 question quiz answered on the card |
| `start_goal` | starts a goal, asking the category and details with cards |
| `present_goal` | shows a goal with milestones and first steps to save |
| `propose_tasks` | adds tasks, with due dates and an optional goal |
| `present_tasks` | shows open tasks to tick off several at once |
| `propose_habit` | adds a habit question to the evening check-in |
| `present_habit_form` | shows a form for a new habit |
| `start_routine` | asks which split a new routine is for |
| `propose_routine` | saves a workout routine from catalogue exercises |
| `present_targets` | shows the daily targets as a prefilled form |
| `propose_targets` | changes the targets they named |
| `remember` | saves something lasting they said about themselves, with Undo |
| `forget` | removes a memory by id or words, with Undo |
| `recall` | searches their confirmed memories |
| `search_journal` | full-text search over their journal entries, optionally by date |
| `get_inventory` | what they keep at home, by category, with their saved dishes |
| `propose_inventory_item` | adds a library food, or a food of their own with the numbers they gave, to the inventory |
| `propose_dish` | saves a dish built from inventory ingredients, without logging it as eaten |
| `get_trend` | one metric over a range, by day, week or month, with a chart |
| `compare_periods` | one metric across two ranges, with a chart |
| `correlate` | whether two metrics moved together, same day or up to 3 days later |
| `get_records` | personal bests: heaviest sets, longest streaks, best sleep, study and training weeks |

The last eleven come from their own modules (`memory_tools.py`,
`pantry_tools.py`, `insights.py`), imported at the bottom of `tools.py`; see
[README.md](README.md#the-tool-registry-assistanttoolspy).

They talk to the database directly rather than to the app's own HTTP endpoints.
Self-calling would mean carrying a session cookie and working around the CSRF
guard, and a codebase should not learn how to do that.

The check-in does not write `daily_log` itself. `save_day()` was extracted into
`record_checklist_day()` and injected, so a day answered by talking goes through
the same activity row, the same audit trail and the same scoring as a day
answered by tapping. That function's docstring says a day logged there must be
indistinguishable from one logged by the legacy wizard; a second implementation
behind a chat window is exactly the drift it warns about, and it would surface
weeks later as a streak wrong by a day.

## Speed, cost and quality

A faster, cheaper Pulse gets used more, and everything else on the roadmap
depends on that. Before this work every turn ran on terra, re-sent about 8,500
tokens of instructions and tool schema, and spent its first round trip asking
for `get_day`. Four changes, and a way to measure them.

### The router: the cheap model for transcription

Most messages are transcription: "2 eggs for breakfast", a tapped meal card,
"what did I eat today?". The cheap model does those as well as the expensive
one at a tenth of the price. Corrections, deletes, plans and advice are
judgement, and stay on terra.

`assistant/router.py` decides before the first request:

- **Rules first.** Free, instant and explainable. A `[[meal=...]]` tag is a
  card tap (luna); `[[plan ... details=1]]` is generation (terra); "make that",
  "delete", "remove" are corrections (terra); "plan", "suggest", "how am I" are
  judgement (terra); a short log or a plain read is luna. The guided check-in is
  always terra, because it ranks what to ask next.
- **Then a one-word luna verdict**, only when the rules cannot tell ("yes",
  "the usual", "mood was 4"). Any failure there is terra: an outage in the
  router must not make Pulse dumber.
- **Escalation only goes up.** A luna turn that hits a tool error or ends with
  nothing to say finishes on terra. Nothing moves a turn down.
- **Sol** is reserved and off (`PULSE_SOL_ENABLED`); switched on, it takes only
  a finished study-plan or goal form.

Every decision carries a reason, such as `rule:simple_log` or
`classify:complex+escalated:tool_error`, and the reason is in the trace.

### The cached prefix is the same for everyone

The provider bills a repeated prefix at about a tenth of the price, for as long
as it matches byte for byte. The prefix is the tool schema, then the
instructions. They used to end with "Today's date is ...", so the cache broke
every midnight, and anything per-person added there (such as memories) would
have split it per account.

Now the instructions and schema are fixed text. The date and your confirmed
memories are a developer message at the front of the input, built by
`context_blocks(conn, user_id, today)` in `assistant/context.py`. A constant `prompt_cache_key` sends every account's
requests to the same warm cache. A test asserts the prefix is identical for two
people on two dates.

### Fewer round trips

- **The obvious first read is attached.** Free chat attaches `get_day` for
  today, and the check-in attaches `get_checkin_plan`, as a developer message
  just before the new message, after the history, so it does not break the
  cached part. It is skipped where it would be wasted (a tapped meal card, a
  plan being generated, "hi"). The model is told not to fetch it again.
- **Parallel tool calls.** "Oats and a banana" searches both in one response.
  The loop runs every call in the response, in order, before asking again.

### The reply streams, the tool calls do not

With `PULSE_STREAM` on (the default), reply text reaches the panel as `text`
events while it is written, so a two-second answer starts appearing in a few
hundred milliseconds. Tool-call arguments are never read from partial deltas.
They are acted on only from the completed response, because a half-parsed call
is how a wrong row gets written. The `done` event still carries the whole reply,
and that is what is stored and shown in the end.

### Traces: one row per turn

`ai_traces` (migration 031) records each turn: who, which feature, the route and
why, every model used, the tools in order with their timings, tokens, cached
tokens, estimated cost, total latency, time to first text, and how it ended.
It holds no content: no message, no arguments, no reply.

- **Thumbs up and down** sit under each reply in the panel and are stored on
  that turn's trace (`POST /api/assistant/traces/<id>/feedback`, your own
  replies only).
- **Admin → Pulse traces** lists the turns, newest first, 20 a page, with the
  median latency, cost per turn, cache hit rate, requests per turn and the
  split by model and tier.

A trace that cannot be written is skipped. The ledger is for the operator, and
it is never the reason somebody's breakfast was not logged.

### Measuring it: the eval suite

`tests/pulse_evals/` holds 48 scripted conversations: meals, sleep, lifestyle,
study, training, corrections, deletes, plans and goals, reads, ambiguous
messages, an escalation and a check-in. Each one runs through the real loop,
router and tools against a scripted fake provider, and must produce exactly the
expected tools, route and queued changes. None of them may change a row of the
person's data outside the proposal tables.

The same scripts measure the loop before and after (`-k compare -s`). "Before"
is the router and the prefetch switched off: every turn on terra, and `get_day`
as its own round trip. Token counts are estimated at four characters a token,
with the provider's cache simulated.

| Scripted, 48 turns | Before | After |
|---|---|---|
| Requests per turn (including the router's) | 2.56 | 2.04 |
| Input tokens per turn | 22,300 | 16,100 |
| Turns on luna | 0% | 52% |
| Estimated cost per turn | $0.0069 | $0.0026 |
| Shared prefix, chat / check-in | ~8,500 / ~7,300 tokens, rebuilt daily | same size, shared across people and days |

These are offline estimates. The real numbers come from the live run and from
Admin → Pulse traces.

**Live mode** (`PULSE_EVAL_LIVE=1`) runs the same scenarios against the real
API and reports cost, latency and how often the model matched the script. It
needs a key, costs a few cents, and refuses to run when `CI` is set. The owner
runs it by hand.

## Numbers, trends and charts

"Am I sleeping better?" used to be answered from whatever `get_day` returned
for the days the model thought to look at. That is a language model doing
statistics by eye, and it fails in predictable ways: a week with two logged
nights reads as a bad week, a missing day reads as zero, and two numbers that
moved together read as one causing the other.

So the arithmetic moved into code (`assistant/insights.py`). The model picks
what to ask for and writes a sentence or two; Python computes the numbers; the
panel draws the chart.

### The four tools

| Tool | Answers |
|---|---|
| `get_trend(metric, start, end, bucket)` | "how has my protein been this month", by day, week or month |
| `compare_periods(metric, a_start, a_end, b_start, b_end)` | "this week against last", "November against October" |
| `correlate(metric_a, metric_b, lag_days, start, end)` | "does my sleep go with my mood the next day" |
| `get_records(kind)` | heaviest set per exercise, longest check-in streak, best sleep week, biggest study and training days and weeks, best step and XP days |

All four are read-only, take the person from the tool context (there is no
user parameter to forge), and cap a range at 366 days.

### Where each metric comes from

| Metric | Source | Days combine by |
|---|---|---|
| `sleep_hours` | `sleep_entries.duration_minutes` (Analytics' `sleep_minutes`) / 60 | average |
| `kcal`, `protein_g` | `food_entries` x `foods` per 100 g (Analytics' queries) | average |
| `carbs_g`, `fat_g` | the same join, `carbs_per_100g`, `fat_per_100g` | average |
| `training_volume_kg` | `workout_sessions.total_volume`, kept in kg on write | sum |
| `workouts` | count of `workout_sessions` | sum |
| `study_minutes` | `learning_sessions.duration_minutes` | sum |
| `steps`, `water_ml` | `lifestyle_days` (Analytics' queries, zero counts as unlogged) | average |
| `mood`, `energy` | `lifestyle_days`, 1-5, null is unanswered | average |
| `weight_kg` | `body_measurements` where `metric = 'weight'`, pounds converted | average |
| `xp` | `daily_xp.total_xp` | sum |

Where the Analytics page already defines a metric, the tool reuses its SQL from
`analytics_api.METRICS`, so Pulse and the page cannot disagree about the same
number.

### The honesty rules, in code

- **A day with nothing logged is missing, not zero.** The queries return rows
  only for days with data. Every answer carries `observed_days` and
  `missing_days`, and a chart bucket with nothing in it is drawn as a gap.
- **Every number has a range and an n.** Each result has a `summary` sentence
  written by the server, for example "Sleep averaged 7.2 h across 21 of 30 days
  logged (Nov 18 to Dec 17 2026). 9 days had nothing logged and are left out,
  not counted as zero." The model is told to quote the range and count, and the
  chart card shows the same sentence as its caption.
- **"Not enough data" is an answer.** A correlation needs at least 14 days with
  both metrics logged. Below that the tool says so and gives no coefficient.
  A comparison with an empty period has no difference, and a trend line needs
  seven logged days.
- **Nothing is causal.** `correlate` reports Spearman's rank correlation (with
  Pearson for reference), n, and a plain label: below 0.1 "no clear
  relationship", then weak, moderate (0.3) and strong (0.5). Its sentence says
  "tended to go with" and ends "a pattern in the logs, not proof that one
  causes the other". The tool description and the system prompt say the same.
- **Totals of unequal periods are not compared as totals.** Study minutes over
  7 days against 27 are compared per calendar day, and the result says which
  basis it used.

### How a chart reaches the panel

Each tool builds a chart spec (`type` line or bar, `series`, `unit`, `range`,
`observed_days`, `missing_days`, `summary`) and puts it on the tool context.
The agent loop sends `ctx.charts` in the `done` event, next to `card`. The
model is told a chart was shown and gets the compact numbers, not the series,
so it never copies 30 points into its reply. Series longer than 40 points are
summarised for the model but drawn in full. At most three charts a turn.

The panel draws each spec as a small card under the reply (`ChartCard`): the
app's `TrendChart` for lines (averages) and a new `MiniBarChart` for bars
(totals, two-period comparisons, correlation thirds, lift records), both in the
design-system accent the server names. The chart is wrapped as an image whose
accessible label is the title, the summary and the count of empty buckets. It
fits a 402px phone. Charts are not kept in conversation history; a reloaded
chat shows the text.

A correlation is drawn as three bars: the paired days split into thirds by the
first metric (for example short, middle and long nights), with the average of
the second metric in each. That is easier to read on a phone than a scatter
plot, and it shows the size of the difference in the second metric's own units.

## Read-back after saving

The confirmation under a reply used to repeat the proposal: what Pulse *meant*
to save. What lands can differ. A lifestyle change merges with the steps you
typed this morning, a night's minutes are worked out from clock times, and a
bug could write a different number or nothing at all.

So after each action applies, `assistant/readback.py` reads the rows the applier
says it touched (its `effect`, the same record Undo uses), scoped to the
person, and returns:

- `stored_summary`, built from the rows ("Breakfast on 2026-12-17: Rolled oats
  80 g"), which the panel shows in place of the proposal's summary;
- `warning`, set when a stored value differs from the intended one ("Oats
  grams: asked for 80, stored 40") or a row is missing. It appears in amber in
  the confirmation, with "Check it on the page, or ask me to correct it."

Meals, sleep, lifestyle, study, workouts, edits, deletions, goal progress,
tasks and targets each have a specific check. Other actions are checked for the
rows they say they created. `store.apply()` attaches both fields to every
applied action and collects the warnings in `warnings`, which travel in the
`applied` event and in the proposal apply response. A read-back that itself
fails is reported as a warning and never undoes or fails the save. It never
corrects anything: a correction is a new proposal.

## The guided check-in

**Today —> Check in by chat** runs the whole day as a conversation. An
alternative route through the same data, not a replacement: tapping the list is
faster when you know what you did, talking is faster when you have to remember
it.

### The order is derived, not written down

The obvious way to build this is a fixed script — wake time, breakfast,
training, study. It works until the third day, when it asks about the workout you
logged from the gym two hours ago and you stop using it.

So `get_checkin_plan` computes the order from two numbers that were already in
`scoring/config.py` long before there was an assistant:

- **`measured_weight = 3.0` against `self_report_weight = 1.0`.** One answer
  about what you actually ate is worth three checklist ticks.
- **`self_report_ceiling = 0.5`.** An attribute with no measured evidence is
  capped at half, whatever the checklist claims. Asking about sleep does not
  merely add evidence — it lifts a ceiling.

Which gives the ranking without anyone having to invent one:

| Priority | Meaning |
|---|---|
| 3 | nothing has evidenced this attribute today, so it is stuck at 50% |
| 2 | nothing logged, but the attribute is evidenced by something else |
| 1 | the checklist — 1x, but the only direct evidence of Discipline |
| 0 | already recorded. Not asked about. |

Within a band, whichever topic unblocks the most capped attributes comes first:
training unlocks three, study two, sleep one.

A worked example. Nothing logged yet:

```
3  training  Agility, Stamina and Strength have no measured evidence today...
3  study     Focus and Knowledge have no measured evidence today...
3  food      Recovery has no measured evidence today...
3  sleep     Recovery has no measured evidence today...
3  steps     Stamina has no measured evidence today...
1  checkin   10 question(s) unanswered...
```

Log a workout and your steps, then ask again:

```
3  food      Recovery has no measured evidence today...
3  sleep     Recovery has no measured evidence today...
3  study     Focus and Knowledge have no measured evidence today...
1  checkin   10 question(s) unanswered...
0  steps     Already logged today - do not ask about this.
0  training  Already logged today - do not ask about this.
```

The model is given the reasons, not just the order, so it can explain itself
truthfully when asked why it wants to know about sleep. They are also true: the
50% in that sentence is the number the engine actually enforces.

### Goals and tasks close it, and rank nowhere

A check-in ends by asking about anything outstanding - open tasks, goals with a
number to move.

They are deliberately **not** in the weighted order above. `init_goals` is
registered with no recompute function, because a goal is an intention rather than
evidence, and neither goals nor tasks feed any attribute. Ranking them beside
sleep and training would mean inventing an analytical weight the scoring engine
does not give them, which is the kind of quiet dishonesty the rest of this app is
built to avoid.

So the plan carries them in a separate `follow_up` block that says
`affects_scores: false`, and the prompt asks for one question at the end, dropped
entirely if the person is done talking. Nothing to follow up on means no closing
question rather than a limp "anything else?".

### Each answer lands as you go

A check-in queues as it goes, sleep on one turn and training on the next, and
each turn's changes are applied when that turn ends, the same as free chat.
They get an **Open** link and Undo rather than taking the page away, because a
page that jumped on every answer would make the check-in unusable.

It used to be one Save card at the end, and the first version of that got it
wrong in a way no unit test caught: each turn's proposal superseded the last,
so the card held only the final topic and you pressed Save on something that
looked right and lost two thirds of what you had said. A browser found it in
about a minute.

The rule that fixed it still governs whatever is held for a tap (today, only
deletions): a pending card is extended within a conversation and superseded
only across conversations, so there are never two live Save buttons. Within
it, one-per-day actions replace rather than stack, so correcting your bedtime
updates the queued sleep instead of adding a second. The rule mirrors the
appliers: `_apply_sleep` deletes and reinserts, so two queued sleeps for one
date would be a card promising something the save cannot deliver.

## Scanning a nutrition label

**Nutrition —> Scan a label.** Photograph the panel on the back of a pack and
the product joins your catalogue, usable in the food picker and as a recipe
ingredient like anything else.

The shipped library has 248 foods and does not have the oat milk you actually
buy. Typing a packet in by hand means squinting at six numbers and getting the
units wrong on at least one, which is precisely the job for a camera.

### The model transcribes, the code computes

This is the whole design, and it exists because of one failure mode.

A panel states its values **per 100 g**, **per 100 ml**, or **per serving**. US
packaging leads with per-serving, EU packaging with per-100, and plenty of packs
print both in columns. Read the wrong one and every macro is off by the serving
factor — a 30 g cereal portion read as per-100 g understates the food by 70%.

Nothing about that looks broken. The numbers are plausible, the food saves
cleanly, and it quietly misreports every meal it is ever used in.

So the model is asked for two things it is good at — the numbers as printed,
and which column they came from — and explicitly **not** asked to convert. The
arithmetic happens in `label.to_per_100g`, which is pure, deterministic and
tested against every basis. Asking a language model to divide by 30 and multiply
by 100 is inviting an arithmetic error into the one place nothing would catch it.

The only conversion the model does do is kJ to kcal, because that factor is
exact and unambiguous.

### The review card shows its working

| | |
|---|---|
| **Conversion note** | "Scaled from a 30 g serving to 100 g (x3.33)" |
| **Unreadable list** | fields the model could not see, flagged amber rather than shown as a confident zero |

Both exist so the check is real rather than theatre. `x3.33 from a 30 g serving`
is checkable in a way that `400 kcal` is not, and *zero fibre* and *unknown
fibre* are different claims — only one of them belongs in somebody's intake.

A panel it cannot make sense of is refused with what to do about it: *"Could not
tell whether the panel is per serving or per 100 g — retake the photo with the
column headings visible."* Refusing beats guessing, because a guessed serving
factor produces a food that is wrong in a way nobody will notice.

### Firing the shutter on its own

Point the camera at the panel and it captures by itself, once the frame is
worth sending. The manual shutter never goes away.

**It did not work.** The first detector scored a frame as
`horizontalRules * 0.5 + verticalRules * 0.25 + denseText * 0.25` and captured
above `0.57`. The rule terms counted scanlines where a quarter of the pixels
changed sharply against the line above, which finds the black bars of a US panel
— while the pack is parallel to the sensor.

Measured against a rendered panel:

| Tilt | Score | |
|---|---|---|
| 0 degrees | 0.651 | fires |
| 2 degrees | 0.277 | never |
| 5 degrees | 0.027 | never |

Tilt smears a bar across several rows and the term collapses. With it gone the
other two cap out at `0.5`, so the threshold was **arithmetically unreachable**
— not unlikely, unreachable. Nobody holds a phone to two degrees, so it
never fired for anyone, and the preview said *"Centre the nutrition table"*
while a centred nutrition table sat in the middle of it.

#### What it looks for now

Three signals, none of which assume the pack is square to the camera.

| Signal | What it is | Why |
|---|---|---|
| **Banding** | Ink binned into rows at seven shear angles, best one wins | A tilted table is still a table. This is the term that was broken. |
| **Ink** | Share of the crop that is dark, after an Otsu split | Too little is a label too far away; too much is a thumb over the lens. |
| **Focus** | Share of edges that are steep rather than smeared | A blurred frame spends a scan on something the model cannot read. |

Ink and focus **multiply** rather than vote. Scoring all three as a weighted sum
is what let a blurred frame pass on banding alone; as gates, a beautifully
banded frame that is out of focus is simply not worth sending, and no amount of
banding can outvote that.

Two other things changed with it:

- **It scores the guide box, not the sensor frame.** The preview is
  `object-cover` in a 4:3 box, so a 16:9 stream loses its edges before anybody
  sees them. Judging the framing by pixels the person is not being shown is how
  a detector ends up disagreeing with the instruction printed over it.
- **Steady now means steady.** The old loop counted qualifying frames, which is
  also what you get panning along a shelf. Consecutive frames are compared.

The preview says which signal is short — *"Hold still while it focuses"*,
*"Move closer to the table"* — because *"Centre the nutrition table"*, held
forever, tells you nothing about what to change.

#### Why this has tests and the rest of the SPA does not

`frontend/src/lib/imageCapture.test.ts` is the first frontend test in the
project, and the reason is specific: this is arithmetic, it was wrong, and
nothing else could have caught it. Typecheck, lint and build all passed the
whole time it could not fire. Driving a browser did not catch it either —
the camera looked completely normal.

The fixtures are panels rendered into plain pixel buffers with tilt, blur,
lighting and sensor grain dialled by hand, so the tilt regression is four
assertions rather than a story. CI runs them on every pull
request.

Verified end to end the other way too: Chromium will serve a `.y4m` file as a
webcam, so a photograph of a panel held four degrees off square goes in as a
real camera stream. The current build fires on it and fills the review form. The
previous build, same feed, never fires at all.

### What it costs, and what leaves the device

Scanning runs on the **extraction model**, not the chat one — this is
transcription, not judgement. Measured: **$0.00045 a scan**, about a fortieth of
a check-in.

The photo is resized to 1400px on its long edge before it is sent. That is a
legibility floor rather than a guess: the interesting part is six numbers in
six-point type, and compressing past that starts making the model guess. It also
cuts a 4 MB camera file to about 300 KB.

Re-encoding as JPEG **strips the EXIF**, which on a phone carries GPS
coordinates. Sending someone's kitchen location to a third party along with a
picture of their cereal is not a trade anybody agreed to.

The image is held in memory for one request and **never written to disk**. It is
a picture of a packet; once the numbers are out there is nothing left to want.

### Bytes, not file names

The upload is checked against its own magic bytes rather than the declared
content type, which is whatever the client said it was. A photograph is the one
thing this app accepts that it did not generate, so it is the one place worth
looking. JPEG, PNG and WebP only — a camera produces nothing else, and every
extra format is another decoder to trust.

Request bodies are now capped at 8 MB, which until this feature there was no
limit on at all.

## Inventory and dishes

Nutrition has an inventory: the foods you keep at home, seeded with common
staples, plus anything you add (see
[NUTRITION.md](../workspaces/NUTRITION.md)). Pulse reads it with
`get_inventory`, and `search_foods` prefers your inventory and dishes over the
library, so "rice" means the rice you buy.

- **"I bought a bag of toor dal"** is `propose_inventory_item`. A library food
  is added by id. A food of your own needs its calories per 100 g from you or
  from a label, never from the model's guess: a guessed macro becomes part of
  every meal it is logged in, with nothing on screen to show it was a guess.
  If the numbers are not known, the answer is the label scanner.
- **"Save my rajma as a dish"** is `propose_dish`, with ingredients from the
  inventory first. Saving a dish is not eating it; a portion is logged only
  when you say you ate it.

Both apply when the turn ends, with Undo like everything else.

## Photos of a plate

A label is six numbers printed for you. A plate is not, which is why this is
built the other way round from the scanner: the model is trusted with the part
it is good at, recognising food and guessing a portion, and with nothing else.

**Every component, not just the big ones.** A rice bowl read as rice, carrot
and cucumber was logged at a third of its calories, because the shrimp, the
edamame and the spicy mayo were dropped. So the instructions ask for every
visible component, including dressings, herbs, seeds and garnishes. The strict
`record_plate` schema returns whether it is food, a `dish_name` when the plate
is one composed thing, and for each item a name, estimated grams, confidence, a
category and a per-100 g estimate.

**Matching is code, and nothing is dropped.** Each name is matched to the
person's dishes, then their inventory, then the library, with the same strict
matcher recipes use, after a small alias table (cilantro to coriander,
scallion to spring onion, prawns, jalapeño and so on). A matched item takes its
nutrition from its own food row; the model's estimate is ignored. An item the
app does not know at all becomes a **new food** from the model's per-100 g
estimate (checked by the same rules as a food typed by hand), marked "New ·
estimated" on the card and added to the person's inventory when they save, so
it can be corrected later and matched next time. Only an item whose estimate is
unusable is left for the person to pick, with up to four suggestions.

**A dish is logged as a dish.** When there is a `dish_name`, the card (the
`photo_meal` action, `PhotoMealCard.tsx`, the same card in Pulse and on the
Nutrition page) offers "One dish" or "Separate items", an editable dish name,
removable ingredients and "Add an ingredient". As one dish it saves the
ingredients as a recipe and logs a single line, e.g. "Shrimp rice bowl 348 g".
That recipe starts archived, out of the recipe book and the food list, because
one lunch is not a recipe. After saving, Pulse asks "Add Shrimp rice bowl to
your recipe book?" (`RecipeBookOffer.tsx`, from an `offer` the applier attaches
to the applied action), and yes calls `POST /api/dishes/<id>/keep`. An archived
dish is also not matched by later photos until it is kept.

**It is a turn in the chat.** The camera button in Pulse sends the photo to
`POST /api/assistant/meal-photo` with `from_chat=1`. The thread records "Photo
of my plate" and Pulse's reply under it ("That looks like a shrimp rice bowl. I
can see ..., and spicy mayo is new to you..."), so both are there after a
reload; the image itself is shown only in the session it was sent from.

**It is an ordinary proposal, held for Save.** Unlike a meal typed in chat,
which applies when the turn ends, a photo meal is pending (it supersedes any
other pending one), because the list itself is a guess. Nothing is written until Save, the edited
copy is checked again when applied (food ids must be theirs or the library's,
portions plausible, a locked day refused), and one Undo takes back the meal, the
recipe and any new foods together.

**What it costs.** About 1,500 input tokens (the resized image is roughly 765 of
them) and 300-600 output now that each item carries an estimate, so under a
cent a photo at current chat-model prices. Portion-judging is judgement, so the
call uses the chat model unless `OPENAI_VISION_MODEL` names another. Every call is budget-checked first and recorded in `ai_usage` as
`meal_photo`, failures included.

**What leaves the device, and what stays.** The same preparation as labels: the
photo is resized to 1400 px and re-encoded as JPEG, which strips EXIF and its
GPS. The server checks magic bytes and the 8 MB cap, holds the image in memory
for one request, and never writes it to disk or the database; a test looks for
it in every table. The request is sent with `store: false`.

## Logging a session

Ask to log a workout and the assistant looks for your saved routines first.

```
you        "I want to log my workout"
           -> Back & Biceps  (4 exercises)
           -> Chest & Triceps (4 exercises)
you        picks one
           -> a row per exercise, targets pre-filled, each with its own numbers
you        corrects what differed, unticks what you skipped, adds what you added
           -> one card to confirm
```

With no routines saved it asks which muscles you worked and offers exercises
from those groups instead, with nothing pre-ticked.

### Why a row per exercise

The first version asked for "sets each", "reps each" and "weight each" — one
set of numbers for everything you ticked — and flattened the lot into a
sentence for the model to re-read.

That is fine for a circuit that genuinely is 3x10 and wrong for every other
session, because nobody benches and curls the same load. It recorded a number
that was false for most of the exercises, or you gave up and typed the session
out by hand.

Routine rows arrive **pre-ticked with the targets filled in**, because you said
you followed that routine — the likely edit is removing one, not adding six. A
muscle-group pick arrives with **nothing ticked**, because that list is a menu of
what you *could* have done and a pre-ticked menu logs the menu.

Every card can add an exercise from the library. Nobody follows a routine
exactly, and without that you log the plan rather than the session.

### Why the card submits data rather than a sentence

Every other card answers by composing a sentence and sending it as an ordinary
chat turn. That is a good rule — one validated path — and this deliberately
departs from it.

Six exercises with their own sets, reps, weights and units flatten into a
paragraph that costs one round trip to write and another to re-parse, and throws
away the exercise ids the card already looked up — so the model searches every
name back up and can pick the wrong Bench Press.

So the card submits what it already knows, and the server queues it by calling
**the same tool function the model would have called**. Same validation, same
plausibility checks, same confirmation card. It is not a second path into the
database; it is the same path with a different caller, and it costs nothing.

## Kilograms and pounds

The workout card carries a `kg`/`lb` toggle, defaulting to
`user_profile.weight_unit`, and the sets it queues store the unit they were
entered in. So does the logging screen, which is where the same preference and
the same conversion rules are written down in full: see
**[TRAINING.md](../workspaces/TRAINING.md#kilograms-and-pounds)**.

Two things are worth repeating here, because the assistant is a second way
into the same table:

- **Weights are stored exactly as entered and converted only on read.** The
  tool layer applies its plausibility ceiling in kilograms — 600 kg is the
  limit whichever unit you typed — and stores the number untouched.
- **`scoring/units.py` owns the factor.** The tool that totals a session's
  volume uses the same SQL fragment the Training endpoints use, because the
  version that drifts is always the one nobody is looking at.

A real session logged through the card at 40/135/65 lb stores **3483.6 kg**,
not 7680.

## What a scanned label knows about a serving

A panel does not only say what is in 100 g. It usually says what one serving is,
and that is what somebody actually eats.

| Label says | Stored as |
|---|---|
| Whey protein, "per scoop (30 g)" | `serving_name` "1 scoop", `serving_grams` 30, **countable** |
| Chicken breast, "per 100 g" | no serving, not countable |

`is_countable` is what makes the food picker offer **"2 scoops"** instead of
making you do the 30 g multiplication in your head before typing it. It is set
only when the label names a serving as a thing — a scoop, a bar, a slice —
*and* says what one weighs, because a counter without a weight cannot be turned
into macros.

## Editing a proposal, and why that is safe

The card lets you correct numbers, because the mistakes are numeric. The
assistant rarely invents a meal you did not eat; it mishears eighty as eight
hundred.

The edited payload comes back from your browser, so it cannot simply be trusted.
`store.apply` reconciles it against what was stored: **same number of actions,
same types, same order — only values may differ.** An edit is a correction, never
a new instruction.

Without that check, "log a 300 kcal breakfast" could come back as "delete every
workout" and the Save button would mean nothing.

Shape is not enough on its own, because the values are still yours to write. So
every applier checks its values again when it runs, as if the model had never
seen them: a food or exercise id must be in the library or your own, a logged
entry needs a real `YYYY-MM-DD` date, and an edit or a deletion is held to the
7-day lock by the date of the row it touches, not the date written on the card.
Before the December 2026 security review, a card edited to carry another
account's food id, or a deletion re-pointed at last month's entry with its date
blanked, went through. See [SECURITY_REVIEW.md](../security/SECURITY_REVIEW.md).

A proposal can be applied once. A second proposal supersedes a pending one, so
there are never two live Save buttons — pressing the older one would log
something you already talked past.

## What it costs

The first feature here that spends per request, so it is metered before it can
spend anything.

| | |
|---|---|
| Conversation | `gpt-5.6-terra`, $2 / $12 per Mtok |
| Extraction | `gpt-5.6-luna`, $0.20 / $1.20 per Mtok |
| Measured | ~$0.036 an uncached turn, ~$0.014 cached |
| A four-request check-in | ~$0.02 |

Per account: a daily cap and a monthly cap, both configurable, both defaulting
low. At the ceiling the assistant declines politely and says the rest of the app
still works — which it does, entirely.

**Admin → Assistant spend** shows the last 30 days broken down by feature,
because one total tells you the bill is too high and nothing about which part to
fix.

### The dollars are estimates and the page says so

They are computed locally from configurable rates. That is deliberate: the
provider's own billing lags by minutes to hours and reports the whole
organisation, so it cannot answer the one question the cap needs answered —
*may this person make a request right now?*

When the estimate and the invoice disagree, the invoice is right and the rates
want correcting:

```
OPENAI_PRICE_GPT_5_6_TERRA_INPUT=1.80
```

Tokens, by contrast, are recorded as fact. Failed requests are recorded too: a
log that counts only successes under-reports exactly when something is going
wrong.

## Configuration

```bash
OPENAI_API_KEY=                      # absent: the feature hides itself entirely
OPENAI_CHAT_MODEL=gpt-5.6-terra
OPENAI_EXTRACTION_MODEL=gpt-5.6-luna
OPENAI_VISION_MODEL=                 # meal photos; blank uses the chat model
ASSISTANT_MONTHLY_BUDGET_USD=3.00
ASSISTANT_DAILY_BUDGET_USD=0.75

# Speed, cost and quality (all optional)
PULSE_MODEL_LUNA=                    # default: OPENAI_EXTRACTION_MODEL
PULSE_MODEL_TERRA=                   # default: OPENAI_CHAT_MODEL
PULSE_MODEL_SOL=gpt-5.6-sol
PULSE_ROUTER=1                       # 0: every turn on terra, as before
PULSE_ROUTER_CLASSIFY=1              # 0: unclear messages go to terra without asking luna
PULSE_SOL_ENABLED=0                  # 1: finished plan and goal forms run on sol
PULSE_PREFETCH=1                     # 0: the model fetches get_day itself
PULSE_STREAM=1                       # 0: the reply arrives whole
PULSE_PROMPT_CACHE_KEY=neural-log-pulse
```

With no key, `/api/assistant/state` reports `configured: false` and the SPA
renders no chat button at all — not a disabled one, not a "coming soon". An
instance without a key is the app as it was, and every workspace the assistant
can reach is reachable by hand.

## Privacy

`store=False` on every request: the provider is asked not to retain the
conversation. Someone's food, sleep and training is the most personal data this
app holds and it should not sit on a third party's disk because a default said
so.

Conversations are stored locally, per account, in `ai_conversations` and
`ai_messages`.

Memories (`ai_memories`) and the journal search index (`journal_fts`) are
also local and per account. The extraction call sends the provider the text of
one finished conversation and the list of your existing memories, with
`store=False`, and nothing else. Every memory can be seen, edited or deleted on
the memory page, "Forget everything" deletes them all, and deleting an account
deletes its memories, scan records and journal index rows. The Excel export
covers check-ins only, not memories (it does not cover meals or sleep either),
so memories are not in it; the memory page is where they can be read. Tool calls are not replayed into later turns — only your text and
the assistant's — which halves the token count and avoids feeding a stale
`get_day` from an hour ago back to the model.

## Testing it without spending anything

The tool layer is ordinary Python over the ordinary database, so the part that
decides what happens to your data is tested exhaustively and for free. The agent
loop is tested against a scripted fake client, which makes the interesting cases
— a model that invents a food id, one that loops forever, one that goes down
mid-turn — ordinary tests rather than things you hope not to see.

Nothing in the suite reaches the network. The evaluation suite in
`tests/pulse_evals/` is part of it; only its opt-in live mode calls the API.

## Related

- [`assistant/tools.py`](../../assistant/tools.py) — the tool descriptions are the
  assistant's personality; they decide whether it asks about your protein or
  your bedtime
- [`assistant/store.py`](../../assistant/store.py) — `apply()` is the security
  boundary
- [`assistant/router.py`](../../assistant/router.py) — which model a turn runs on,
  and why
- [`assistant/context.py`](../../assistant/context.py) — what goes in the first
  input message instead of the instructions, and the prefetch
- [`assistant/traces.py`](../../assistant/traces.py) — one row per turn
- [`assistant/insights.py`](../../assistant/insights.py) — trends, comparisons,
  correlations and records, computed rather than guessed
- [`assistant/readback.py`](../../assistant/readback.py) — what was actually
  stored, after each change
- [`assistant/cardkit.py`](../../assistant/cardkit.py) — the card and field shapes
  every flow builds, defined once so the cards cannot drift apart
- [README.md](README.md) — how Pulse is built, with diagrams
- [`assistant/meal_photo.py`](../../assistant/meal_photo.py) — plate photos, matched in code
- [`assistant/memory.py`](../../assistant/memory.py) — memories and journal search
- [ARCHITECTURE.md](../architecture/ARCHITECTURE.md) — how the app is built
