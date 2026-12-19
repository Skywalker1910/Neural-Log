# Neural Log documentation

The docs are grouped by area so that each question has one place to look. Every folder opens with a README that explains how that part of the system is built, with diagrams, and links to the detailed documents inside it.

Start with the [main README](../README.md) for what Neural Log is and the high-level architecture. Then go to the folder for the part you care about.

| Folder | Start here | Documents |
|---|---|---|
| Architecture | [architecture/README.md](architecture/README.md) | [Architecture](architecture/ARCHITECTURE.md), [Data model](architecture/DATA-MODEL.md), [Design system](architecture/DESIGN-SYSTEM.md) |
| Pulse | [pulse/README.md](pulse/README.md) | [Assistant](pulse/ASSISTANT.md), [Notes](pulse/PULSE_NOTES.md), [Connected apps (MCP)](pulse/MCP.md), [Roadmap](pulse/PULSE_ROADMAP.md) |
| Workspaces | [workspaces/README.md](workspaces/README.md) | [Training](workspaces/TRAINING.md), [Nutrition](workspaces/NUTRITION.md), [Learning](workspaces/LEARNING.md), [Habits and goals](workspaces/HABITS.md), [Analytics](workspaces/ANALYTICS.md), [History and locks](workspaces/HISTORY-AND-LOCKS.md), [Books and feed](workspaces/BOOKS-AND-FEED.md), [Onboarding](workspaces/ONBOARDING.md) |
| Progression | [progression/README.md](progression/README.md) | [Scoring](progression/SCORING.md), [XP](progression/XP.md), [Gamification](progression/GAMIFICATION.md) |
| Operations | [operations/README.md](operations/README.md) | [Deployment](operations/DEPLOYMENT.md), [AWS Lightsail](operations/AWS-LIGHTSAIL.md), [CI](operations/CI.md), [Backups](operations/BACKUPS.md), [Benchmarking](operations/BENCHMARKING.md) |
| Security | [security/README.md](security/README.md) | [Security](security/SECURITY.md), [December 2026 review](security/SECURITY_REVIEW.md) |
| Project | [project/README.md](project/README.md) | [Roadmap](project/ROADMAP.md), [Changelog](project/CHANGELOG.md), [Refactor report](project/REFACTOR_REPORT.md) |

Older SQL migrations mention documents by their pre-2026-12 paths (for example `docs/SCORING.md`). Migrations are never edited once shipped, so those comments keep the old paths; the files themselves are in the folders above.
