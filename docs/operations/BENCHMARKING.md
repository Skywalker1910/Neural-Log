# Benchmarking

Neural Log runs on one 1 GB Lightsail instance with one SQLite file. That is the
right size for a handful of friends, and until December 2026 nobody had measured
how far beyond a handful it goes. "SQLite does not scale" and "it will be fine"
are both guesses. This page replaces them with numbers.

It answers four questions:

1. How many people can use the app **at the same moment** before it slows down?
2. How many can **write** at once before SQLite's single writer becomes the limit?
3. How many **registered accounts** can the database hold before pages slow down?
4. What breaks first, and what would fixing it look like?

The short answer: on today's hardware the app handles about **20 nonstop
clients on a realistic mix** of reads and writes, or **75 on reads alone**,
within a one-second budget. CPU runs out long before memory or SQLite locking.
The first thing to break as the user base grows is the **leaderboard**, not
the database.

## Headline numbers

Measured 2026-12-14 against the image production was running (commit
`909970d`, v1.1.0) with 10 registered accounts. Production is now v2.3.0 and
these runs have not been repeated since. The main difference in the request
path is the leaderboard change described below; v2.x also added two background
threads per worker (weekly reviews and Pulse notes, see
[README.md](README.md#background-work-in-the-workers)), which wake once a
minute. Their cost under load has not been measured. A level "fits" when 95% of
requests finish within **1 second** and under 1% fail.

| Workload | Clients that fit | Peak throughput | Where it gives out |
|---|---|---|---|
| Logins only | 10 | 20 req/s | password hashing saturates both CPUs |
| Reads only (page loads) | 75 | 243 req/s | CPU; p95 passes 1 s at 100 |
| Writes only | 10 | 33 req/s | CPU; XP and badge rebuild on every save |
| Realistic mix (80% read, 20% write) | 20 | 89 req/s | CPU; p95 passes 1 s at 35 |

Things that did **not** happen at any load:

- No `database is locked` errors. WAL mode plus a 5-second busy timeout
  absorbed every write collision, even with 75 clients writing to the same 10
  accounts' same day.
- No memory pressure. The app peaked at about 330 MB of its 800 MB.
- No crashes. Every failure was a 502 from one cause, covered
  [below](#the-502s-worker-recycling).

## What a "client" is, and what that means in people

Each benchmark client sends requests **back to back, with no pause**. A real
person opens a page (a burst of three or four requests), reads it, types,
thinks, and opens another. So one benchmark client is worth many people.

A rough conversion: if an active person averages one request every 10 seconds,
the mixed workload's ~68 req/s within budget is about **680 people active at
the same moment**. Daily users can be far more than that, since few are on at
once.

That figure rests on two things worth saying out loud. The think time is an
assumption, not a measurement. And the replica's CPUs are faster than
Lightsail's (see [caveats](#caveats)). Treat it as an upper bound until a short
live run calibrates it.

**"Logged in at the same time" has no limit of its own.** A session is a signed
cookie, not a row or a server-side object. Ten thousand people can hold a valid
session at no cost. What is limited is requests in flight, and that is what the
tables measure.

## How it was measured

### The replica

```
   benchmark client                      the replica (Docker)
 ┌────────────────────┐   HTTPS   ┌─────────────────┐  HTTP  ┌──────────────────────────┐
 │ scripts/benchmark  │──────────▶│ Caddy 2         │───────▶│ app: gunicorn 2 x 4 gthread│
 │ python:3.13-slim   │           │ tls internal    │        │ 800 MB, 2 CPUs             │
 │ (own container)    │           │ same headers as │        │ SQLite WAL on a named      │
 └────────────────────┘           │ production      │        │ volume (Linux disk)        │
                                  └─────────────────┘        └──────────────────────────┘
```

- **The same image.** Pulled from ghcr at production's commit, not rebuilt
  locally. What was measured is the artefact that serves real users.
- **The same shape.** Caddy in front with production's proxy headers.
  Gunicorn with production's `gunicorn.conf.py`: 2 workers × 4 threads,
  `preload_app`, `max_requests=1000`.
- **The same limits.** The app container is capped at 800 MB and 2 CPUs. The
  real instance has 1 GB and 2 vCPUs, and the OS and Caddy need some of that
  1 GB.
- **HTTPS, because it has to be.** In production mode the session cookie is
  `Secure`, so it is never sent over plain HTTP and no login would stick.
  Caddy issues itself a certificate and the client runs with `--insecure`.

Three things that looked harmless and were not:

| Shortcut | What it did to the numbers |
|---|---|
| Flask's dev server on Windows instead of gunicorn | Connection resets under load that production never sees. Discarded. |
| SQLite on a Windows bind mount | p50 of 87 ms with 2 clients. Moved to a named volume. |
| Benchmark client on the Windows host | About 75 ms of port forwarding added to every request (141 ms → 11 ms p50 once moved into the Docker network). |

### The data

The 10 accounts are the synthetic cohort from
`scripts/synthetic_accounts.py --start 2026-05-01 --end 2026-12-10`. Each
has 224 days of workouts, meals, sleep, lifestyle, study and check-ins, with
XP, streaks and badges paid through the app's own code. They are realistic
heavy users: 188–208 logged days, about 1,200 food entries each.

For the registered-account runs, `benchmark.py scale` cloned those accounts'
rows up to 1,000 and 10,000 accounts. All clones were **visible on the
leaderboard**, which is the worst case. Real synthetic accounts are hidden from
it.

### The workloads

| Scenario | What each client does |
|---|---|
| `login` | logs in, discards the session, logs in again |
| `read` | logs in once, then loads pages weighted by how often they are opened: Home and Today most, then nutrition, training, learning, goals, both leaderboards, XP summary, stats |
| `write` | logs a meal, saves lifestyle numbers (steps, water, mood), or saves the day's check-in, chosen at random |
| `mixed` | `read`, with 20% of requests swapped for a `write` |

Each level ran for 15 seconds with a 3-second cooldown. The ramp stopped once
5% of requests failed or p95 passed four times the budget. 4xx responses are
counted separately from failures: a 4xx means the benchmark sent something
wrong, not that the server is struggling. None appeared in the final runs.

## Results by workload

All at 10 registered accounts. Latency is in milliseconds. A level marked
**fits** is within the 1-second p95 budget.

### Logins

| Clients | req/s | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|
| 1 | 11.4 | 82 | 91 | 96 | 0 |
| 5 | 19.9 | 222 | 292 | 299 | 0 |
| **10 (fits)** | **20.1** | 334 | 520 | 682 | 0 |
| 20 | 15.3 | 802 | 1,510 | 1,689 | 0 |
| 35 | 15.4 | 1,387 | 1,881 | 1,914 | 0 |
| 50 | 15.6 | 1,798 | 2,405 | 2,583 | 0 |
| 75 | 16.2 | 2,267 | 4,199 | 4,497 | 0 |

Throughput flattens at about 20 logins/s from 5 clients on. A password check
is deliberately slow (werkzeug's default hash), so login is the most CPU-hungry
request in the app. This is the right trade. The only way it bites is a crowd
all signing in at the same moment, and then they wait a second or two rather
than fail.

### Reads

| Clients | req/s | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|
| 1 | 144.9 | 6.5 | 9.6 | 11.6 | 0 |
| 5 | 243.2 | 18 | 37 | 52 | 0 |
| 10 | 197.3 | 46 | 88 | 98 | 0 |
| 20 | 177.2 | 101 | 172 | 197 | 0 |
| 35 | 169.5 | 174 | 280 | 582 | 0.04% (one 502) |
| 50 | 143.6 | 280 | 393 | 1,293 | 0 |
| **75 (fits)** | **125.6** | 424 | 793 | 2,009 | 0 |
| 100 | 121.9 | 504 | 1,176 | 3,420 | 0 |
| 150 | 87.8 | 714 | 5,006 | 7,132 | 0 |

One client sees single-digit milliseconds. Peak throughput comes at 5 clients.
After that, extra clients only queue, and throughput falls slowly as CPU
contention grows.

Slowest reads at 10 clients (p50 / p95 ms): gamification summary 66 / 100,
training 53 / 92, home 49 / 87. Every read endpoint is within a factor of two of
the others, so there is no single slow page at this size.

### Writes

| Clients | req/s | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|
| 1 | 16.1 | 57 | 93 | 125 | 0.83% (two 502s) |
| 5 | 32.7 | 132 | 286 | 459 | 0 |
| **10 (fits)** | **28.7** | 258 | 831 | 1,752 | 0 |
| 20 | 27.7 | 579 | 1,192 | 1,749 | 0 |
| 35 | 22.5 | 1,160 | 2,492 | 2,830 | 0 |
| 50 | 18.0 | 2,032 | 3,882 | 4,013 | 0.3% (one 502) |
| 75 | 20.4 | 2,616 | 4,141 | 4,476 | 0 |

At 10 clients (p50 / p95 ms): check-in save 320 / 972, meal entry 243 / 813,
lifestyle save 241 / 730.

Writes cost 5–10× a read, and not because of SQLite locking. Every save
rebuilds that day's attribute scores and XP, and re-evaluates achievements, so
the page shows the new numbers straight away. That is CPU work in Python. The
writes also landed on only 10 accounts, all on the same day: far more
contention than real users spread across many accounts would create.

### Realistic mix

| Clients | req/s | p50 | p95 | p99 | Errors |
|---|---|---|---|---|---|
| 1 | 49.5 | 8 | 67 | 100 | 0 |
| 5 | 89.3 | 20 | 226 | 392 | 0 |
| 10 | 51.5 | 100 | 601 | 820 | 0 |
| **20 (fits)** | **68.1** | 198 | 724 | 985 | 0 |
| 35 | 69.2 | 375 | 1,023 | 1,287 | 0 |
| 50 | 53.7 | 739 | 1,636 | 1,898 | 0 |
| 75 | 59.6 | 845 | 1,907 | 3,427 | 0.1% (one 502) |
| 100 | 47.1 | 1,367 | 3,099 | 3,994 | 0 |
| 150 | 39.7 | 1,776 | 7,066 | 8,081 | 0 |

The writes set the pace. At 10 clients the three writes are the three slowest
calls (407–462 ms p50), and reads queue behind them for CPU. Reads are 44–108 ms
p50 here, against 38–66 ms in the read-only run.

## Results by registered accounts

This is where the real limit is. Same replica, same 10 logged-in accounts,
with the rest of the database grown by cloning.

| Registered accounts | Database size | Leaderboard p50, 1 client | Leaderboard p50, 10 clients | Other reads p50, 1 client |
|---|---|---|---|---|
| 10 | 16 MB | 6 ms | 38 ms | 6–9 ms |
| 1,000 | 1.6 GB | 883 ms | 17,000 ms | 6–13 ms |
| 10,000 | 15.9 GB | 8,560–9,270 ms | not reached | 5–9 ms |

Every other page is **unaffected** by the number of accounts. Their queries are
indexed by user, so one more account adds nothing to another account's page.

The leaderboard is the exception, and it fails hard. Its p95 sets the whole
read workload's capacity: at 1,000 accounts the read scenario fits only 1
client (9 req/s, p95 898 ms), and at 10 clients p95 is 17 seconds. At 10,000
accounts a single request takes 9 seconds and the ramp stopped at level 1.

### Why the leaderboard is O(accounts × history)

`GET /api/leaderboard/<scope>` in `app.py`:

1. sums every visible account's XP (fine, one indexed query), then
2. for **each** account on the board, calls `calculate_current_streak()`.
   That reads every check-in date the account has ever logged and walks them in
   Python. Then
3. it returns the **whole** board, with no limit.

At 1,000 accounts with about 200 check-ins each, that is roughly 200,000 rows
read and parsed for one page view. With 10 clients those requests pile up on
two CPUs, which is how one 0.9-second request becomes a 17-second wait.

**Since December 2026** the streak walk stops at the first missed day, so an
account costs one row per day of its *current* streak rather than one per
check-in ever, and a covering index answers the XP sums. In-process on a
1,000-account database (`scripts/measure_queries.py`) that took the leaderboard
from about 1.6 s to 0.16 s. It is still one query per account and still returns
the whole board; see [REFACTOR_REPORT.md](../project/REFACTOR_REPORT.md). The load-test
figures above predate the change and have not been re-run.

### Storage

About **1.6 MB per account** with seven months of complete daily logging:
food entries dominate at about 6 a day. Most real accounts log less, so this is
a heavy-user figure.

| Accounts (heavy users) | Database | Disk headroom on 40 GB |
|---|---|---|
| 100 | ~160 MB | plenty |
| 1,000 | ~1.6 GB | plenty |
| 10,000 | ~16 GB | tight: a nightly `.backup` needs another copy's worth, and 14 compressed local backups are kept |

## The 502s: worker recycling

Every failure in every run was a 502 from Caddy: 5 in about 35,000 requests.
They trace to gunicorn's `max_requests = 1000`. Each worker is restarted after
about 1,000 requests to stop slow leaks. During the run the app log showed 36
`Autorestarting worker` lines and Caddy logged 4 `connection reset by peer`.
A connection that Caddy is reusing just as its worker exits is reset, and Caddy
cannot safely retry a request that was already sent.

At today's traffic a worker restarts a few times a day, so a real user would
almost never hit this. Under sustained load it is a steady trickle.

## Caveats

- **Faster CPUs than production.** The replica's 2 CPUs are slices of a modern
  desktop processor. Lightsail's 2 vCPUs are slower, and burstable: they run
  flat out only while CPU credits last. Production will saturate sooner, and a
  long load test drains the credits real users rely on. The numbers here are an
  upper bound.
- **No internet in the path.** Client and server shared a machine. Real users
  add network latency, but that does not use server capacity, so throughput
  limits hold while each person's latency rises.
- **Ten accounts, one day.** Writes concentrated on 10 accounts' same day is
  worse for contention than real use. Reads of 10 accounts' data are
  friendlier to caches than many accounts.
- **Zero think time.** See [above](#what-a-client-is-and-what-that-means-in-people).
  The people estimate depends on an assumed pace.

## What to do about it

| Finding | Severity now | Fix | Status |
|---|---|---|---|
| Leaderboard is O(accounts × history) | none at today's size; bites in the low hundreds of visible accounts | store each user's current streak (updated when a check-in is saved) instead of recomputing it per row; page the board (top N plus the viewer's own rank) | partly done: streaks stop at the first gap and XP sums are index-only (about 10x); storing streaks and paging remain open |
| 502s from worker recycling | rare at current traffic | have Caddy close idle upstream connections before gunicorn's keep-alive does, or raise `max_requests` (`max_requests_jitter = 100` is already set, so the two workers do not restart together) | open |
| Writes are CPU-heavy | fine for tens of concurrent writers | only if needed: move achievement evaluation off the request path | not needed |
| Login throughput ~20/s | fine; deliberately slow hashing | none | by design |
| Storage ~1.6 MB per heavy account | fine to thousands | watch disk once real accounts reach the thousands | watch |

## Reproducing it

Everything needed is in `deploy/bench/` and `scripts/benchmark.py`. The tool
uses only the Python standard library.

```sh
# 1. A database with the synthetic cohort (any path outside production)
python scripts/synthetic_accounts.py --database .ops/bench/neural_log.db \
    --batch may2026 --start 2026-05-01 --end 2026-12-10 \
    --manifest .ops/bench/accounts.json --apply

# 2. The replica: production's image, 800 MB, 2 CPUs, Caddy with TLS
cp deploy/bench/bench.env.example deploy/bench/bench.env   # then set SECRET_KEY
BENCH_IMAGE=ghcr.io/skywalker1910/neural-log:sha-<commit> \
    sh deploy/bench/seed.sh .ops/bench/neural_log.db

# 3. Ramp, from inside the Docker network
sh deploy/bench/run.sh load --base-url https://caddy --insecure \
    --i-understand-this-is-live --manifest .ops/bench/accounts.json \
    --scenario all --levels 1,5,10,20,35,50,75,100,150 --duration 15 \
    --out .ops/bench/results.json

# 4. More registered accounts, then repeat step 3 with --scenario read
sh deploy/bench/scale.sh 1000 test_user_

# 5. Clean up (the 10,000-account volume is ~16 GB)
(cd deploy/bench && docker compose down -v)
```

`--i-understand-this-is-live` is needed in step 3 only because `https://caddy`
is not `localhost`. The guard exists for the real site.

**On Windows with Norton or similar antivirus:** HTTPS interception makes
`pip` inside `docker build` fail certificate checks, which is one more reason
to pull the CI-built image instead of building one.

### Against production

Possible, and the only way to get the true Lightsail numbers, but it slows the
site for real people while it runs and spends CPU credits. Keep it short, read
only, at a quiet hour, and well below the replica's limits:

```sh
python scripts/benchmark.py load --base-url https://neurallog.adityamore.dev \
    --i-understand-this-is-live --manifest synthetic-may2026.json \
    --scenario read --levels 1,5,10,20 --duration 10
```

The manifest with the synthetic accounts' passwords lives on the instance at
`/data/synthetic-may2026.json`, mode 0600. Copy it off deliberately, and
delete the local copy afterwards.

## Related

- [README.md](README.md) — how production runs, including a capacity summary
- [DEPLOYMENT.md](DEPLOYMENT.md) — why one small instance and SQLite
- [REFACTOR_REPORT.md](../project/REFACTOR_REPORT.md) — the leaderboard and query changes since these runs
