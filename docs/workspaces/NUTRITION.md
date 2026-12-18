# Nutrition and Lifestyle

What you ate, how you slept, how much you moved and drank. This workspace turns
the rest of the day into data the way [TRAINING.md](TRAINING.md) did for the gym,
and it is what finally gives Recovery something real to measure.

## Motivation

Before this workspace the app could tell you a great deal about two hours in a
gym and essentially nothing about the other twenty-two. Recovery had been
`unobserved` because nothing fed it, and Discipline rested entirely on a
checklist you graded yourself.

The tricky part is not the tracking. It is deciding what deserves to move a
score. Half of what this workspace collects is self-reported feeling, and the
project's scoring doctrine says a number the app cannot verify does not get to
reach the top of the scale. So the interesting design work here is the line
between *behaviour* and *feeling*.

The second problem is friction. Logging food item by item is the slowest thing
in the app, so most of what changed since the first version is about getting a
meal in with fewer taps: an inventory of what you keep, dishes you cook once and
log by the serving, a label scanner, and a photo of the plate.

## What is scored, and what is not

| Recorded | Feeds | Why |
|---|---|---|
| Sleep duration | Recovery | Measured behaviour, and the strongest signal here |
| Sleep schedule consistency | Discipline | Going to bed at a similar hour is something you control |
| Steps | Stamina | Measured quantity; blends with logged cardio |
| Water and calorie adherence | Discipline | Hitting a target you set is adherence |
| Mood, stress, energy | **nothing** | Feelings, not behaviour |
| Sleep quality | **nothing** | Same |
| Body weight, body fat, waist | **nothing** | Outcomes, not actions |

Scoring a feeling would be dishonest in the same way an unevidenced "I trained"
is, and worse: it would pay you to report feeling good. They are charted instead,
so you can see what correlates with what. See
[SCORING.md](../progression/SCORING.md) for how the ratios are blended.

Protein feeds **Discipline**, never Strength. Eating protein is not training.

## The page: three areas

The Nutrition page (`/nutrition`) has three areas behind a tab bar, one at a
time. The area and the day live in the URL (`?view=inventory`, `?view=dishes`,
`?date=...`), so History and Pulse can link straight to them.

- **Today's meals**: the day, its totals against your targets, and the four
  meals (breakfast, lunch, dinner, snack).
- **Inventory**: what you keep at home, as category tiles.
- **Dishes**: what you make from it, with per-serving and per-100 g numbers.

What you ate, what you keep and what you make are different questions, and a
single long page made the second and third look like footnotes to the first.

The header carries the three fastest ways in: **Photo of my plate**, **Scan a
label** and **Add food**. The photo and the scanner need the assistant to be
configured; without it they say so and offer the manual form instead.

**An inventory item is something you have; a dish is something you made.** An
apple is both an inventory item and a snack, and it is also an ingredient. A pan
of dal is none of those until it is cooked. Keeping the two apart means an apple
is logged as an apple, by the piece or by the gram, and a dish is logged by the
serving, while either can go into a new dish.

## The food library

256 curated foods in `data/foods.json`, synced into the `foods` table on startup
by `scoring/foodlib.py`: the same arrangement as the exercise library, for the
same reasons.

Everything is stored **per 100 grams**. That is how nutrition data is published,
and more importantly it is the only basis on which recipes compose: a dish is the
weighted sum of its ingredients, which only works if everything shares a unit.
Serving sizes ("1 medium banana", 120 g), millilitres for drinks and household
measures like a cup are display conveniences on top (migrations 013 and 016), so
nobody has to weigh a banana or convert a mug of coffee in their head. Grams
remain what is stored.

Coverage is deliberately home-cooking-shaped: staples, whole ingredients and
common dishes, including Indian staples. It has no branded supermarket products.
That is the trade made when choosing a curated file over an external API: no
network dependency on every search, no rate limits, no third-party service to be
down in production. The inventory, the label scanner and dishes cover the gap.

Alcohol is the one place calories do not reconcile with 4/4/9: ethanol carries
7 kcal/g and is not a macronutrient. The library test exempts wine and spirits
rather than treating it as an error.

## Inventory

A food log is easiest when the thing you ate is already there. The library is
both too big to browse and still missing the packet of noodles in your cupboard.
What people actually reach for is much smaller: what they keep at home.

**Everyone starts with the staples.** Every account gets 66 common foods:
onions, tomatoes, cabbage, bell peppers, apples, bananas, four kinds of milk,
cheese, paneer, rice, oats, dal, eggs, oils, salt, turmeric, cumin and so on.
The list lives in one place, `data/pantry_defaults.json`, and every slug in it
must exist in the library (a test checks). New accounts are seeded at
registration; existing accounts are seeded on startup. The file carries a
`version`, recorded per user in `pantry_seeded`; bump it when you add a staple
and existing accounts get the new one on the next start, without anything they
hid coming back (`INSERT OR IGNORE` against the `(user_id, food_id)` index).

**Staples are hidden, not removed.** Someone who never buys milk should not have
to scroll past it, but a staple deleted by a mis-tap is gone. So a staple can
only be hidden; it comes back under "Show hidden items". The API refuses a
`DELETE` on one with a 400 that says so.

**Your own items come from three places.** From the library (a picker that
leaves out what is already in the inventory), from a scanned label, or typed in.
Anything you create joins the inventory as it is created: `POST /api/foods` both
writes the food and adds it, because typing in a pack of noodles is how somebody
says they have it. Asking Pulse to add something, or a plate photo with a food
the app has never seen, lands in the same place. Each item can carry an optional
cuisine tag (Indian, Japanese, Italian) and a short note.

**Removing your own food archives it.** It leaves the inventory and the food row
is archived rather than deleted, so meals you already logged with it keep their
numbers. A library food simply leaves the inventory.

### Category tiles

Sixty-odd staples listed at once buried the few things anyone was looking for.
So the inventory is a grid of short cards, one per category, in a fixed order
(vegetables, fruit, dairy, grains, legumes, protein, nuts and seeds, fats,
condiments, drinks, sweets, prepared). The order lives in `pantry.CATEGORY_ORDER`
on the server, so the page and Pulse group things the same way. Each tile shows
its icon, a count and the first few names.

Three rules keep it calm:

- **Tiles never move.** Opening a tile shows its items in a full-width panel
  under that tile's own row, so nothing else on the grid reflows. The grid is one,
  two or three columns wide depending on the screen, and the rows are computed
  from the same breakpoints.
- **One category is open at a time.** Opening another closes the last, so the
  page never grows into a stack of open lists.
- **Rare actions are tucked away.** Each item row has "Log it" and a **More**
  button; editing the cuisine and note, and hiding a staple or removing your own
  item, sit behind More.

Search filters across names, cuisines and notes; while searching, the first
category with a match opens. When Pulse adds something it links to
`?highlight=pantry_items:N`, and that item's category opens so the row is on
screen.

## Dishes and recipes

The library alone cannot describe what you actually cook. A dish fixes that:
name it, pick the ingredients that went in, and it becomes one entry in the food
picker. The builder offers inventory items first, then everything else.

Four decisions:

**A dish is a food.** Saving one writes a row in `foods` with
`source = 'recipe'`, so logging a dish and logging a plain ingredient are the
same `food_entries` insert everywhere downstream. The ingredient breakdown lives
in `recipes` / `recipe_ingredients` for later editing. `/api/dishes` and the
older `/api/recipes` are the same handlers over the same storage; the dishes
name adds a cuisine and per-serving figures alongside per-100 g.

**The macros are always derived, never typed.** Correcting an ingredient
corrects every meal already logged with the dish, and the endpoint rescores
every day when you save.

**Cooked weight is stored separately from the raw sum.** Rice roughly triples, a
sauce reduces, roasting drives off water. Dividing by the raw ingredient total
when a dish lost a third of its mass would understate its density by a third and
quietly under-report every meal made from it. Leave it blank and the raw sum is
used, which is right for anything assembled rather than cooked.

**Deleting archives.** Meals point at the dish's food row, and removing it would
rewrite past calorie totals.

### The recipe book

`/nutrition/book` shows your dishes as a book: a page of ingredients and per-100 g
numbers, then a page for the method (an ordered list of steps) and notes. Every
page links to the same builder for editing. Pulse can fill it too: "suggest a
protein-rich dinner" walks through meal, diet and cuisine with tap cards, offers
two or three recipes with calories and protein per serving, and "Add to my recipe
book" saves one as an ordinary dish with Undo.

### The picker says where each result came from

Search results are labelled Inventory, Dish, Yours or Library, in that order, so
the oat milk you keep beats the three in the library you have never bought. A
hidden staple reads as Library again, which is what hiding it was for.

## The label scanner

The library does not have the oat milk you actually buy, and typing a packet in
by hand means squinting at six numbers and getting the units wrong on at least
one. So: photograph the nutrition panel.

**The model transcribes; the code computes.** A panel states its values per
100 g, per 100 ml or per serving, and which one it is decides everything. A 30 g
cereal portion read as per-100 g understates the food by 70%, and nothing about
the result looks broken. So the model (`assistant/label.py`) is asked for the
numbers as printed and which column they came from, and is explicitly not asked
to convert. `to_per_100g` does the arithmetic, deterministically and under test.

**The scan fills a form; the person checks it.** `POST /api/assistant/label`
writes nothing. The form shows what arithmetic happened ("x3.33 from a 30 g
serving") and flags fields the model could not read rather than filling them
with a confident zero. Saving goes through `POST /api/foods` like any typed-in
food, with the same validation in `pantry.clean_food` (no more than 900 kcal or
100 g of a macro per 100 g, a known category, a plausible serving), and the food
joins the inventory. The photograph is never written to disk.

## Plate photos

**Photo of my plate** (or the camera in the Pulse composer): take a picture of
what you are eating and get a meal to check.

**The model names; the code decides.** The model reports what is on the plate and
roughly how many grams of each. It never supplies the calories of a known food.
`assistant/meal_photo.py` matches each name, in code, to your dishes first, then
your inventory, then the library, with the same strict matcher recipe
suggestions use ("rice" must not become "rice cakes"). A matched item's
nutrition always comes from its own food row.

**One dish or separate items.** When the photo is one composed thing (a rice
bowl, a salad, a curry with toppings) the model names it, and the card offers to
log it as that dish (its ingredients saved as a recipe, one line in the meal) or
as separate items. An apple and a coffee stay separate.

**Unknown foods are added, not dropped.** A plate is rarely all library foods: a
dressing, a garnish, a brand of noodles. The model also gives a per-100 g
estimate for every item, used for one thing only: an item that matched nothing
becomes a new food in your inventory, marked as estimated so it can be corrected
later. Dropping it would log a 700 kcal bowl as 270. Anything that still cannot
be placed is listed under the card with a few likely foods to tap, or a search.

**The recipe-book offer.** A dish logged from a photo is saved out of sight (an
archived recipe) so a one-off lunch does not become a recipe nobody asked for.
After saving, Pulse asks whether it should go in the recipe book; "yes" calls
`POST /api/dishes/<id>/keep`, which un-archives it.

**Nothing is logged until Save.** The result is an ordinary pending proposal:
every portion editable, items removable, more addable, meal choosable, and Undo
takes it back. The photo lives in memory for one request and is never stored.
See [ASSISTANT.md](../pulse/ASSISTANT.md#photos-of-a-plate) for the model, costs
and privacy.

## Energy balance

TDEE is estimated with Mifflin-St Jeor times an activity multiplier, adjusted by
your goal. Body weight comes from `body_measurements`, which Training already
fills; a second copy on the profile would drift from the first.

`resolve_targets()` returns a `sources` map saying whether each number was
**set** by you, **estimated** from your profile, or **unknown**. The UI renders
estimates with an asterisk and a caveat, because Mifflin-St Jeor carries roughly
10% error and activity multipliers considerably more.

When the inputs are missing, `tdee()` returns `None` rather than falling back to
defaults. An app that invented a TDEE would then show you a confident surplus or
deficit against a number it made up.

Targets (calories, protein, water, steps, sleep, weekly study) live on
`user_profile`. They can be edited in Settings or by asking Pulse ("set my
protein to 150 g"), which shows the targets form prefilled with today's values.

## Sleep and the Lifestyle page

Sleep, water, steps, sunlight, mood, stress, energy and the journal live on the
Lifestyle page (`/lifestyle`), served by the same blueprint.

**Entries are keyed to the date you woke up.** A night spans two calendar dates,
and keying it to the bedtime would file a 01:00 bedtime under the previous day
and make every late night look like a missing night.

**Duration is a band, not a threshold.** Below target, credit falls off
proportionally. At target and for two hours beyond, full credit. Past that it
tapers toward a floor of 0.6: eleven hours is not better recovery than eight,
but the evidence that it is actively bad is weak enough that it should not
crater the score either.

**Consistency uses a circular spread.** As raw minutes past midnight, bedtimes of
23:50 and 00:10 are 1430 and 10, a 23-hour gap by plain standard deviation. The
most disciplined possible sleeper would have scored the worst possible
consistency. So the times are rotated around their own circular mean before the
spread is taken. The tolerance is 90 minutes, deliberately forgiving: a weekend
lie-in should cost something, not everything.

**A lifestyle write merges.** `PUT /api/lifestyle/<date>` merges field by field.
The water tracker and the mood scale are separate controls on the same row, and
a replacing write would mean tapping "+250 ml" wiped the mood you recorded an
hour earlier.

## The 7-day window

Meals, sleep and lifestyle days can be corrected for a week after their date and
are then fixed, enforced by `locks.py` on every write path, the page's and
Pulse's alike. See [HISTORY-AND-LOCKS.md](HISTORY-AND-LOCKS.md). The inventory
and dishes are not dated records and are not locked.

## How it's built

```mermaid
flowchart LR
  subgraph UI["SPA"]
    page["Nutrition page<br/>[pages/Nutrition.tsx]"]
    panels["Inventory and Dishes<br/>[InventoryPanel.tsx, DishesPanel.tsx]"]
    capture["Photo and label<br/>[MealPhoto.tsx, LabelScanner.tsx]"]
    book["Recipe book<br/>[pages/RecipeBook.tsx]"]
  end
  subgraph API["Flask"]
    napi["Nutrition API<br/>[nutrition_api.py]"]
    aapi["Photo and label routes<br/>[assistant_api.py]"]
  end
  subgraph Pulse["Pulse"]
    ptools["Meals and recipes<br/>[assistant/tools.py]"]
    pantrytools["Inventory and dishes<br/>[assistant/pantry_tools.py]"]
  end
  subgraph Logic["Modules"]
    pantry["Inventory rules<br/>[pantry.py]"]
    photo["Plate reader<br/>[assistant/meal_photo.py]"]
    lbl["Label reader<br/>[assistant/label.py]"]
    recompute["Rescore<br/>[app.py recompute_after_change]"]
  end
  subgraph DB["SQLite"]
    foods[("foods, recipes,<br/>recipe_ingredients")]
    pitems[("pantry_items,<br/>pantry_seeded")]
    entries[("food_entries")]
    life[("sleep_entries, lifestyle_days,<br/>user_profile")]
  end
  page --> napi
  panels --> napi
  book --> napi
  capture --> aapi
  capture -- "save scanned food" --> napi
  aapi --> lbl
  aapi --> photo
  napi --> pantry
  napi --> foods
  napi --> entries
  napi --> life
  napi --> recompute
  pantry --> pitems
  pantry --> foods
  photo --> pantry
  photo -- "dish as recipe" --> napi
  photo --> entries
  pantrytools --> pantry
  pantrytools --> napi
  ptools --> entries
  ptools --> foods
```

- **SPA.** `pages/Nutrition.tsx` owns the tab bar, the day and the dialogs;
  `components/nutrition/` holds the inventory tiles, the dishes list, the dish
  builder (`RecipeBuilder.tsx`), the food picker, the label scanner and the
  plate photo. `pages/RecipeBook.tsx` is the book view at `/nutrition/book`.
- **Flask.** `nutrition_api.py` is a blueprint with the auth helper, database
  helper and `recompute_after_change` injected at registration, so it never
  imports `app`. The two vision routes live in `assistant_api.py` because they
  need the model client.
- **Modules.** `pantry.py` is the one implementation of the inventory, shared by
  the endpoints, the plate reader and Pulse. `meal_photo.py` reuses
  `nutrition_api.create_recipe` to save a plate as a dish.
- **Pulse.** `search_foods`, `propose_meal`, `present_meal_picker`,
  `propose_edit_food_entry`, `start_recipe` and `present_recipe_options` live in
  `assistant/tools.py`; `get_inventory`, `propose_inventory_item` and
  `propose_dish` in `assistant/pantry_tools.py`. Writes are queued as proposals
  and applied, with Undo, through the appliers registered in those modules.

## Data model

| Table | Grain | Notes |
|---|---|---|
| `foods` | one food | Library (`user_id IS NULL`), your own (`custom`), or a dish (`recipe`) |
| `recipes` | one dish | Cooked weight, servings, cuisine, ordered method steps |
| `recipe_ingredients` | one ingredient | Ordered by `position` |
| `pantry_items` | one food a person keeps | Unique per `(user_id, food_id)`; `is_default` staples are hidden, never removed |
| `pantry_seeded` | one user | Which version of the staples list they were given |
| `food_entries` | **one thing eaten at one meal** | The grain of the workspace |
| `sleep_entries` | one night | Keyed to the wake date; unique per date |
| `lifestyle_days` | one day | Water, steps, sunlight, mood, stress, energy, journal |
| `user_profile` | one user | Targets and the minimum needed for a TDEE |

`food_entries` does **not** denormalise macros. They are always the food's
per-100 g values times grams, computed on read, so correcting a food's data
corrects every meal that used it instead of leaving a trail of rows frozen at
the wrong numbers.

`lifestyle_days` is one row per user per day rather than a metric-per-row table:
these are always read together for a single date, always upserted together by
one form, and a tall table would turn every dashboard read into a pivot.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/foods` | Library plus your own, filtered by `q`, `category`, `source`; ranked inventory, dish, yours, library |
| POST | `/api/foods` | A food of your own; joins your inventory |
| GET POST | `/api/inventory` | Your inventory with category counts (`q`, `category`, `include_hidden`); add a library food (`food_id`) or a new one (`food`) |
| GET PUT PATCH DELETE | `/api/inventory/<id>` | One item; hide, restore, tag; remove your own (staples can only be hidden) |
| GET POST | `/api/dishes` | List with per-serving numbers; build a dish |
| GET PUT DELETE | `/api/dishes/<id>` | Load; rebuild (rescores history); archive |
| POST | `/api/dishes/<id>/keep` | Put a dish logged from a photo into the recipe book |
| GET POST, GET PUT DELETE | `/api/recipes`, `/api/recipes/<id>` | The same handlers under the older name |
| POST | `/api/assistant/label` | A label photo in, a food to confirm out; writes nothing |
| POST | `/api/assistant/meal-photo` | A plate photo in, a pending meal proposal out |
| GET | `/api/nutrition/<date>` | A day's meals, totals and targets in one response |
| POST | `/api/nutrition/<date>/entries` | Log something, by `grams` or by `servings` |
| PUT DELETE | `/api/nutrition/entries/<id>` | Correct or remove it |
| GET POST | `/api/sleep` | Recent nights; upsert one |
| GET | `/api/lifestyle` | The Lifestyle dashboard |
| GET PUT | `/api/lifestyle/<date>` | One day, merged field by field |
| GET PUT | `/api/profile` | Profile and resolved targets |

## A bug worth remembering

Verification screenshots taken at 20:02 in UTC-5 showed an empty day the API
definitely had data for. The cause was `new Date().toISOString().slice(0, 10)`,
the obvious way to get today's date and wrong: it is UTC, so west of UTC it rolls
over to tomorrow every evening.

`Today.tsx` had already solved this with a local-date helper and a comment
explaining why; Training and Nutrition then each wrote the UTC version again. All
of them now use one shared helper in `frontend/src/lib/date.ts`, so there is
nowhere left for it to come back. Timestamps are a different question: an
instant in time is correctly stored as UTC.
