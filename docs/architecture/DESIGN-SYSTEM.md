# Design System

## Motivation

Neural Log grew from one checklist page into a dozen sections - Home, Today,
Training, Nutrition, Feed, Library, Lifestyle, Learning, Goals, Achievements,
Analytics, Profile - plus Settings, Admin and the Pulse panel that floats over
all of them. Pages designed independently become different apps wearing the
same logo.

So the visual decisions live here, once, as tokens and primitives. A workspace
should be assembled from these pieces rather than styled from scratch. If you find
yourself picking a hex value or a font size by hand while building a feature, that's
the signal something is missing from this document.

Everything below is defined in `frontend/src/index.css` under Tailwind v4's
`@theme`, which turns each token into a utility class (`--color-surface-card` ->
`bg-surface-card`).

## The design language

R8 retuned the tokens to Apple's design language. That language is not a colour
scheme, and copying their blue would not have produced it. It is four habits:

1. **Contrast at the extremes.** A true black ground, near-white type, and
   neutral grey between them. The previous palette was a blue-tinted charcoal;
   the tint was the main thing separating it from the reference.
2. **Chrome is a material, not a panel.** The sidebar, top bar and mobile tab bar
   are translucent and blurred, with content visibly scrolling underneath.
3. **Type does the work.** Large, tight, heavy headlines and small quiet labels,
   with little in between and no decorative border where space will do.
4. **Motion is physical and brief.** One easing curve for the whole app.

What did **not** change: the category accents. Those are data identity, and
restraint applies to chrome, not to a radar chart that has to tell sleep from
strength at a glance.

## Surfaces

The app is dark by default. Depth comes from surface colour rather than shadow -
shadows on a near-black ground mostly read as mud.

| Token | Value | Used for |
|---|---|---|
| `surface-base` | `#000000` | Page background. True black, so an OLED panel switches those pixels off |
| `surface-card` | `#1d1d1f` | Cards, panels, the default raised plane |
| `surface-raised` | `#2c2c2e` | Hover states, inputs, skeletons |
| `surface-overlay` | `#3a3a3c` | Modals, tooltips, popovers |
| `line` | `#2a2a2c` | Hairline borders |
| `line-strong` | `#48484a` | Emphasised borders, scrollbar thumbs |

### Materials

Two utility classes in `index.css` rather than tokens, because they are a
recipe rather than a value:

| Class | Used for |
|---|---|
| `material-chrome` | Sidebar, top bar, mobile tab bar |
| `material-panel` | Sheets and popovers that float over content |

Both are `saturate(180%) blur(...)` over a translucent ground. The `saturate()` is
the part that matters and the part everyone omits: it lets colour bleed through,
which is why Apple's bars look alive rather than like sheets of grey glass. Both
have an opaque fallback under `@supports`, because without `backdrop-filter` the
content would scroll illegibly underneath.

## Text

| Token | Value | Used for |
|---|---|---|
| `ink` | `#f5f5f7` | Primary text. Off-white, not pure white - less glare |
| `ink-muted` | `#a1a1a6` | Labels, secondary text, axis ticks |
| `ink-subtle` | `#6e6e73` | Metadata, captions, disabled |

## Colour

Category colours carry identity in navigation and data series. Page actions use
the softer palette from their hero: warm peach for Training, sage for Nutrition,
lavender for Lifestyle, blue for Learning and Analytics, and gold for Goals,
Library, Today, and Achievements. Home uses olive; other pages use warm blush.
Danger actions keep their red status colour.

| Token | Value | Meaning |
|---|---|---|
| `brand` | `#e5484d` | Primary actions, focus rings, active nav |
| `fitness` | `#f76b15` | Training. Orange, so it stays distinct from `brand` |
| `learning` | `#5b7cfa` | Learning, knowledge, analytics |
| `lifestyle` | `#3dbe72` | Nutrition, lifestyle |
| `goals` | `#a96bf0` | Goals, milestones |
| `discipline` | `#e0a93b` | Discipline, streaks, XP, achievements |
| `recovery` | `#38bec9` | Sleep, recovery, hydration |
| `success` / `warning` / `danger` / `info` | - | Semantic status only |

**Tailwind caveat:** class names are found by scanning source for literal strings,
so `text-${accent}` produces nothing. Accent classes are spelled out in the
`accentText` / `accentBg` / `accentStroke` maps in `frontend/src/navigation.ts` -
use those rather than building class names at runtime.

**Icons sit on no tile.** A section or stat icon is drawn in its accent colour
straight on the card, like the flame beside "Today's totals". It used to sit on
a tinted square, and a page of cards became a page of little boxes, each one
saying "icon here" louder than the title next to it. The colour was always what
carried the meaning. Solid marks are the exception: the app logo and the
assistant's sparkle are identities, not labels.

## Typography

The stack leads with the SF faces, so the app renders in Apple's own type on Apple
hardware. Everywhere else it falls back to Inter, self-hosted via
`@fontsource-variable/inter` (not a CDN - one less third-party dependency at page
load, and it keeps the AWS deploy self-contained). Inter shares SF's proportions
closely enough that the layout does not shift between them.

The scale is deliberately bimodal - headlines are big, tight and heavy, labels are
small and quiet, and almost nothing lives in the middle. Tracking goes *negative*
as size goes up; at display sizes, default letter spacing reads as loose.

| Token | Size | Tracking | Used for |
|---|---|---|---|
| `text-display` | 3.5rem | -0.03em | Hero headline |
| `text-metric-xl` | 3rem | -0.025em | Hero figures - XP, daily score |
| `text-metric` | 2.125rem | -0.022em | Dashboard metric cards |
| `text-heading` | 1.75rem | -0.02em | Page titles |
| `text-section` | 1.0625rem | -0.01em | Card and section headings |
| `text-label` | 0.8125rem | -0.005em | Body text, labels, table cells |
| `text-meta` | 0.75rem | - | Secondary metadata |
| `text-caption` | 0.6875rem | +0.06em | Uppercase column headers |

## Radii

| Token | Value | Used for |
|---|---|---|
| `radius-sm` | 8px | Inputs, small chips |
| `radius-md` | 12px | Buttons, list rows, inner panels |
| `radius-lg` | 18px | Cards |
| `radius-xl` | 24px | Modals, large panels |
| `radius-pill` | 980px | Badges, segmented controls, progress bars |

Buttons use 12px corners, a quiet surface highlight, and a small lift on mouse
hover. Primary actions use the page accent with dark text; secondary actions use
a quieter tint of the same colour. Focus and hover follow that palette too.
`data-page-theme` on the app shell supplies `--button-accent` for nested actions
and forms. Portaled book readers set their own theme, so a recipe opened from
Library still has Nutrition's colours.

Numbers use the `.tabular` class (tabular figures) anywhere they update in place,
so digits don't jitter as values change.

## Components

Primitives live in `frontend/src/components/ui/`, charts in
`frontend/src/components/charts/`, shell pieces in `frontend/src/components/layout/`.

| Component | Purpose |
|---|---|
| `Card` | The surface every panel is built on; optional header with icon/action |
| `MetricCard` | One big scannable figure, with optional period-over-period delta |
| `StatCard` | Compact icon + label + value, for dense rows |
| `ProgressCard` | "Protein 142 / 165 g" with a bar |
| `ProgressRing` | Circular progress, 0-100 |
| `AttributeBadge` | One RPG attribute as a ring |
| `ItemIcon` | Checklist / attribute glyph, accent-coloured, in a fixed-size box for alignment |
| `Button` | primary / secondary / ghost / danger, loading state, `iconPosition` |
| `Field` / `TextInput` / `Select` / `ChoiceGroup` | Labelled form controls, with hint and per-field error |
| `Badge` | Small status pill |
| `EmptyState` | Never show a blank card - say what's missing and offer the action |
| `Skeleton`, `SkeletonCard`, `SkeletonGrid` | Loading placeholders |
| `Modal` | Escape to close, scroll lock, `aria-modal`, focus on panel |
| `ConfirmationDialog` | Modal preset for destructive actions |
| `DataTable` | Typed columns, responsive column hiding, row highlighting |
| `QueryBoundary` | Loading / error / empty / retry around any query |
| `LockBadge` | A small lock on a past day that can be read but no longer edited; the reason is in the tooltip and accessible name |
| `SeeAllLink` | "See all", from a workspace's recent entries to its History list |
| `BookCover`, `BookPreview`, `PersonalBook` | The recipe, exercise and journal books and the weekly letter, as covers on a shelf and as a paged reader |
| `UserAvatar`, `ProfileIdentity` | The person's initials mark and the profile card's name, level and badges |
| `TiltSurface` | Pointer tilt for decorative cards; mouse only, off under reduced motion |
| `LifeIllustration`, `SectionIllustration` | The local SVG artwork in page heroes |
| `Reveal`, `RevealGroup`, `AnimatedNumber` | Motion wrappers, covered under Motion below |
| `AttributeRadar` | The attribute radar chart, with previous-period overlay |
| `CalendarHeatmap` | Adherence grid, one square per day. Plain CSS, not Recharts |
| `TrendChart` | Single-series trend over time. `null` gaps rather than plotting 0; dots on sparse series |
| `MiniBarChart` | Compact bars for per-day or per-week totals; drawn by `ChartCard` |

### QueryBoundary

Every data-backed section should render through it. It is how the "handle loading,
success, empty, error and retry" rule gets enforced structurally rather than
remembered per component:

```tsx
<QueryBoundary query={stats} isEmpty={(d) => d.total_days === 0} empty={<EmptyState .../>}>
  {(data) => <MetricCard label="Days logged" value={data.total_days} />}
</QueryBoundary>
```

### Charts

Recharts is roughly 300kB - more than the rest of the app put together. Import
charts from `components/charts` (the barrel), never from the implementation files
directly: the barrel wraps them in `React.lazy` + `Suspense` so Recharts loads as a
separate chunk only when a chart actually renders.

### Pulse's cards

Pulse answers in the chat, but anything it wants to change or show arrives as a
card in `frontend/src/components/assistant/`, built from the same tokens as the
pages. They sit indented under Pulse's avatar, on `surface-card` with a hairline
border, so a card reads as part of the conversation rather than a dialog over it.

| Component | Purpose |
|---|---|
| `ProposalCard` | Everything Pulse wants to write, once, with one Save. Deletions always wait here |
| `InputCard` | Answer a question by tapping instead of typing: meal, recipe, study plan and planning flows |
| `PhotoMealCard` | A plate read from a photo, to check before it is logged. Ingredients can be removed or added, the plate saved as one dish or as separate foods, and foods new to the app are marked as such |
| `ChartCard` | A chart Pulse attached to its reply, drawn from numbers the server computed. The caption is the server's own summary (range, days logged, what was left out), and doubles as the screen-reader text |
| `QuizCard` | A self-quiz, one question at a time, marked on each tap |
| `WorkoutRowsCard` | A training session with per-set numbers rather than one set of numbers for every exercise |
| `RecipeBookOffer` | After a dish from a photo is logged, offers to add it to the recipe book |
| `PulseNotesInbox` | Notes Pulse left on its own, at the top of the panel; the four most pressing live notes, and how many wait behind them |
| `ReplyFeedback` | Thumbs up or down, stored against the turn's trace |
| `ViaAssistant` | A quiet mark on a row entered or last changed through Pulse |

The same honesty rules as the pages apply: an empty range says "Nothing logged
in this range" rather than drawing zeros, and every change still has Undo.

## Patterns

Two layouts that came out of real crowding, worth copying when a page starts to
feel the same way.

### Category tiles that open one at a time (Nutrition inventory)

The inventory starts with about sixty staples, and listing them all at once
buried the few things anyone was looking for. `InventoryPanel` shows a short
tile per food category instead: the category's Lucide icon in its accent (no
circle behind it, as everywhere else), the name, a count, and the first few
items as a preview.

- **Tiles never move.** They sit in fixed rows, one, two or three across by
  width (`useColumns` matches the grid's breakpoints). An open category's items
  appear in a full-width panel directly under the row its tile is in, so where
  things land does not depend on which tile was opened.
- **One open at a time.** Opening a category closes the one that was open;
  tapping the open one closes it. Several open lists used to stack down the page.
- The open tile gets an accent outline, `aria-expanded`, and `aria-controls`
  pointing at its panel.
- While searching, the first category with a match opens and the others with
  matches stay as tiles. A Pulse link with `?highlight=pantry_items:N` opens
  that item's category.

### Quadrants (Analytics)

Analytics used to open with a box per metric - eleven boxes before the first
chart. It is now a two-column grid on large screens:

- **Left**, spanning both rows: "Your numbers", every metric as one row in a
  list (`StatList`) with its value, coverage and change against the previous
  period. A change only gets an arrow when there is a real comparison; no
  previous data says "no comparison", not 0%.
- **Right, top**: Adherence, the `CalendarHeatmap`. Tapping a day opens it in
  Today.
- **Right, bottom**: Attributes, the radar against the period start, with
  badges for what moved.
- **Below, full width**: the trend line for whichever metric was tapped in the
  list, with a picker in the card header.

Below `lg` the quadrants stack in that order. See
[ANALYTICS.md](../workspaces/ANALYTICS.md).

### Zones (Settings)

Settings was one long column of cards, and then two columns of groups. Both
put every control for everything on one page, which is a lot to scan to change
one thing. It is now a grid of **zones**: equal tiles, three to a row on a wide
screen, two on a tablet, one on a phone (`auto-rows-fr`, so every tile is the
same height).

| Zone | Inside |
|---|---|
| Targets and units | Targets, Units, Finish setting up (while unfinished) |
| Account and security | Time zone, Password, Leaderboard privacy |
| Apps and integrations | Connected apps |
| Pulse | Pulse notes, Memory |
| Your data | Download my data and Delete my account, the Excel export |
| Privacy and help | The promises in short, the privacy policy, Help and the tour |

A tile (`ZoneTile` in `components/settings/SettingsZone.tsx`) is one button:
an icon, the zone's name and purpose, then a few label/value lines showing where
things stand - calories and whether they are estimated, the time zone, whether
Claude is connected, how many kinds of note are on. Values that are defaults or
off are dimmed.

Opening a tile opens the zone (`ZonePanel`): a large dialog on a desktop and a
full-screen sheet on a phone, with the zone's cards laid out inside and a
footer of **Cancel** and **Save and close**. The open zone is in the address
(`/settings?zone=apps`), so Help links straight to it and Back closes it.

Saving is per zone, not per field. The preference editors (targets, units,
time zone, leaderboard privacy, Pulse notes) edit a draft and register it with
the zone through `useZoneDraft` (`components/settings/zoneDrafts.ts`). The
footer says how many sections have unsaved changes; Save and close saves them
all at once and closes only if every save succeeded; Cancel, the X, Escape and
the backdrop ask before discarding. One-off actions are not drafts and happen
when pressed: changing the password, connecting or disconnecting an app, Undo,
downloading or deleting your data. Each zone with such actions says so in its
footer. The dialog is named "Pulse settings" rather than "Pulse", because the
assistant's own panel is "Pulse".

Connected apps shows a card per app (Claude, ChatGPT). Not connected, it says
who can set it up and offers Connect, which opens a step-by-step guide in a
`Modal` (steps listed with the current one open, Back/Next, a step counter, and
the connector address with Copy). Connected, it shows a green badge, what the
app may do and Disconnect behind a `ConfirmationDialog`.

## Icons

**One source: Lucide** (`lucide-react`), everywhere - navigation, buttons, metric
labels, status, checklist items, achievements.

**The one exception: brand marks for connected apps.** "Connect Claude" next
to a generic plug does not say which app it means, so the Connected apps cards
show the Claude and OpenAI marks (`components/settings/BrandIcons.tsx`). The
paths are copied from simple-icons (CC0), not drawn, and simple-icons is not a
dependency. The marks are their owners' trademarks and are used only to
identify the integration. Nothing else gets a brand mark.

### Why the custom artwork was removed

The hand-drawn PNG set was near-black line art produced for a light ground. On a
black UI every one of them needed a pale disc behind it to be visible at all,
which meant a checklist rendered as a column of white circles punched through the
page. The disc was not a style choice; it was a workaround for art that did not
belong on this background.

It also could not take an accent colour, could not scale past its raster size, and
cost a request each. A line icon from the same family as the rest of the chrome
inherits `currentColor`, stays sharp at any size, and ships in a bundle already
loaded.

The PNG set, `static/images/icons/`, and the script that generated it were
removed with the classic dashboard, their last user.

### `ItemIcon` and inferred glyphs

Checklist items carry an icon key from the server's `ICON_KEYS`, a closed set of
ten. Most stock items carry `'default'`, which means *no opinion* rather than
*draw a placeholder* - and rendering all of them identically produced four
consecutive copies of the same glyph.

So `iconForItem(icon, name)` in `lib/itemIcons.ts` infers one from the question
text when the server has nothing to say ("plan tomorrow's tasks" -> clipboard,
"rate your day" -> star). An explicit server icon always wins: if someone chose
"chess" for their item, no heuristic should override it.

This lives in the UI rather than the database because paths are stored **per
user** - changing the stock definitions would reach new accounts only, and fixing
existing ones would mean a migration that rewrites people's own checklists.

## Accessibility

- Focus is always visible - a `brand` outline via `:focus-visible`, never removed.
- `prefers-reduced-motion` is honoured globally in `index.css`, and separately by
  the charts (`usePrefersReducedMotion`, since chart libraries animate in JS).
- The shell provides a skip link, landmark elements, and `aria-label`s on the nav.
- Progress bars and rings expose `role="progressbar"` / `role="img"` with values.

## Responsive

Not a shrunken desktop. The sidebar is replaced below `lg` by a thumb-reachable
bottom tab bar (four primary sections plus an overflow sheet), because logging data
from a phone is the most common real-world use.

## Motion

Animation lives in `frontend/src/lib/motion.ts` for the same reason colour lives in
`index.css`: ten workspaces built by hand would each invent their own idea of "fast".

| Primitive | Use |
|---|---|
| `rise` / `slideIn` / `scaleIn` | Entrance variants - fade with a small translation |
| `stagger(step, delay)` | Container variant; children inherit the sequence |
| `pageTransition` | Route changes, deliberately plainer than component motion |
| `spring.snappy` / `spring.soft` | Interactive feedback vs. larger surfaces |
| `EASE` / `ease-apple` | The one easing curve, shared by motion variants and CSS |
| `<Reveal>` / `<RevealGroup>` | What most pages actually use |
| `<AnimatedNumber>` | Counts a value up; drives a MotionValue, not React state |

One curve, `cubic-bezier(0.28, 0.11, 0.32, 1)`, exported as `EASE` from
`motion.ts` and as `--ease-apple` from `index.css` so a CSS transition and a motion
variant on the same element cannot disagree. It leaves immediately and settles
slowly, which is what makes these interfaces feel unhurried at durations this short.

The selected item in the sidebar is a single element that *travels* between rows
(`layoutId`), rather than a background that blinks on and off. It is four lines and
it is the most Apple-feeling detail in the shell.

Rules this encodes:

- **Interactions are short.** Keep transitions around 400ms or less. Decorative
  illustrations can settle more slowly, but must not delay an action or loop forever.
- **Entrances move a small distance.** Large translations read as decoration.
- **Springs for interaction, easing for state.** Overshoot feels physical under a
  cursor and wrong on a progress bar.
- **Nothing is load-bearing.** Under `prefers-reduced-motion` every variant collapses
  to a crossfade via `reducedVariants`, and the UI still makes sense. Content is never
  gated behind an animation that might not run.

### Why `m` and not `motion`

Components import `m.div`, never `motion.div`, and the root wraps the app in
`<LazyMotion features={loadDomAnimation} strict>`. The full motion build costs ~44kB
gzipped; this keeps the feature set in a chunk fetched after first paint. `strict`
makes an accidental `motion.*` import throw rather than quietly pulling the heavy
build back in.

Charts animate in JS rather than CSS, so they take `isAnimationActive` from
`usePrefersReducedMotion()` directly.

## Performance

Measured at the R10 pass, so these are numbers rather than intentions.

**Route-level code splitting.** Every page used to live in one chunk, which had
grown to **589kB** minified - opening the app downloaded the recipe builder, the
goal editor and the onboarding flow before it could render Home. Splitting the
routes took the initial chunk to **336kB** (172kB -> 105kB gzipped).

Home and Today stay eager. They are the daily loop and what the bookmark and the
mobile tab bar point at; splitting them would trade a smaller download for a
spinner on the screen people open every evening. One `Suspense` boundary wraps the
outlet rather than one per route, so the chrome stays put while a page chunk
arrives - a fallback that replaced the sidebar would read as a page load rather
than a navigation.

**Recharts stays lazy.** It is a 306kB chunk of its own and loads only when a
chart first renders, which is why charts are imported from `components/charts`
rather than from their implementation files.

**What LazyMotion does and does not buy.** `m` components carry no features, so
the feature set registers once in `main.tsx` instead of at every call site, and
`strict` makes an accidental `motion.*` import throw. It does *not* defer the
features past first paint, despite how the setup reads: `motion/react` is
statically imported by ~20 components, so the dynamic import cannot be split out,
and the features land in the eagerly-preloaded vendor chunk beside React.
Deferring them properly means importing `m` from `motion/react-m` everywhere -
a real option if the initial payload ever needs the ~30kB back.

## Accessibility audit

Run across every page as a DOM probe rather than by eye: interactive elements
without an accessible name, form controls without a label, images without `alt`,
and heading structure.

The one finding was **two `<h1>`s on every shell page** - `TopBar` headed the
greeting and `PageHeader` headed the page. The bar is chrome that persists across
every route, so it competes with the page's own title; it is a `<p>` now and the
page owns the h1.

## Personal cards and illustrated spaces

The profile has a personal card with the account name, level, and a few collected
badges. The same name appears in the desktop sidebar, top bar, and mobile menu.
Long names truncate in navigation and wrap on the profile card.

Achievements use bronze, silver, and gold seals with artwork for each shipped
milestone. Locked artwork is blurred, but its name, requirement, and progress stay
readable. Category and collection filters work together. Progress and unlocks
still come from the existing API.

The visual references are [imtausef's card](https://uiverse.io/imtausef/hungry-rattlesnake-3)
and [WattoRex's profile card](https://uiverse.io/WattoRex/odd-fish-37). The cards here
use our own markup, artwork, and styles. Home, Training, Nutrition, and Lifestyle
also have local SVG illustrations, so no image service or remote image requests
are needed.

`engagement.css` holds these treatments. Decorative motion settles within five
seconds. Pointer tilt only runs for a mouse, and reduced-motion settings disable
tilt and decorative animation. Information and actions remain visible without
hovering. The browser suite covers badge filters, profile links, narrow screens,
long names, empty and unavailable collections, and reduced motion with mocked API
responses.

## Layout traps worth knowing

**`min-width: auto`.** A grid or flex item refuses to shrink below its content by
default. A `Card` holding a `DataTable` therefore widened past the viewport and
scrolled the whole page sideways - the table's own `overflow-x-auto` never got a
chance to engage. This has now been the cause four separate times, so `min-w-0` is
baked into both `Card` and `Reveal` rather than remembered per call site.

`Reveal` needed it separately: it sits *between* a `Card` and the grid, so it is
the element that actually inherits `min-width: auto`, and `Card`'s own floor does
nothing from behind it.

`PageHeader` puts the illustration, title, and actions inside one tinted hero.
The action slot can shrink and wrap, including the rows passed into it. On phones
it sits below the title, inside the same border. Keep `min-width: 0` and
`max-width: 100%` on those rows; otherwise their buttons can escape the hero.

The illustrations are local SVGs in `LifeIllustration` and `SectionIllustration`.
Each section can choose its artwork without changing the shared layout. Buttons
use softly rounded corners, subtle highlights, and a visible keyboard focus ring.
Touch targets grow to 44px on small screens. Decorative motion respects reduced
motion. Nutrition totals sit directly in the left half of the book workspace,
without an extra card border. Mobile sign-out is in **More → Sign out**.

Nutrition's **Scan a label** action stays visible while AI availability loads or
fails. It opens the scanner when available, or explains the issue with a retry
and a manual food-entry option instead of silently hiding the feature.

`tests/heroes-ui.mjs` checks hero containment at 320, 390, 768, and 1440px,
borderless nutrition totals, reduced motion, and mobile sign-out with mocked
responses (including a failed request and retry).

Any *other* row that is a grid item and holds fixed-width controls needs the same
floor; the Training routine rows are the current example.

**Probing for it.** Compare `document.documentElement.scrollWidth` against
`clientWidth` at 390px. Equal means no horizontal scroll. The same check can be
run with browser developer tools when reviewing a workspace.

## Home

Home opens on the day itself: "Today", the date as the page title, whether you
have checked in, and the check-in and weekly-story buttons. It has no box, like
every other page title. Below that is a 2x2 grid:

- **Your progress** (top left): the level and XP bar, then current streak,
  longest streak and days logged.
- **Your story so far** (top right): the exercise book, recipe book, journal
  and weekly letter, lined up so each one overlaps the right side of the one
  before it. The first starts pulled out. Pointing at another (or tabbing to it)
  slides it out to show its whole cover. The books after it shift right, and the
  row recentres so nothing leaves the card. A click opens the same reader as the
  Library. On touch screens there is no hover, so the first tap pulls a book out
  and the second opens it.
- **Character sheet** (bottom left) and **Daily score** (bottom right).

`BookFan` computes the positions rather than leaving them to flex, because each
book moves by a different amount depending on which one is revealed. CSS has no
way to say "everything after the hovered sibling".

## Email

Email follows the app's tokens, written out inline because mail clients ignore
style sheets. The card, line, ink, brand red and category accents are the ones
here. Icons are the same Lucide icons, drawn as PNGs in their accent colours.
The weekly letter uses the Feed's newspaper paper and ink. The components, the
image allowlist and the catalogue are in
[EMAIL.md](../operations/EMAIL.md#how-it-looks).
