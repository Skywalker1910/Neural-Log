<img src="frontend/public/logo-192.png" alt="Neural Log logo" width="72" />

# Neural Log

A personal activity tracker for training, nutrition, learning, habits and long-term progress. Neural Log combines structured daily logs with an RPG-style attribute system, an auditable XP ledger, analytics across every workspace, and Pulse, an AI assistant that can log, plan and explain from your own data.

Live at [neurallog.adityamore.dev](https://neurallog.adityamore.dev). Current release: **v2.8.1** ([changelog](docs/project/CHANGELOG.md)).

## Motivation

I built Neural Log to keep workouts, meals, study sessions and daily habits in one place. The goal is to see whether I am becoming more consistent over time, with enough detail to understand what is changing.

The scoring system follows that goal. Logged sets, study time, sleep and completed habits are evidence of progress. Mood and self-ratings stay useful context without becoming points to optimise. A day that was not logged is a gap, never a zero.

## What it does

- **Pulse, the AI assistant.** Logs meals, sleep, workouts and study from a sentence, a few taps or a photo of your plate. It remembers what you tell it, leaves short notes when something needs attention, answers questions about your trends with charts, and plans study, goals and habits. Every change is a proposal you confirm, lands on its page, and can be undone.
- **Connected apps.** The same tools work from Claude and ChatGPT over MCP. An app connects only after you sign in to Neural Log and press Allow, can be limited to reading, and every change it makes can be undone.
- **Daily tracking.** A shared check-in, personal questions, schedules, completion history and streaks.
- **Training.** Exercise library, routines, set logging, records and volume trends.
- **Nutrition.** Today's meals, an inventory of what you keep at home (starter staples plus your own items, grouped in category tiles), dishes built from it, a label scanner, a recipe book, and plate photos logged as one dish.
- **Lifestyle.** Sleep, hydration, steps, mood and energy.
- **Learning and goals.** Study areas, timed sessions, week-by-week study plans, goals with milestones, tasks, habits and routines.
- **Progression.** Eight attributes, XP with a full ledger, levels and achievements.
- **Analytics.** Every number for a period in one list, adherence and attribute movement beside it, and a trend line for whichever number you pick.
- **History.** Every log, searchable and sortable, editable for seven days and then locked so scores stay honest.
- **Weekly feed and personal library.** Private, newsletter-style weekly reviews, and recipe, exercise and journal books with illustrated covers and page-turning readers.
- **Export.** Everything you have logged, as an Excel workbook.

## System architecture

One Flask application serves the React single-page app and its JSON API from the same origin. SQLite is the single source of truth. Each workspace is a Flask blueprint, and they share the authentication, the 7-day edit lock, and score recomputation. Pulse is a package of its own. It calls the OpenAI Responses API through its own tool loop, but every write it makes goes through the same proposal, apply and undo path as the rest of the app. In production, Docker Compose runs Gunicorn behind Caddy on a single AWS Lightsail instance. The database lives on a mounted volume outside the container, and two background threads (the weekly reviews and Pulse notes) share the work through leases in SQLite.

```mermaid
flowchart TD

subgraph group_edge["Edge"]
  node_caddy["Caddy, TLS<br/>[Caddyfile]"]
  node_gunicorn["Gunicorn workers<br/>[gunicorn.conf.py]"]
end

subgraph group_experience["User experience"]
  node_spa["React workspaces<br/>[App.tsx]"]
  node_api_client["API client<br/>[client.ts]"]
  node_assistant_ui["Pulse panel<br/>[AssistantPanel.tsx]"]
end

subgraph group_tracking["Workspaces"]
  node_daily_api["Daily check-in, auth, XP<br/>[app.py]"]
  node_training_api["Training<br/>[training_api.py]"]
  node_nutrition_api["Nutrition and lifestyle<br/>[nutrition_api.py]"]
  node_pantry["Inventory<br/>[pantry.py]"]
  node_learning_api["Learning<br/>[learning_api.py]"]
  node_habits_goals["Habits and goals<br/>[habits_api.py, goals_api.py]"]
end

subgraph group_assistant["Pulse"]
  node_assistant_api["Assistant API<br/>[assistant_api.py]"]
  node_router["Model router<br/>[router.py]"]
  node_agent["Agent loop<br/>[agent.py]"]
  node_tools["Tools, proposals, undo<br/>[tools.py, store.py]"]
  node_memory["Memory<br/>[memory.py]"]
  node_photo["Plate photos<br/>[meal_photo.py]"]
  node_notes["Notes scheduler<br/>[proactive.py]"]
end

subgraph group_progress["Progress and review"]
  node_scoring["Attribute scoring<br/>[scoring/]"]
  node_analytics["Analytics<br/>[analytics_api.py]"]
  node_history["History and locks<br/>[history_api.py, locks.py]"]
  node_weekly["Weekly reviews<br/>[weekly_reviews.py]"]
end

node_sqlite[("SQLite<br/>[migrations/]")]
node_user(("You"))
node_ai(("OpenAI API"))

node_user -->|"uses"| node_spa
node_spa -->|"HTTPS"| node_caddy
node_caddy --> node_gunicorn
node_spa -.->|"loads and saves"| node_api_client
node_spa --> node_assistant_ui
node_gunicorn -->|"routes"| node_daily_api
node_gunicorn -->|"routes"| node_training_api
node_gunicorn -->|"routes"| node_nutrition_api
node_gunicorn -->|"routes"| node_learning_api
node_gunicorn -->|"routes"| node_habits_goals
node_gunicorn -->|"routes"| node_analytics
node_gunicorn -->|"routes"| node_history
node_nutrition_api --> node_pantry
node_assistant_ui -.->|"streams"| node_assistant_api
node_assistant_api --> node_router
node_router --> node_agent
node_agent -.->|"model calls"| node_ai
node_agent -->|"uses"| node_tools
node_agent -->|"recalls"| node_memory
node_assistant_api --> node_photo
node_photo -.->|"vision call"| node_ai
node_tools -->|"same rules as the pages"| node_nutrition_api
node_tools --> node_training_api
node_tools --> node_habits_goals
node_notes -.->|"daily brief"| node_ai
node_daily_api -->|"recompute"| node_scoring
node_nutrition_api -->|"recompute"| node_scoring
node_training_api -->|"recompute"| node_scoring
node_weekly -.->|"weekly review"| node_ai
node_daily_api -->|"reads and writes"| node_sqlite
node_scoring --> node_sqlite
node_tools --> node_sqlite
node_notes --> node_sqlite
node_weekly --> node_sqlite

classDef toneBlue fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#172554
classDef toneAmber fill:#fef3c7,stroke:#d97706,stroke-width:1.5px,color:#78350f
classDef toneMint fill:#dcfce7,stroke:#16a34a,stroke-width:1.5px,color:#14532d
classDef toneRose fill:#ffe4e6,stroke:#e11d48,stroke-width:1.5px,color:#881337
classDef toneIndigo fill:#e0e7ff,stroke:#4f46e5,stroke-width:1.5px,color:#312e81
class node_spa,node_api_client,node_assistant_ui toneBlue
class node_daily_api,node_training_api,node_nutrition_api,node_pantry,node_learning_api,node_habits_goals toneAmber
class node_assistant_api,node_router,node_agent,node_tools,node_memory,node_photo,node_notes toneMint
class node_scoring,node_analytics,node_history,node_weekly toneRose
class node_caddy,node_gunicorn,node_sqlite,node_user,node_ai toneIndigo
```

Each area has its own architecture write-up with more detailed diagrams. See [Documentation](#documentation).

## Design

A few decisions shape everything else:

- **Honest numbers.** Averages are reported with the days they cover. Unlogged days are gaps, not zeros. Logs lock after seven days so scores cannot be rewritten later.
- **The assistant proposes; you decide.** Pulse never writes on its own. Every change is a proposal you can edit before saving, is checked again on the server, and can be undone. Nutrition always comes from the food library or your own foods, never from a number the model made up.
- **Cheap where it can be.** A router sends simple turns to a small model, the prompt prefix is kept stable so it caches, and a tapped meal is logged with no model call at all. Each account has a spending cap.
- **One small box.** One instance, one SQLite file and one container image keep it cheap and simple to run, back up and reason about. The benchmarks say how far that goes.
- **One design language.** True black, Apple-style typography and spacing, Lucide icons only, and a layout that works at phone width first.

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | React 19, Vite, TypeScript, Tailwind CSS, TanStack Query, Recharts, Motion |
| Backend | Python, Flask blueprints, Gunicorn |
| Data | SQLite with numbered SQL migrations and FTS5 search |
| AI | OpenAI Responses API with a custom tool loop and model router, vision for plate photos, Web Push for notes |
| Infrastructure | Docker Compose, Caddy, AWS Lightsail, GitHub Actions, GitHub Container Registry |

## Documentation

The documentation is grouped by area. Each folder opens with a README that explains that area's architecture, with diagrams.

| Folder | What it covers |
|---|---|
| [docs/architecture](docs/architecture/README.md) | The whole system in detail, the data model and the design system |
| [docs/pulse](docs/pulse/README.md) | Pulse: the agent loop, tools, proposals and undo, memory, notes, plate photos, costs |
| [docs/workspaces](docs/workspaces/README.md) | Training, nutrition, learning, habits and goals, analytics, history, books and the feed, onboarding |
| [docs/progression](docs/progression/README.md) | Attribute scoring, the XP ledger, levels and achievements |
| [docs/operations](docs/operations/README.md) | Deployment on Lightsail, CI/CD, backups and capacity |
| [docs/security](docs/security/README.md) | The security model and the December 2026 review |
| [docs/project](docs/project/README.md) | Roadmap, changelog and release history |

## License

MIT License. A personal project; feel free to use and adapt it for your own tracking.
