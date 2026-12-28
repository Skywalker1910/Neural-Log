# Deploy to AWS Lightsail

This procedure uses one Ubuntu 24.04 LTS x86_64 instance, Docker Compose,
Caddy HTTPS, and SQLite on a persistent host directory. The production settings
template is `deploy/lightsail.env.example`. For how the pieces fit together, with
diagrams, start at [README.md](README.md).

Steps 1 to 6 below are how the instance was first built, kept so it can be built
again. Day to day, nothing here is run by hand: merging to `main` deploys (see
[Push-to-deploy](#push-to-deploy)).

## Current deployment

First deployed 2026-09-17; current release v2.3.0.

| Setting | Value |
|---|---|
| Domain | `neurallog.adityamore.dev` |
| Static IPv4 | `3.221.56.117` |
| Region and OS | `us-east-1`, Ubuntu 24.04, x86_64 |
| Application directory | `/srv/neurallog` |
| Image | `ghcr.io/skywalker1910/neural-log:sha-<commit>`, pinned in `.env` as `NEURAL_LOG_IMAGE` by each deploy |
| Deploys | Push-to-deploy from `main` via the CI `deploy` job |
| Initial image (historical) | `neural-log:initial-20260917`, built on the instance from `44c938b` |
| Persistent database | `/srv/neurallog/data/neural_log.db` |
| Production configuration | `/srv/neurallog/.env`, mode 0600 |
| Backup timer | `neurallog-backup.timer`, daily at 03:00 UTC plus up to 5 minutes |
| Backup retention | 14 local compressed snapshots in `/srv/neurallog/backups`, plus S3 when configured |
| Background jobs | Weekly reviews and Pulse notes, threads in each Gunicorn worker (see [README.md](README.md#background-work-in-the-workers)) |

The image was built on the instance for the initial deployment only, with 2 GB
of swap configured; every release since has been pulled from ghcr.io. Existing accounts and history were imported using SQLite's
backup API. The health and login endpoints work over HTTPS from the instance,
and a backup was decompressed and checked in a separate temporary directory.
Public HTTPS health verification returns HTTP 200, and TCP 80 redirects to it
with a 308. Both 80 and 443 must stay open: 80 for the redirect and for
Let's Encrypt's HTTP-01 challenge at renewal, 443 for everything else.

Backups have their own write-up: **[BACKUPS.md](BACKUPS.md)** covers what runs,
how to send snapshots off the instance to S3 with write-only credentials, and the
restore drill. Read that rather than improvising from here.

The short version of the state to check: **Admin -> System status** shows the age
of the last backup and whether it left the instance. Amber ("on this instance
only") means the S3 setup in BACKUPS.md has not been done, and losing the
instance would lose both the database and every snapshot of it.

Changes to `scripts/` or the systemd units do **not** reach the instance through
CI. The deploy job pulls the container image and restarts Compose, and nothing
else; see step 3 of [BACKUPS.md](BACKUPS.md) for pulling those files down onto
the box, which the public repository makes a `curl` rather than an `scp`.

Operational commands on the instance:

```bash
cd /srv/neurallog
sudo docker compose ps
sudo docker compose logs --tail 50 app caddy
sudo systemctl list-timers neurallog-backup.timer
sudo journalctl -u neurallog-backup.service --no-pager -n 30
sudo ./scripts/drill.sh          # rehearse a restore; touches nothing live
curl -s https://neurallog.adityamore.dev/healthz   # which release and which build is serving
```

`docker compose up -d` on the instance is safe: the deploy records the image tag
it pushed in `.env`, so a bare `up` recreates the container on the same image.

It was not always safe. The tag used to be passed inline for the length of the
deploy command only, so a later `up` fell back to `:latest` - and `up` does not
pull, so it used whatever stale `:latest` was cached on the box. Editing `.env`
and restarting silently rolled production back several weeks, and the health
check passed throughout because it only asked whether something was answering.
It now compares the live commit against the one CI built.

For a restore, stop the app and preserve its current database before replacing
it. The restored database must belong to UID/GID `10001:10001`, with a writable
parent directory, before restarting the app. The initial source snapshot is
preserved at `/srv/neurallog/backups/initial-20260917.db`.

## 1. Prepare the release

The Dockerfile, Compose file, Caddyfile, Gunicorn configuration, and image CI job
must be included in the release. A checkout of an older `main` without these
files cannot use this procedure. Keep a record of the deployed commit.

Once these changes are merged into `main`, the Container image CI job publishes
`ghcr.io/skywalker1910/neural-log:sha-<full-commit-sha>`. Wait for all jobs to pass.
Set the GHCR package visibility to public if anonymous pulls are intended;
repository visibility does not automatically make a new package public.
For a private package, authenticate on the instance using `docker login ghcr.io`
with a token limited to reading the package.

An initial deployment can also transfer an image without publishing it, by
building it on a workstation with Docker and copying it to the instance. This
is how the very first release went out; it is not used now:

```powershell
docker build --platform linux/amd64 -t neural-log:initial .
docker save --output "$env:TEMP/neural-log-initial.tar" neural-log:initial
scp -i <ssh-key-path> "$env:TEMP/neural-log-initial.tar" ubuntu@<static-ip>:/tmp/
```

On the instance, run `sudo docker load --input /tmp/neural-log-initial.tar` and
set `NEURAL_LOG_IMAGE=neural-log:initial`. Skip `docker compose pull app` for this
route. This image contains the local working tree, including uncommitted code.

## 2. Create the host and DNS record

In the Lightsail console, select the intended region, Linux/Unix, OS only,
Ubuntu 24.04 LTS, and the **1 GB public IPv4 plan**. The
[published bundle price](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html)
is $7/month before snapshots, S3 charges, taxes, or eligible credits.

Name the instance `neural-log`. Attach a
[static IPv4 address](https://docs.aws.amazon.com/lightsail/latest/userguide/lightsail-create-static-ip.html).
Allow inbound TCP 80 and 443 publicly, and SSH 22 only from your own IP or
Lightsail browser SSH. UDP 443 is optional for HTTP/3. Keep port 8000 closed.
Review IPv6 firewall rules separately if IPv6 is enabled.

At your DNS provider, create an A record for `neurallog.adityamore.dev` pointing
to that static address. Use DNS-only mode initially if the provider offers a
proxy. Do not add an AAAA record unless IPv6 routing and firewall rules are ready.

Enable Lightsail automatic snapshots (production: daily at 07:00 UTC, seven
kept) and a billing budget notification. Snapshots are billed by stored GB and
complement the SQLite backups below; the deploy job prunes old images so they
stay small.

## 3. Install dependencies and copy deployment files

Connect as `ubuntu` using Lightsail browser SSH or your SSH key. Install Docker
Engine and the Compose plugin using
[Docker's official Ubuntu repository instructions](https://docs.docker.com/engine/install/ubuntu/#install-using-the-apt-repository).
Then run:

```bash
sudo apt-get update
sudo apt-get install -y sqlite3 python3 unzip
sudo systemctl enable --now docker
sudo install -d -o ubuntu -g ubuntu -m 0750 /srv/neurallog
sudo install -d -o 10001 -g 10001 -m 0750 /srv/neurallog/data
```

From the repository on your workstation, copy the files from the same release
as the image. Replace the SSH key path and static IP:

```powershell
scp -i <ssh-key-path> docker-compose.yml Caddyfile ubuntu@<static-ip>:/srv/neurallog/
scp -i <ssh-key-path> deploy/lightsail.env.example ubuntu@<static-ip>:/srv/neurallog/.env
scp -i <ssh-key-path> -r scripts ubuntu@<static-ip>:/srv/neurallog/
```

Copy the example `.env` only for the initial setup. Future releases must preserve
the instance's secrets and database.

```bash
cd /srv/neurallog
chmod 600 .env
chmod +x scripts/*.sh
```

Line endings used to need fixing by hand at this point: a Windows checkout
produces CRLF, and a script whose shebang reads `#!/usr/bin/env bash` followed by
a carriage return fails with "bad interpreter", naming a file that is plainly
right there. `.gitattributes` now pins LF on the scripts, the Dockerfile, the
Caddyfile and the unit files, so a fresh checkout copies correctly.

An **existing** checkout keeps whatever it already had. Re-normalize one with
`git rm --cached -r . && git reset --hard`, and confirm with
`file scripts/backup.sh`.

## 4. Configure production

Generate secrets on the instance without printing them:

```bash
cd /srv/neurallog
python3 - <<'PY'
from pathlib import Path
import secrets

config_path = Path('.env')
config_lines = config_path.read_text().splitlines()
for setting in ('SECRET_KEY', 'REGISTRATION_CODE'):
    config_lines = [
        f'{setting}={secrets.token_urlsafe(48)}' if line == f'{setting}=' else line
        for line in config_lines
    ]
config_path.write_text('\n'.join(config_lines) + '\n')
config_path.chmod(0o600)
PY
nano .env
```

Set `NEURAL_LOG_ADMIN_KEY`, `NEURAL_LOG_ACME_EMAIL`, the domain, and the exact
image tag. Keep `REGISTRATION_MODE=invite`, or use `closed` if importing
existing accounts and no new accounts are needed. Keep the secret key and the
admin key stable across redeploys: the first keeps sessions valid, the second
is what the admins' TOTP secrets are encrypted under. Admins are created after
the first start, from a shell; see
[the admin center's setup](../admin/ADMIN-CENTER.md#getting-in-the-first-time).

### Pulse settings

Pulse needs `OPENAI_API_KEY`. The model tiers are `OPENAI_CHAT_MODEL` and
`OPENAI_EXTRACTION_MODEL`, with optional overrides `PULSE_MODEL_LUNA`,
`PULSE_MODEL_TERRA` and `PULSE_MODEL_SOL`; meal photos use
`OPENAI_VISION_MODEL`, which falls back to the chat model when unset.
`ASSISTANT_MONTHLY_BUDGET_USD` and `ASSISTANT_DAILY_BUDGET_USD` cap spending
per person. The weekly-review and Pulse-note schedulers are on by default;
`NEURAL_LOG_WEEKLY_REVIEWS=0` or `NEURAL_LOG_PULSE_NOTES=0` in `.env` turns one
off. The full list is in [README.md](README.md#configuration).

### Optional: Pulse notes on phones (Web Push)

Pulse notes show in the app without any of this. To also send them to phones,
the app needs a VAPID key pair in `.env`: `PULSE_VAPID_PUBLIC_KEY`,
`PULSE_VAPID_PRIVATE_KEY` and `PULSE_VAPID_SUBJECT` (a `mailto:` or `https://`
contact for the push services). Generate them once, on the instance, straight
into `.env`; the script never prints the private key:

```bash
cd /srv/neurallog
docker compose run --rm --no-deps --user root -v "$PWD:/out" app \
  python scripts/generate_vapid_keys.py /out/.env --subject mailto:you@example.com
docker compose up -d app
```

Keep the keys stable: replacing them invalidates every device's subscription
(people would have to turn push on again), which is why the script refuses to
overwrite existing keys without `--force`. Without the keys, Settings says push
is not set up and everything else works. See [PULSE_NOTES.md](../pulse/PULSE_NOTES.md).

## 5. Bring existing data, or start empty

To carry accounts and history over from an existing database, create a
consistent snapshot of it with SQLite's backup API. Do not copy a database file
while it is being written to. Wherever the source database lives:

```bash
sqlite3 neural_log.db ".backup neural-log-upload.db"
scp -i <ssh-key-path> neural-log-upload.db ubuntu@<static-ip>:/tmp/
```

On the instance, **before starting the app for the first time**:

```bash
cd /srv/neurallog
test ! -e data/neural_log.db && sudo install -o 10001 -g 10001 -m 0600 /tmp/neural-log-upload.db data/neural_log.db
sudo sqlite3 data/neural_log.db 'PRAGMA integrity_check;'
```

The result must be `ok`. If the database already exists, stop and use a planned
restore instead of overwriting it. For a fresh installation, skip the snapshot
and upload; startup creates and migrates the database automatically.

## 6. Start and verify

```bash
cd /srv/neurallog
sudo docker compose config --quiet
sudo docker compose pull
sudo docker compose up -d --wait --wait-timeout 120
sudo docker compose ps
sudo docker compose logs --tail 50 app caddy
curl --fail https://neurallog.adityamore.dev/healthz
```

For a transferred local image, replace `docker compose pull` with
`docker compose pull caddy`. The health response must be
`{"status": "ok", "version": "...", "commit": "..."}`; `commit` is the build's
git SHA, or `unknown` for an image built without `GIT_SHA`.
Check sign-in, saving a log, refreshing to confirm persistence, and signing out.
With a fresh database, register the configured admin username using the invite
code from `.env`. Caddy needs working DNS and inbound ports 80/443 to obtain TLS.

## 7. Backups and subsequent releases

Backups are a systemd timer, not a cron job. Copy
`deploy/neurallog-backup.service` and `deploy/neurallog-backup.timer` into
`/etc/systemd/system/`, write `/etc/neurallog-backup.env`, and enable the timer.
[BACKUPS.md](BACKUPS.md) has every step, including the S3 bucket and the
write-only IAM user; follow it rather than improvising. Then run
`sudo ./scripts/drill.sh` once to prove a backup restores.

Subsequent releases go out through [push-to-deploy](#push-to-deploy). A manual
redeploy or rollback is the same thing the deploy job does: take a backup
(`sudo systemctl start neurallog-backup.service`), set
`NEURAL_LOG_IMAGE` in `.env` to the wanted `sha-<full-commit-sha>` tag, then
`sudo docker compose pull app` and
`sudo docker compose up -d --wait --wait-timeout 120`. Preserve `data/`, `.env`,
and the Caddy certificate volumes. Rolling back the image does not roll back
the schema: migrations only move forward, so keep the pre-deploy database
snapshot and restore it if an older image cannot run on the newer schema.

## Push-to-deploy

The `main` push workflow runs backend tests, frontend checks, the migration
ledger and repository hygiene, then builds and publishes the image, then
deploys. The deploy job connects to Lightsail over SSH, writes the exact
`sha-<full-commit-sha>` tag into `.env` as `NEURAL_LOG_IMAGE`, runs
`docker compose pull app` and `docker compose up -d --wait --wait-timeout 120`,
and then fetches `https://neurallog.adityamore.dev/healthz` (up to five tries)
and fails unless its `commit` equals the commit CI built. See
[CI.md](CI.md) for the jobs and [README.md](README.md) for the diagram.

Create a GitHub environment named `production` and add these environment secrets:

| Secret | Value |
|---|---|
| `LIGHTSAIL_HOST` | `3.221.56.117` (or the static IP if it changes) |
| `LIGHTSAIL_USER` | `ubuntu` |
| `LIGHTSAIL_SSH_KEY` | Contents of the Lightsail private key, never committed |
| `LIGHTSAIL_KNOWN_HOSTS` | Output of `ssh-keyscan -H 3.221.56.117` after verifying the fingerprint in Lightsail |

Keep the GHCR package public so the instance can pull without a second
credential. If the package is private, add a separate read-only registry login
step rather than placing a token in the repository or the instance image.
Deployments are serialized and never cancelled mid-run. A failed deploy marks
the job red; roll back by setting `NEURAL_LOG_IMAGE` to the previous `sha-` tag
as in step 7. Only the image moves: `scripts/`, `docker-compose.yml`, the
`Caddyfile` and the systemd units on the instance are updated by hand (see
[BACKUPS.md](BACKUPS.md), step 3).
