# Email

Neural Log sends email for the things that can't wait for someone to open the
app: an invitation, the link that proves an address is yours, a password reset,
a notice that your account is about to be deleted. Optionally it also sends the
Sunday letter and product news.

## Motivation

Until v2.6.0 every one of those went through the admin by hand. A forgotten
password meant a message to whoever ran the instance, and an invitation was a
code pasted into a chat. That doesn't scale past a few friends, and it makes the
admin the weak point of every account: whoever can talk the admin into a reset
owns it.

Email moves the proof to the inbox. An address is confirmed by clicking a link
sent to it, and from then on that inbox, not a conversation with the admin, is
the way back into the account.

## What gets sent, and from where

Each kind of email has one sender, so the From line says what it is before it is
opened. The domain is `NEURAL_LOG_EMAIL_DOMAIN` (default
`neurallog.adityamore.dev`). The table is the `KINDS` registry in `mailer.py`.

| Sender | Shown as | Kinds | Can be switched off |
|---|---|---|---|
| `hello@` | Neural Log | `invitation`, `request_received`, `request_declined`, `confirm_email`, `welcome`, `admin_new_request` | No |
| `security@` | Neural Log Security | `password_reset`, `password_changed`, `email_changed`, `app_connected` | No |
| `update@` | Neural Log Account | `deletion_scheduled`, `deletion_reminder`, `account_restored` | No |
| `letter@` | Neural Log Letter | `weekly_letter`: off, a link (the default) or the full letter | Yes |
| `news@` | Neural Log News | `news`, written by an admin | Yes, on by default |

Nothing receives mail at those addresses. Replies go to
`NEURAL_LOG_EMAIL_REPLY_TO` when it is set.

## How it works

```mermaid
flowchart LR
    req["A request<br/>(sign-up, reset, approve...)"] -->|"mailer.enqueue<br/>same transaction"| outbox[("email_outbox")]
    job["Weekly letter job,<br/>hourly account job"] -->|enqueue| outbox
    outbox --> sender["Sender thread<br/>[mailer.start, one lease]"]
    sender -->|"SMTP, STARTTLS :587"| ses["Amazon SES"]
    ses --> inbox["Inbox"]
    ses -. "bounces and complaints<br/>(account suppression list)" .-> ses
```

- **The outbox.** A request never talks to the mail server. It writes a row to
  `email_outbox` in its own transaction, so an email exists exactly when the
  change it describes does, and a slow mail server can't fail a sign-up. The
  message is rendered when queued.
- **The sender.** A thread in each Gunicorn worker (`mailer.start`, from
  `post_fork`) polls every 10 seconds and takes the `email_outbox` lease, so
  only one sends at a time. It paces itself to `NEURAL_LOG_EMAIL_RATE` messages
  a second and retries after 1 minute, 5 minutes, 30 minutes, 2 hours and 6
  hours. A permanent refusal (an SMTP 5xx) fails the message at once.
- **Who may receive it.** `enqueue` refuses addresses on the do-not-send list
  and optional kinds the person switched off. It also refuses mail to an
  unconfirmed address, except for the links that confirm one: the invitation,
  `confirm_email`, request replies and the `email_changed` notice to the old
  address. Inactive accounts get only the deletion notices.
- **Links are credentials.** Confirm and reset tokens are stored as SHA-256
  hashes (`email_tokens`), work once, and expire after 24 hours and 30 minutes.
  Once an email carrying a link or an invite code has gone, its body in the
  outbox is blanked, so a copy of the database holds no working links.
- **Unsubscribe.** The letter and news carry a footer link and
  `List-Unsubscribe` / `List-Unsubscribe-Post` headers. Gmail's own Unsubscribe
  button works with one click. `/email/unsubscribe` takes a signed token
  instead of a session.

## How it looks

Every email is the app in miniature, built from the tokens in
[DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md):

- **Page and card:** a true-black page with the logo and wordmark centred above
  one card, using the app's surface, hairline and 18px corners.
- **Card header:** the sender's label beside a dot in its zone accent
  (`mailer.SENDER_STYLE`). Account security, Your account and Welcome are brand
  red; Your week is learning blue; What's new is goals purple.
- **Type:** the heading is `text-heading` (28px, 650). Body text is 16px in ink,
  and small print is `text-label` in ink-muted.
- **Button:** the primary button, brand red with 12px corners.

The logo is attached to each message as an inline image (`cid:`), not linked,
because most mail apps hide remote images until asked. The file is
`static/email/logo.png`, an 80px copy of the app icon. The admin console's
preview loads the same file from the site.

The layout lives in `templates/email/base.html` and `_macros.html`; a kind's
template fills in only its words. Every kind also has a plain-text twin.

## The flows

| Flow | Where | Notes |
|---|---|---|
| Request an account | The sign-in page's **Request access** tab (`/request-access` opens it), `account_requests.py` | Same answer every time; honeypot; 5 per IP and 50 overall a day; one pending request per address; admins told by email |
| Approve, decline, invite | Admin center, Access zone | Approving creates a single-use invite code and emails a link that fills in the code and address |
| Sign up | `/register`, `account_email.py` | Email is required. Signing up from an invitation to that same address confirms it; otherwise a confirmation link goes out |
| Confirm | `/email/confirm?t=` | The GET only shows a button, because mail scanners open links; the POST spends the token. Welcome goes on first confirmation |
| Change address | Settings, Account and security, Email card | Needs the password; the old confirmed address is told |
| Forgot password | Sign-in page, `/reset-password?t=` | Same answer whether or not anything matched; per-IP and per-account limits; resetting signs out every session and disconnects connected apps |
| The Sunday letter | `email_letter.py`, from `weekly_reviews.run_due` | Queued with the letter; a failure to queue never loses the letter |
| Product news | Admin center, Email zone (`admin/zones/mail.py`) | Preview, test to your admin address, then send against a fresh recipient count (needs a fresh code) |
| Deletion notices | `account_api.py` | On request, 7 days before the purge, and on restore |
| An app connected | `mcp_auth.py` | Once per new grant, not on token refresh |

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `NEURAL_LOG_EMAIL_BACKEND` | `smtp` if a host is set; otherwise `file` in development, `off` in production | `smtp`, `file` (writes `.eml` to `NEURAL_LOG_EMAIL_DIR`, default `.tmp/outbox`), `memory` (tests) or `off` (queue, don't send) |
| `NEURAL_LOG_SMTP_HOST` | unset | `email-smtp.us-east-1.amazonaws.com` |
| `NEURAL_LOG_SMTP_PORT` | `587` | STARTTLS; `465` for TLS |
| `NEURAL_LOG_SMTP_USER` / `_PASSWORD` | unset | SES SMTP credentials (see below) |
| `NEURAL_LOG_EMAIL_DOMAIN` | `neurallog.adityamore.dev` | The domain every sender uses |
| `NEURAL_LOG_EMAIL_REPLY_TO` | unset | Where replies go |
| `NEURAL_LOG_EMAIL_RATE` | `1` | Messages a second |
| `NEURAL_LOG_EMAIL_SENDER` | `1` | `0` stops the sender thread |
| `PUBLIC_URL` | request host | The origin used in every link |

Until SMTP is configured, production queues mail and sends none, so turning it
on later sends what queued in the meantime. Tests always use the memory backend
(`tests/conftest.py`), and local runs write files, so nothing in development
can email anybody.

## Amazon SES

Set up on 2026-12-21 in `us-east-1`:

- **Domain identity** `neurallog.adityamore.dev`, verified with Easy DKIM
  (2048-bit, three CNAMEs). The custom MAIL FROM domain
  `mail.neurallog.adityamore.dev` has an MX record to
  `feedback-smtp.us-east-1.amazonaws.com` and SPF
  `v=spf1 include:amazonses.com ~all`.
- **SPF** on the sending domain itself, and **DMARC** `p=none` at
  `_dmarc.neurallog.adityamore.dev`. Move to `p=quarantine` once mail has
  flowed cleanly for a few weeks.
- **All records** live in the Route 53 zone for `adityamore.dev`.
- **Account-level suppression** for bounces and complaints is on, so SES itself
  stops sending to an address that bounced. Admins can also block addresses by
  hand in the Email console.
- **Production access** is granted (50,000 a day, 14 a second).
- **Sending credentials** come from the IAM user `neurallog-ses-sender`. Its
  only permission is `ses:SendRawEmail` / `ses:SendEmail` with
  `ses:FromAddress` limited to `*@neurallog.adityamore.dev`. The SMTP password
  is derived from that user's access key. To rotate, create a new key, derive
  the password (AWS documents the algorithm), update `.env`, restart, then
  delete the old key.

## Checking it in production

The admin center's Email zone shows the backend in use, counts by status, the
most recent messages (without their bodies) and each news campaign's delivery.
`failed` rows keep their last error. A row stuck in `queued` with attempts
climbing means the SMTP settings are wrong; the app's log says why.
