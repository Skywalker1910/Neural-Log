# Operations

How Neural Log runs in production: where it lives, how a change gets there, what
keeps the data safe, and how far the box stretches before it bends.

## Motivation

Neural Log is one Flask app, one SQLite file and a handful of people. The
production setup is shaped to match: one small always-on instance, two
containers, and a pipeline that only ever ships an image that already passed its
tests. Every piece below exists because the simpler version of it failed, or
would have failed quietly. The reasoning behind the hosting choice itself lives
in [DEPLOYMENT.md](DEPLOYMENT.md); this page is the map of what is actually
running.

| Document | What it covers |
|---|---|
| [DEPLOYMENT.md](DEPLOYMENT.md) | Why Lightsail and SQLite, what it costs, and the alternatives that were rejected |
| [AWS-LIGHTSAIL.md](AWS-LIGHTSAIL.md) | The production runbook: building the instance, configuring it, redeploying, rolling back |
| [CI.md](CI.md) | Every CI job, branch protection on `main`, and why each rule is there |
| [EMAIL.md](EMAIL.md) | Who sends what, the outbox and sender thread, the Amazon SES setup, and the settings |
| [BACKUPS.md](BACKUPS.md) | The nightly verified backup, write-only S3 credentials, the drill and a real restore |
| [BENCHMARKING.md](BENCHMARKING.md) | Measured capacity on a production replica, and what breaks first |

## Deployment topology

```mermaid
flowchart LR
    user["Browser or installed PWA"]

    subgraph gh["GitHub"]
        ci["CI workflow<br/>[.github/workflows/ci.yml]"]
        ghcr["Container registry<br/>[ghcr.io/skywalker1910/neural-log:sha-...]"]
    end

    subgraph ls["AWS Lightsail instance, 1 GB, Ubuntu 24.04 [/srv/neurallog]"]
        subgraph compose["Docker Compose [docker-compose.yml]"]
            caddy["caddy:2-alpine<br/>TLS, HSTS, proxy headers<br/>[Caddyfile]"]
            app["app: Gunicorn, 2 workers x 4 threads<br/>[Dockerfile, gunicorn.conf.py]"]
            certs[("caddy_data / caddy_config<br/>named volumes")]
        end
        env["Production settings<br/>[/srv/neurallog/.env]"]
        data[("SQLite, WAL mode<br/>[./data/neural_log.db mounted at /data]")]
        timer["Nightly backup<br/>[deploy/neurallog-backup.timer]"]
    end

    s3[("Private S3 bucket<br/>[db/ prefix]")]
    openai["OpenAI API<br/>(Pulse, meal photos)"]

    user -- "HTTPS 443, HTTP 80 redirects" --> caddy
    caddy -- "HTTP over the compose network, app:8000" --> app
    caddy --- certs
    app --- data
    env -.-> app
    app -- "outbound only" --> openai
    ci -- "push on main" --> ghcr
    ghcr -- "docker compose pull app" --> app
    timer -- "scripts/backup.sh" --> data
    timer -- "PutObject only" --> s3
```

### The instance

One Amazon Lightsail instance: Ubuntu 24.04 LTS, x86_64, the 1 GB plan with a
static public IPv4, in `us-east-1`. Inbound TCP 80 and 443 are open to the world
(80 for the HTTPS redirect and for Let's Encrypt renewals), UDP 443 optionally
for HTTP/3, and SSH only from the owner. Port 8000 is never opened. The runbook
also turns on Lightsail's automatic disk snapshots, a second layer under the
SQLite backups. The exact settings,
domain and paths are in [AWS-LIGHTSAIL.md](AWS-LIGHTSAIL.md).

Everything the instance needs lives in `/srv/neurallog`: `docker-compose.yml`,
`Caddyfile`, `.env` (mode 0600), `scripts/`, and the `data/` directory.

### The two containers

**`caddy`** (`caddy:2-alpine`) is the only container with published ports: 80,
443 and 443/udp. It obtains and renews the Let's Encrypt certificate on its own,
compresses responses, adds HSTS, `X-Frame-Options: DENY`, `nosniff`, a referrer
policy and a permissions policy, and forwards `X-Forwarded-For` and
`X-Forwarded-Proto` so the app's `ProxyFix` sees the real client and scheme.
Its certificates live in the `caddy_data` and `caddy_config` named volumes;
losing them means re-issuing, which Let's Encrypt rate-limits. Caddy waits for
the app's health check to pass before it starts (`depends_on: service_healthy`).

**`app`** runs the image from ghcr.io. It has no `ports:` at all, only
`expose: 8000`, so it is reachable from Caddy over the compose network and from
nowhere else. Inside it:

- **Gunicorn** with `gunicorn.conf.py`: 2 `gthread` workers with 4 threads each
  (`WEB_CONCURRENCY`, `WEB_THREADS`), `preload_app` so migrations run once in
  the master rather than racing in each worker, a 30-second timeout, and
  workers recycled every 1,000 requests with 100 of jitter.
- **A non-root user**, UID 10001, which cannot write to the application code.
- **The built SPA**, copied from the Node build stage into `frontend/dist` and
  served by Flask. Node itself never reaches the runtime image.
- **A health check**: `curl -fsS http://127.0.0.1:8000/healthz` every 30
  seconds, defined in both the Dockerfile and the compose file.

Both containers restart `unless-stopped`, and both cap their JSON logs at three
10 MB files so a chatty week cannot fill the disk.

### The database lives outside the container

The only stateful thing in the stack is `/srv/neurallog/data`, bind-mounted into
the app at `/data`, with `DATABASE=/data/neural_log.db`. The image declares
`/data` as a volume and never contains a database. Everything else can be
destroyed and pulled again from the registry; this directory is the app. It is
owned by `10001:10001` to match the container user, and it also holds
`backup-status.json`, which the backup writes and **Admin → System status**
reads.

SQLite runs in WAL mode with a busy timeout, and `init_db()` applies any pending
migrations when the app boots. That is why the migration ledger is a CI job of
its own (see [CI.md](CI.md)).

### Background work in the workers

There is no cron inside the container and no queue. Instead `post_fork` in
`gunicorn.conf.py` starts two daemon threads in every worker:

| Thread | Module | What it does |
|---|---|---|
| Weekly reviews | `weekly_reviews.py` | Writes each active account's weekly letter on Sunday at 8 AM in that account's time zone, with catch-up after downtime and spaced retries per account (state in `weekly_review_accounts`, summary in `weekly_review_runs`) |
| Pulse notes | `assistant/proactive.py` | Each minute, works out which notes are due in each person's account time zone and writes them; optionally sends them as Web Push |

The threads start in `post_fork` rather than at import because, with
`preload_app`, a thread started in the master does not survive the fork. Both
threads wake once a minute in every worker, so something has to stop them doing
the same work twice: a lease row in the `job_leases` table. The worker that wins
the lease does the work and renews it as it goes; if it dies (and Gunicorn
recycles workers on purpose) the lease expires and another worker takes over.
`NEURAL_LOG_WEEKLY_REVIEWS=0` and `NEURAL_LOG_PULSE_NOTES=0` switch each one off.

### `/healthz`

`GET /healthz` is unauthenticated and deliberately touches the database: it reads
the `schema_migrations` table, so a process that is running but cannot read its
data answers 503 rather than 200. A healthy answer carries the release and the
exact build:

```json
{"status": "ok", "version": "2.3.0", "commit": "<full git sha>"}
```

`version` comes from the `VERSION` file. `commit` is `NEURAL_LOG_COMMIT`, baked
into the image from the `GIT_SHA` build argument that CI sets. The deploy job
compares that commit with the one it just built, which is what turns "something
is answering" into "the thing we shipped is answering".

## Configuration

Production settings live in `/srv/neurallog/.env`, mode 0600, never in the
repository. The template is [`deploy/lightsail.env.example`](../../deploy/lightsail.env.example);
[AWS-LIGHTSAIL.md](AWS-LIGHTSAIL.md) shows how to generate the secrets on the
instance without printing them. Variables are named here; values are not.

| Group | Variables | Notes |
|---|---|---|
| Deployment | `NEURAL_LOG_ENV`, `DATABASE`, `PORT`, `FLASK_DEBUG` | Also pinned by `docker-compose.yml`, which overrides `.env` for these |
| Secrets and access | `SECRET_KEY`, `REGISTRATION_MODE`, `REGISTRATION_CODE`, `NEURAL_LOG_ADMIN_KEY` | Production refuses to boot without `SECRET_KEY`; see [SECURITY.md](../security/SECURITY.md) |
| TLS | `NEURAL_LOG_DOMAIN`, `NEURAL_LOG_ACME_EMAIL` | Read by Caddy; Compose refuses to start without them |
| Image | `NEURAL_LOG_IMAGE` | Rewritten by every deploy to the exact `sha-` tag, so a bare `docker compose up -d` stays on it |
| Gunicorn | `WEB_CONCURRENCY`, `WEB_THREADS`, `LOG_LEVEL` | Defaults 2, 4 and `info` |
| Pulse models | `OPENAI_API_KEY`, `OPENAI_CHAT_MODEL`, `OPENAI_EXTRACTION_MODEL`, `OPENAI_VISION_MODEL`, `PULSE_MODEL_LUNA`, `PULSE_MODEL_TERRA`, `PULSE_MODEL_SOL` | `OPENAI_VISION_MODEL` (meal photos) falls back to the chat model; the `PULSE_MODEL_*` tiers fall back to the extraction and chat models |
| Pulse budgets | `ASSISTANT_MONTHLY_BUDGET_USD`, `ASSISTANT_DAILY_BUDGET_USD` | Per-person spending caps |
| Web Push (optional) | `PULSE_VAPID_PUBLIC_KEY`, `PULSE_VAPID_PRIVATE_KEY`, `PULSE_VAPID_SUBJECT` | Generated on the instance by `scripts/generate_vapid_keys.py`; without them notes stay in the app |
| Background jobs | `NEURAL_LOG_PULSE_NOTES`, `NEURAL_LOG_WEEKLY_REVIEWS` | Default on; `0` turns a scheduler off |

`NEURAL_LOG_COMMIT` is not configured by anyone: the image sets it at build time.

The backup has its own settings in `/etc/neurallog-backup.env` (root-owned, mode
0600), kept apart from the app's `.env` on purpose: `NEURAL_LOG_BACKUP_BUCKET`
or `NEURAL_LOG_BACKUP_LOCAL_ONLY`, `AWS_DEFAULT_REGION` and the write-only AWS
access key pair. See [BACKUPS.md](BACKUPS.md).

## From pull request to production

```mermaid
flowchart TD
    pr["Pull request into main"]

    subgraph checks["CI checks, in parallel [.github/workflows/ci.yml]"]
        be["Backend tests<br/>[pytest, tests/conftest.py]"]
        fe["Frontend checks<br/>[typecheck, lint, vitest, build, Playwright]"]
        mig["Migration ledger<br/>[scripts/check_migrations.py]"]
        hyg["Repository hygiene<br/>[scripts/check_repo_hygiene.py]"]
    end

    imgpr["Container image, build only<br/>[Dockerfile]"]
    merge["Merge to main<br/>branch protection, linear history"]
    rerun["Same four checks on the push to main"]
    img["Container image, build and push<br/>[ghcr.io/...:sha-commit and :latest]"]

    subgraph deploy["Deploy to Lightsail, environment: production"]
        ssh["SSH with LIGHTSAIL_SSH_KEY<br/>pinned LIGHTSAIL_KNOWN_HOSTS"]
        pin["Record NEURAL_LOG_IMAGE in .env<br/>[/srv/neurallog/.env]"]
        up["docker compose pull app<br/>docker compose up -d --wait"]
    end

    health{"GET /healthz<br/>commit equals GITHUB_SHA?"}
    live["Serving the new build"]
    fail["Job fails; previous image tag<br/>available for rollback"]

    pr --> be & fe & mig & hyg
    be & fe & mig & hyg --> imgpr
    imgpr --> merge
    merge --> rerun --> img
    img --> ssh --> pin --> up --> health
    health -- "yes" --> live
    health -- "no, after 5 tries" --> fail
```

The workflow, [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), runs
on every pull request into `main` and again on every push to `main`. Six jobs:

| Job | Runs on | What it does |
|---|---|---|
| **Backend tests** | PR and push | `python -m pytest -q` on Python 3.13, against an isolated temp database |
| **Frontend checks** | PR and push | `npm ci`, typecheck, lint, `vitest` unit tests, production build, then Playwright interaction tests against `vite preview` |
| **Migration ledger** | PR and push | `scripts/check_migrations.py`: every migration applies to an empty database, applies twice safely, and matches the ledger |
| **Repository hygiene** | PR and push | `scripts/check_repo_hygiene.py`: no databases, env files, credentials or personal data tracked in a public repository |
| **Container image** | PR (build only) and push (build and publish) | Waits for all four checks, builds the two-stage Dockerfile with `GIT_SHA`, and on `main` pushes `sha-<full commit>` and `latest` to ghcr.io, using the GitHub Actions layer cache |
| **Deploy to Lightsail** | Push to `main` only | Waits for the image, then deploys it (below) |

**The image is built once, in CI.** The instance never runs `npm` or `pip`; a
redeploy is a download. That matters on a 1 GB box, where a frontend build is a
coin flip against the OOM killer. The Dockerfile's first stage (`node:22-alpine`)
builds the SPA; the second (`python:3.13-slim`) carries only Python, the built
files, `sqlite3` for backups and `curl` for the health check.

**The deploy job** runs in the `production` GitHub environment, serialized by a
concurrency group that never cancels a deploy in progress. It loads the SSH key
and the pinned host key from environment secrets (`LIGHTSAIL_HOST`,
`LIGHTSAIL_USER`, `LIGHTSAIL_SSH_KEY`, `LIGHTSAIL_KNOWN_HOSTS`), then on the
instance:

1. replaces the `NEURAL_LOG_IMAGE` line in `/srv/neurallog/.env` with the exact
   `sha-` tag, so any later `docker compose up` stays on this build instead of
   falling back to a stale cached `:latest`;
2. runs `docker compose pull app` and `docker compose up -d --wait
   --wait-timeout 120`, which recreates the app and waits for its health check.

Then, from the runner, it fetches the public `/healthz` up to five times and
fails unless the reported `commit` equals the commit it built. Only the image
moves: changes to `scripts/` or the systemd units do not reach the instance
through CI (see [BACKUPS.md](BACKUPS.md), step 3).

[CI.md](CI.md) has the reasoning behind each job and the branch protection rules.

## Backups and restore

```mermaid
flowchart LR
    subgraph instance["Lightsail instance [/srv/neurallog]"]
        timer["Timer, 03:00 UTC daily<br/>[deploy/neurallog-backup.timer]"]
        svc["Oneshot service<br/>[deploy/neurallog-backup.service]"]
        cfg["Bucket and write-only keys<br/>[/etc/neurallog-backup.env]"]
        backup["Snapshot, verify, compress<br/>[scripts/backup.sh]"]
        db[("Live database<br/>[data/neural_log.db]")]
        local[("14 local copies<br/>[backups/]")]
        status["Outcome for the admin center<br/>[data/backup-status.json]"]
        drill["Rehearsal in a scratch container<br/>[scripts/drill.sh]"]
        restore["Stop app, move current aside,<br/>put backup in place, restart<br/>[scripts/restore.sh]"]
    end

    s3[("Private, versioned S3 bucket<br/>[db/YYYY/MM/*.db.gz]")]
    admin["Admin, System status"]
    human["Owner's own AWS credentials"]

    timer --> svc
    cfg -.-> svc
    svc --> backup
    db -- "sqlite3 .backup" --> backup
    backup --> local
    backup -- "PutObject only" --> s3
    backup --> status --> admin
    local --> drill
    local --> restore
    human -- "read access" --> s3
    s3 -.-> restore
    restore --> db
```

`neurallog-backup.timer` fires daily at 03:00 UTC (with up to five minutes of
random delay, and `Persistent=true` so a missed run happens at the next boot).
It starts `neurallog-backup.service`, a oneshot that runs `scripts/backup.sh`
from `/srv/neurallog` with `NEURAL_LOG_KEEP_LOCAL=14` and reads the rest of its
settings from `/etc/neurallog-backup.env`.

Each run snapshots the live database with `sqlite3 .backup` (never `cp`), checks
`PRAGMA integrity_check`, counts users and logged days, compresses, keeps the
newest 14 locally, uploads to S3 under `db/`, and writes `backup-status.json`
whether it succeeded or failed. The script refuses to run without either a bucket
or an explicit local-only setting, so a lost config file fails loudly rather than
quietly downgrading to on-instance copies.

The instance's AWS key can only `PutObject` under `db/`. It cannot list, read or
delete, so whoever compromises the instance cannot destroy the history, and S3
versioning keeps even an overwritten object. The cost is that a restore from S3
uses a person's own credentials, deliberately.

- **`scripts/drill.sh`** unpacks the newest backup, boots a real container
  against it on a loopback port, checks health, the sign-in page and row counts,
  and tears it all down. It touches nothing live.
- **`scripts/restore.sh`** verifies the archive first, then stops the app, moves
  the current database aside with a timestamp (never deleting it), puts the
  backup in place with the right ownership, and starts the app again.

[BACKUPS.md](BACKUPS.md) has the S3 setup, the IAM policy and the full procedure.

## Capacity

Measured in December 2026 on a replica with production's image, Gunicorn
settings and Caddy in front, capped at 800 MB and 2 CPUs. A level fits when 95%
of requests finish within one second. Full method and tables in
[BENCHMARKING.md](BENCHMARKING.md).

| Workload | Clients that fit | Peak throughput |
|---|---|---|
| Logins only | 10 | 20 req/s |
| Reads only | 75 | 243 req/s |
| Writes only | 10 | 33 req/s |
| Realistic mix (80% read, 20% write) | 20 | 89 req/s |

- **CPU runs out first.** No `database is locked` errors at any load, and the app
  peaked around 330 MB.
- **The leaderboard is the scaling limit**, not SQLite: it does work per visible
  account. Every other page is indexed by user and unaffected by account count.
  A December 2026 change made it roughly ten times cheaper; it still scans every
  account.
- **Storage** runs about 1.6 MB per heavy user, so the 40 GB disk holds thousands
  of accounts before the nightly snapshot and 14 local copies get tight.
- **The replica's CPUs are faster than Lightsail's burstable vCPUs**, so treat
  these as upper bounds. The numbers were taken on v1.1.0, before v2.x's
  once-a-minute background threads; their cost under load is unmeasured.

## Related

- [Architecture overview](../architecture/README.md) - how the application itself is built
- [SECURITY.md](../security/SECURITY.md) - what had to be true before the app was public
- [PULSE_NOTES.md](../pulse/PULSE_NOTES.md) - proactive notes and Web Push
- [CHANGELOG.md](../project/CHANGELOG.md) - what each release changed
