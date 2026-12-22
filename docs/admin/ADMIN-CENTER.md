# The admin center

The admin center is where Neural Log is run: people, access, email, Pulse,
security and the system itself. Since v2.7.0 it is a separate application on
its own address, `https://admin.neurallog.adityamore.dev`. It is reachable only
from one enrolled device, and only after a password and a one-time code.

## Motivation

Until v2.6 the admin was a page inside the app everyone uses. Its 27
endpoints lived in the same server as the daily check-in, behind one check: the
`is_admin` bit on a user account. That had three costs:

- **The session was shared.** Anything that could ride a signed-in admin's
  session in the main app, such as a cross-site script, a stolen cookie or a
  forged request that slipped a check, inherited every admin power with it.
- **Every visitor downloaded the admin page.** It shipped in the app's bundle
  to every person who signed in.
- **The admin was just a user.** A guessed or reused password was the whole
  defence.

Moving the code to a private repository would hide it, but hiding code is not
a defence: the endpoints would still be served by the public app. The
isolation that matters happens at runtime, so the admin center stays in this
repository and is separated at every layer that serves it.

## The layers

```mermaid
flowchart LR
    device["Your enrolled device<br/>(client certificate installed)"]
    other["Any other device"]
    subgraph box["Lightsail instance"]
        caddy["Caddy"]
        subgraph appnet["network: app"]
            app["app: Gunicorn<br/>[app.py] - no admin routes"]
        end
        subgraph adminnet["network: admin"]
            admin["admin: Gunicorn<br/>[admin/] - admin API + admin SPA"]
        end
        data[("./data/neural_log.db")]
    end
    device -->|"mTLS: certificate required"| caddy
    other -.->|"handshake refused"| caddy
    caddy -->|"neurallog.adityamore.dev"| app
    caddy -->|"admin.neurallog.adityamore.dev<br/>+ X-Client-Cert-Fingerprint, X-Client-Cert-DER"| admin
    app --- data
    admin --- data
```

| Layer | What it does |
|---|---|
| **Address** | `admin.neurallog.adityamore.dev`, its own host. The main site has no `/admin` and no `/api/admin/*`; a test fails if one appears. |
| **Device** | Caddy demands a client certificate signed by the Neural Log admin CA before the TLS handshake completes. No certificate, no connection: there is no login page to try passwords on. |
| **One device** | Caddy passes the certificate's SHA-256 fingerprint to the admin app. Each admin account has one enrolled fingerprint, and any other certificate is refused, even one signed by the same CA. |
| **Process** | A separate container, `admin`, from the same image with a different command. It sits on its own Docker network with Caddy, and the app container cannot reach it. |
| **Sign-in** | Its own `admins` table, separate from `users`, with a password and TOTP (RFC 6238). The `is_admin` column on `users` is gone. An admin is not an app account, and an app account is never an admin. |
| **Session** | Cookie `__Host-nl_admin`: HttpOnly, Secure, SameSite=Strict, host-only. It expires after 15 minutes idle or 8 hours in all, and is bound to the device fingerprint it was created on. |
| **Dangerous actions** | Deleting, suspending, restoring, revoking, sending news and editing the shared survey ask for a fresh TOTP code (step-up), valid for 5 minutes. |
| **Record** | Every admin action is written to `admin_audit`: who, what, which target, the outcome, the IP and the time. |
| **Code** | The admin SPA is its own Vite entry (`frontend/admin.html`, `src/admin/`), built to `frontend/dist-admin` and served only by the admin container. The main app's bundle contains none of it. The backend is `admin/`, a separate Flask app; it imports the shared data helpers as a library but serves nothing of the main app. |

## Getting in: the first time

Everything that involves a secret is done by the owner, on their own machine or
in their own SSH session. None of it passes through CI, chat or the
repository.

1. **Make the device certificate** on the trusted device:

   ```
   python scripts/admin_device_cert.py --label "Home laptop"
   ```

   It writes into `~/.neurallog-admin/`:
   - `ca.key`, the CA's private key, which never leaves this folder;
   - `ca.crt`, the public CA certificate;
   - `device.p12`, the device key and certificate with your passphrase.

   It also prints the device certificate's SHA-256 fingerprint.
2. **Import it so the key cannot leave the device.** On Windows, put the key in
   the TPM:

   ```
   certutil -user -csp "Microsoft Platform Crypto Provider" -importPFX My device.p12
   ```

   On a machine without a TPM, import it as non-exportable instead:
   `certutil -user -importPFX My device.p12 NoExport`.

   Then delete `device.p12`. Chrome and Edge use this store. Firefox keeps
   its own.
3. **Antivirus with HTTPS scanning** (Norton's Web Shield, for one) sits in the
   middle of every TLS connection. It cannot present a certificate whose key is
   in your TPM, so the handshake fails. Exclude
   `admin.neurallog.adityamore.dev` from encrypted-traffic scanning.
4. **Put `ca.crt` on the server** as `/srv/neurallog/admin-ca.crt`. Caddy will
   not start without it once the admin site is in its config.
5. **Set `NEURAL_LOG_ADMIN_KEY`** in `/srv/neurallog/.env` (see `.env.example`
   for the one-line generator), then
   `sudo docker compose up -d`.
6. **Create the admin account** in an SSH session:

   ```
   sudo docker compose exec admin python -m admin.cli create \
       --username <name> --email <address> --device <fingerprint> --label "Home laptop"
   ```

   It asks for the password twice (12 characters at least). It prints the TOTP
   secret and an `otpauth://` URI once; add it to an authenticator app.
7. **Sign in** at `https://admin.neurallog.adityamore.dev`. The browser asks
   which certificate to use, then the page asks for the password and a code.

**Recovery.** SSH is the break-glass, itself guarded by Lightsail's short-lived
certificates. In the `admin` container, `python -m admin.cli` can:
- `reset-totp`: issue a new authenticator secret;
- `enroll-device`: move to a new device (this ends the old device's sessions);
- `set-password`;
- `disable` and `enable`;
- `end-sessions`;
- `list`.

A new device certificate comes from re-running the script, which keeps the
same CA.

## Zones

The admin SPA uses the Settings pattern: equal tiles, each with a live summary,
opening into a detailed view.

| Zone | Holds |
|---|---|
| **Overview** | Version and commit, health, background jobs (weekly letters, account purge, email sender, Pulse notes) and their last runs, and what needs attention: pending requests, failed email, accounts about to be purged. |
| **People** | Search and filter accounts. Suspend or restore, delete with step-up, send a password-reset email (an admin never types a user's password), see a person's sign-in and email state, and pending deletions. |
| **Access** | Account requests (approve, decline, invite by email), invite codes (create, revoke) and the registration mode in force. |
| **Email** | Outbox status and recent mail, compose and send product news, past campaigns, and the do-not-send list. |
| **Pulse** | Spend by account and model, recent changes Pulse made, and traces. |
| **Content** | The shared core survey questions, the edit that used to hang off the admin bit in the main app. |
| **Security** | The admin audit log, failed sign-ins and lockouts (app and admin), connected apps (OAuth grants) across accounts with revoke, and admin sessions with revoke. |
| **Devices** | Read-only. This device's certificate (fingerprint, issued to and by, validity and days left, key), the device each admin is enrolled to and when, every device that has had a session, and sign-ins refused for the wrong device. Enrolling or moving a device stays `admin.cli enroll-device` over SSH, so a stolen session can never add a device of its own. |
| **System** | Data counts, migrations applied, database size, backup status, and which settings are configured (names only, never values). |

## API

Served by the admin container only, on its own host. Every path is under
`/api/admin/`, so the paths the admin center has always used carry over
unchanged, and a scan of the main app for that prefix stays a one-line test.
JSON throughout. Writes use the same double-submit CSRF as the main app: a
`csrf_token` cookie, set by the admin host and scoped to it, echoed in
`X-CSRF-Token`.

Errors are `{error, message}`:

- `401 {error: 'signed_out'}`: no session, or it expired.
- `403 {error: 'device_required'}`: no enrolled device certificate.
- `428 {error: 'confirm_required'}`: a step-up action without a fresh code.
  The SPA asks for a code, calls `POST /api/admin/auth/confirm` and retries.

### Auth

| Method and path | Purpose |
|---|---|
| `GET /api/admin/auth/session` | `{signed_in: true, admin: {id, username, email}, expires_at, idle_expires_at, stepped_up_until, device: {label, fingerprint_tail}}`, or `{signed_in: false}` |
| `POST /api/admin/auth/login` | `{username, password, code}` to `{signed_in: true, ...}`. The device is checked first. A bad password or code gets one generic message. It is rate-limited per username and per IP: `429` with `retry_after`. |
| `POST /api/admin/auth/logout` | Ends this session. |
| `POST /api/admin/auth/confirm` | `{code}` to `{stepped_up_until}`. |

### Zones

All of these need a signed-in admin. "Step-up" means a fresh code is needed
too.

**Overview**
- `GET /api/admin/overview` returns:
  - `{version, commit, registration_mode, database_integrity}`;
  - `accounts: {total, synthetic, active, active_this_week, pending_deletion}`;
  - `attention: {pending_requests, failed_email, queued_email, purging_within_7_days, backup: {...read_backup_status}}`;
  - `jobs: [{name, label, holder, expires_at}]`, from `job_leases`.

**People**
- `GET /api/admin/users`: as before, minus `is_admin`.
- `GET /api/admin/users/<id>` returns:
  - `{user, email: {address, verified_at, preferences}, deletion: {scheduled_for}|null}`;
  - `connections: [{id, client_name, created_at, last_used_at}]`;
  - `failed_sign_ins_24h`;
  - `counts: {activities, logged_days, workouts, meals}`.
- `POST /api/admin/users/<id>/toggle-active`: step-up when suspending.
- `POST /api/admin/users/<id>/restore`.
- `POST /api/admin/users/<id>/send-reset`: emails a reset link to the confirmed address; `400` if there is none.
- `POST /api/admin/users/<id>/reset-password` `{new_password}`: step-up, for accounts with no confirmed address.
- `DELETE /api/admin/users/<id>`: step-up.
- `GET /api/admin/account-deletions`.

**Access**
- `GET /api/admin/account-requests?status=`.
- `POST /api/admin/account-requests/<id>/approve`.
- `POST /api/admin/account-requests/<id>/decline`.
- `POST /api/admin/invitations`.
- `GET /api/admin/invite-codes`: rows have `created_by` as the admin's name.
- `POST /api/admin/invite-codes`.
- `POST /api/admin/invite-codes/<id>/revoke`.

**Email**
- `GET /api/admin/email/outbox`.
- `POST /api/admin/email/news/preview`.
- `POST /api/admin/email/news/test`: goes to the admin's own `admins.email`.
- `GET /api/admin/email/news/recipients`.
- `POST /api/admin/email/news/send`: step-up.
- `GET /api/admin/email/campaigns`.
- `GET`, `POST` and `DELETE /api/admin/email/suppressions`.

**Pulse**
- `GET /api/admin/ai-usage`.
- `GET /api/admin/ai-actions`.
- `GET /api/admin/pulse-traces`.

**Content**
- `GET /api/admin/survey/core` returns `{questions: [habit payload]}`.
- `POST /api/admin/survey/core` `{name, type, icon, weight, options}`.
- `PUT /api/admin/survey/core/<id>`.
- `DELETE /api/admin/survey/core/<id>`: step-up; archives the question.

**Security**
- `GET /api/admin/security/audit?limit=&before=` returns `{entries: [{id, admin, action, target_type, target_id, detail, outcome, ip, created_at}]}`.
- `GET /api/admin/security/sign-ins` returns:
  - `app_failures: [{username, ip, attempts, last_at}]` for the last 24 hours;
  - `locked: [{username|ip, retry_after}]`;
  - `admin_failures: [{username, ip, reason, created_at}]`.
- `GET /api/admin/security/connections` returns `{connections: [{id, username, user_id, client_name, created_at, last_used_at}]}`.
- `POST /api/admin/security/connections/<id>/revoke`: step-up.
- `GET /api/admin/security/sessions` returns `{sessions: [{id, admin, device_label, fingerprint_tail, ip, user_agent, created_at, last_seen_at, expires_at, current}]}`.
- `POST /api/admin/security/sessions/<id>/revoke`.

**Devices**
- `GET /api/admin/devices` returns:
  - `device_check`;
  - `this_device: {fingerprint, label, enrolled, certificate}`. `certificate` is `{subject, organisation, issuer, serial, not_before, not_after, days_left, key, signature, client_auth}` or null. It is read from `X-Client-Cert-DER`, which Caddy sets from `{http.request.tls.client.certificate_der_base64}`, and believed only when its SHA-256 equals the fingerprint. It is shown, never used to decide anything;
  - `enrolled: [{admin, you, label, fingerprint, enrolled_at, last_login_at, disabled, active_sessions}]`;
  - `seen: [{fingerprint, fingerprint_tail, enrolled_for, label, current, first_seen, last_seen, sessions, last_ip, last_user_agent}]`, at most 50;
  - `refused: {last_30_days, recent: [{username, ip, at}]}`, from `admin_login_attempts` with reason `device`.

**System**
- `GET /api/admin/stats`: as before, minus `accounts.admins`.
- `GET /api/admin/system` returns:
  - `{version, commit, python, sqlite}`;
  - `database: {size_bytes, wal_bytes, integrity}`;
  - `migrations: {applied, latest, pending: []}`;
  - `backup`;
  - `config: [{name, set}]`: names only, never values;
  - `tables: [{name, rows}]`.

New account requests notify every enabled admin with an `admins.email`.

## Tables (migration 042)

- **`admins`**: `id`, `username` (unique), `password_hash`, `totp_secret` (Fernet-encrypted under `NEURAL_LOG_ADMIN_KEY`), `totp_last_counter`, `email`, `device_fingerprint`, `device_label`, `disabled_at`, `created_at`, `last_login_at`, and `device_enrolled_at` (044, set by `admin.cli create` and `enroll-device`).
- **`admin_sessions`**: `id`, `token_hash`, `admin_id`, `device_fingerprint`, `ip`, `user_agent`, `created_at`, `last_seen_at`, `expires_at`, `stepped_up_until`, `revoked_at`.
- **`admin_audit`**: `id`, `admin_id`, `action`, `target_type`, `target_id`, `detail` (JSON), `outcome`, `ip`, `created_at`.
- **`admin_login_attempts`**: `id`, `username`, `ip`, `created_at`, `reason`.
- **`users.is_admin` is dropped by migration 043.** `ADMIN_USERNAME` and the first-user-is-admin rule are gone with it.
- **Who acted.** `invite_codes`, `account_requests` and `email_campaigns` gain an `*_by_name` column with the acting admin's username, backfilled from the old user id. The id columns now hold an `admins.id`, and `invite_codes.created_by` loses its foreign key to `users`.

## Configuration

| Variable | Where | Meaning |
|---|---|---|
| `NEURAL_LOG_ADMIN_KEY` | `.env` | Fernet key for TOTP secrets. Required by the admin container in production. |
| `NEURAL_LOG_ADMIN_HOST` | compose | `admin.neurallog.adityamore.dev`. Requests for any other Host are refused. |
| `NEURAL_LOG_ADMIN_DEVICE_CHECK` | compose | `1` in production: the fingerprint header is required and must match. Off by default locally, where there is no Caddy. |
| `/srv/neurallog/admin-ca.crt` | server file | The admin CA certificate, which Caddy trusts for client certificates. |
