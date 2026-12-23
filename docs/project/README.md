# Project

The other folders describe how Neural Log works. This one describes how it got
here and where it is going: what shipped in each release, why, and what comes
next. Read it when you need the history behind a decision, or before cutting a
release.

| Document | What it holds |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | Every release, newest first, with what changed and why. Development phases before v1.0.0 are kept as they happened. |
| [ROADMAP.md](ROADMAP.md) | The build phases (R1 to R10, then Ship), the releases since, and what is next |
| [REFACTOR_REPORT.md](REFACTOR_REPORT.md) | The December 2026 cleanup that retired the classic dashboard, with measurements |

## How a release works

A release is a named, tagged point in `main` that someone can point at and
say "that is what is running". Deploys happen far more often than releases:
every merge to `main` goes to production, while a version number only changes
when a coherent set of changes is ready to be described as one.

```mermaid
flowchart LR
    subgraph Branch["Feature branch"]
        Work["Changes + tests"]
        Notes["CHANGELOG.md<br/>## Unreleased"]
    end

    subgraph PR["Pull request"]
        CI["CI<br/>[.github/workflows/ci.yml]<br/>backend, frontend, migrations, hygiene"]
    end

    subgraph Main["main"]
        Image["Container image<br/>ghcr.io, tagged latest + commit SHA"]
        Deploy["Deploy to Lightsail<br/>verify the running commit"]
    end

    subgraph Release["Cutting a release"]
        Version["[VERSION] bumped<br/>Unreleased becomes vX.Y.Z"]
        Tag["git tag vX.Y.Z<br/>+ GitHub release"]
    end

    Work --> Notes --> CI
    CI -- "merge" --> Image --> Deploy
    Main -. "when a set of changes is ready" .-> Version --> Tag
```

The pieces:

- **`VERSION`** at the repository root holds the release number, currently
  `2.3.0`. `app.py` reads it at startup and reports it from `/healthz` along
  with the commit the image was built from, so a running instance can always say
  which release and which build it is.
- **`CHANGELOG.md`** collects changes under an `## Unreleased` heading as they
  merge. Cutting a release renames that heading to the version and a one-line
  title, and adds a short paragraph on what the release is about.
- **Tags and GitHub releases.** Each release is tagged `vX.Y.Z` on `main` and
  published as a GitHub release, titled like the changelog heading.
- **Merging to `main` deploys.** CI builds and tests the container image, then
  the deploy job pulls that exact image on the Lightsail instance, restarts it,
  and checks that the commit now serving is the one it just built. See
  [CI.md](../operations/CI.md) and [DEPLOYMENT.md](../operations/DEPLOYMENT.md).

Version numbers follow the usual meaning. A minor version adds without taking
away. A major version changes a contract people rely on: v2.0.0 was major
because the assistant went from proposing changes for you to save to making
them at once with Undo.

## Release history

```mermaid
timeline
    title Neural Log releases
    section Built on localhost
        Phases 1-2 and R1-R10 : Foundation, gamification, redesign, ten workspaces, polish
    section Live
        2026-09-17 : v1.0.0 : First production release on Lightsail
        2026-09-20 : v1.1.0 : The assistant, which proposes and never writes : Backups that leave the instance
        2026-12-15 : v1.2.0 : The weekly letter and books : 7-day edit lock
        2026-12-16 : v2.0.0 : Pulse, the agentic assistant : Changes land at once, with Undo
                   : v2.1.0 : Study plans and a new Learning page : Goals, tasks, habits and routines with Pulse
        2026-12-17 : v2.2.0 : Security review and penetration test : Classic dashboard retired : Phone fixes
        2026-12-18 : v2.3.0 : Pulse memory and notes : Trend answers with charts : Inventory, dishes and plate photos
                   : v2.3.1 : Inventory tiles : Analytics quadrants : Docs by area
                   : v2.3.2 : Check-ins save again
                   : v2.4.0 : Neural Log in Claude and ChatGPT over MCP
        2026-12-20 : v2.5.0 : Settings in zones : Your data and leaving : Hands-on tour : Sunday 8 AM letter
        2026-12-21 : v2.6.0 : Email through SES : Request access : Forgot password : Letter by email
        2026-12-21 : v2.7.0 : Admin center on its own host : One trusted device : TOTP : Zones
        2026-12-21 : v2.8.0 : Admin branding : Devices zone
        2026-12-22 : v2.8.1 : Pulse notes expire
        2026-12-22 : v2.9.0 : Emails redesigned : Letter as a newspaper : Edition links
        2026-12-22 : v2.9.1 : Pulse dates fixed : Trusted email providers
    section Next
        In progress : UI improvements : More pages, fewer boxes
```

Dates are the dates of the release tags. The full story of each is in the
[CHANGELOG](CHANGELOG.md), and what comes next is in the
[ROADMAP](ROADMAP.md#next).

## Related

- [Architecture](../architecture/ARCHITECTURE.md) - how the system is built
- [Security](../security/README.md) - the security architecture
- [Pulse roadmap](../pulse/PULSE_ROADMAP.md) - the plan behind v2.3.0
