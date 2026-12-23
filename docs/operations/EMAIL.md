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

Every email should read like a page of the app: the same true-black page,
charcoal card and type, built from the tokens in
[DESIGN-SYSTEM.md](../architecture/DESIGN-SYSTEM.md). Each kind gets a layout
that suits what it says: a code box for an invitation, an event table for a
security notice, a deadline panel for a deletion date, a newspaper for the
letter. Each email has one primary action.

### The pieces

`templates/email/base.html` is the frame: logo and wordmark, then the card,
whose header shows the sender's label beside an icon, then the footer, which
says why the email came. `templates/email/_macros.html` holds the components a
kind's template is built from:

| Macro | For |
|---|---|
| `hero_icon`, `icon` | The email's subject at a glance, on a raised tile |
| `p`, `muted`, `subheading`, `text_link` | Body text, small print, section titles, secondary links |
| `button` | The one primary action: brand red, 12px corners, thumb-sized |
| `info_card`, `details` | Grouped facts; label and value rows (rows with no value are left out) |
| `notice` | Callouts with a coloured edge: `warning` (a "wasn't you?" warning), `success`, `info` |
| `deadline` | A date or time limit, set apart. Never a countdown, because the email may be opened days later |
| `code_box` | The invitation code: large, monospace, selectable, exactly as issued |
| `steps`, `feature_table` | Numbered onboarding steps; feature rows with the app's own icons |
| `permission_list`, `app_identity` | What a connected app may do; Neural Log beside the app's mark |
| `quote`, `chat_bubble`, `divider` | Someone else's words; a sample Pulse message; a hairline |
| `np_masthead`, `np_section`, `np_rule`, `metric_table` | The weekly letter's newspaper |

A kind's template sets `label_icon` (and `account_mail = false` for mail to
someone with no account yet), fills `preheader` and `card`, and has a `.txt`
twin that says the same things. Autoescaping and `StrictUndefined` stay on;
optional values are checked with `is defined` and left out when missing.
Text written by a model or an admin goes through `email_markdown.py`, which
escapes everything first.

### Images

Email clients don't render SVG reliably and most block remote images, so every
image is a small PNG attached to the message itself (`multipart/related`,
`cid:<name>@neurallog`):

- **The list is closed.** `mailer.EMAIL_ASSETS` names every image email may
  use. Templates call `asset('name')`, which refuses any other name.
  `build_message` attaches only the names the HTML refers to, each once, read
  from `static/email/`. Nothing comes from a context or a URL, and there are no
  remote images or tracking pixels.
- **Icons are the app's own.** `frontend/scripts/email-assets.mjs` draws the
  Lucide icons the app uses, in the app's accent colours, at three times their
  display size (72px, shown at 18 to 24px). Run it after changing the list;
  `tests/test_email_templates.py` checks the script and `EMAIL_ASSETS` agree.
- **Third-party marks.** Claude's mark is the simple-icons path (CC0) already in
  `BrandIcons.tsx`, unmodified, in its own colour, and always beside the word
  "Claude". ChatGPT is named in text, not shown as the OpenAI logo: OpenAI's
  brand page (openai.com/brand) asks third parties to "use words rather than
  OpenAI logos", and simple-icons removed the mark for lack of permission.
- **Who gets which mark** is decided by the app's verified redirect host
  (`mcp_auth.app_brand`), never by the name it registered, so an app calling
  itself "Claude" from another host gets the generic plug.
- **Images off.** The wordmark, labels and alt text carry the meaning, and
  decorative icons have empty alt text.
- **Previews** (the admin console, the catalogue) call
  `mailer.render(..., preview=True)`, which points the same images at
  `/static/email/`. Mail queued before this change refers only to
  `cid:logo@neurallog`, which still attaches.

### The weekly letter

The letter email follows the person's setting (Settings, Email):

- **`notice`** (the default) says the edition is ready and links to it. It
  includes nothing about the week.
- **`full`** sets the edition as the Feed's newspaper, on warm paper (`#f1ede3`,
  ink `#1b1915`, Georgia) inside the black page. It has:
  - the masthead, with the edition number counted as the Feed counts it, the
    date range and "Private edition";
  - the headline, summary and byline (Pulse, or "printed from your records, no
    AI" for the template edition);
  - the week in numbers, with a small bar chart;
  - what's working, room to grow, one small step, and the coverage note;
  - a button to this edition.
- **`off`** sends nothing.

The words are the stored report exactly as written; nothing asks a model again.
The numbers come from the snapshot the report was written from
(`email_letter.metrics`):

- workouts, sets and learning time are totals;
- sleep, steps, water and protein are averages over the days that have a
  value, with how many days that was;
- a dash means nothing was recorded, which is not the same as a recorded zero.

Last week's column appears only when last week has records. The chart takes
the first of sleep, steps or learning with at least four recorded days, and
shows missing days as a dash, not as zero. No figure is labelled good or bad.

Subjects and preheaders carry only the week's dates, in both modes. The
button opens `/feed?edition=<week_end>`. Signed out, `/login?next=` carries
that one link shape (`app.safe_next` matches it exactly) through sign-in. The
Feed opens that edition. If it isn't in the paper, the Feed says so and shows
the latest.

### Product news

An admin writes Markdown. A line starting `## ` begins a section, and a
heading that names a kind of change (New, Improvements, Fixes) gets that kind's
icon. A body with no `## ` lines is a single section, exactly as before. The
preview, the test send and the real send use one template; the test send is
labelled as one and has no unsubscribe link, because no account sits behind
the admin's address.

### Compatibility

The HTML is table-based, with inline styles, `bgcolor` attributes and system
fonts. A few `<style>` media queries tighten the spacing on phones; clients
that drop them get the inline sizes. There is no JavaScript, grid or flexbox,
no web fonts and no base64 images. The largest email (the full letter) is
about 25 KB of HTML, well under the roughly 102 KB at which Gmail clips. The
markup declares `color-scheme: dark`, and every colour is set explicitly.
Clients that force their own dark mode may still adjust the letter's paper.

What has been checked: rendering in Chromium at 600, 430, 375 and 320px (no
sideways scroll, no broken images), and `.eml` files built by the file
backend. What has not: real Gmail, Apple Mail and Outlook clients. Test sends
there are the next step before relying on a detail such as rounded corners in
Outlook for Windows, which shows square ones.

### Seeing every email: the catalogue

```bash
python scripts/email_catalogue.py          # .tmp/email-catalogue/index.html
python scripts/email_catalogue.py --eml    # also .eml files, via the file backend
```

The catalogue renders every kind and variant through the production
templates, using synthetic data from `email_samples.py`:

- Claude, ChatGPT and an unknown app;
- read-only and read-and-write access;
- each way a password can be changed;
- restores by the person and by an admin;
- the letter's notice, full, template and sparse editions;
- news and its test send.

For each email it shows the subject, sender, trigger, template files and size,
with the HTML at desktop and phone widths beside the plain text, and it can
filter by sender. It is a folder of static files on your own disk under
`.tmp/`, which is not committed and never served. Since it uses the real
templates, there are no separate mock designs to fall out of date.

## The flows

Every address a person types (asking for access, signing up, changing it in
Settings, or an admin inviting someone) must be on a mainstream provider or an
institutional domain: see [Which addresses can join](#which-addresses-can-join).

| Flow | Where | Notes |
|---|---|---|
| Request an account | The sign-in page's **Request access** tab (`/request-access` opens it), `account_requests.py` | Same answer every time; honeypot; 5 per IP and 50 overall a day; one pending request per address; admins told by email |
| Approve, decline, invite | Admin center, Access zone | Approving creates a single-use invite code and emails a link that fills in the code and address |
| Sign up | `/register`, `account_email.py` | Email is required. Signing up from an invitation to that same address confirms it; otherwise a confirmation link goes out |
| Confirm | `/email/confirm?t=` | The GET only shows a button, because mail scanners open links; the POST spends the token. Welcome goes on first confirmation |
| Change address | Settings, Account and security, Email card | Needs the password; the old confirmed address is told |
| Forgot password | Sign-in page, `/reset-password?t=` | Same answer whether or not anything matched; per-IP and per-account limits; resetting signs out every session and disconnects connected apps |
| The Sunday letter | `email_letter.py`, from `weekly_reviews.run_due` | Queued with the letter; a failure to queue never loses the letter; links to its own edition |
| Product news | Admin center, Email zone (`admin/zones/mail.py`) | Preview, test to your admin address, then send against a fresh recipient count (needs a fresh code) |
| Deletion notices | `account_api.py` | On request, 7 days before the purge, and on restore |
| An app connected | `mcp_auth.py` | Once per new grant, not on token refresh |

### Which addresses can join

`email_policy.py` decides. An address is how an account is recovered and where
every sign-in link goes, so throwaway domains (Mailinator and the like) and
look-alikes are refused when an address is entered. Allowed:

- **Mainstream providers**, matched exactly: Gmail, Outlook, Hotmail, Live and
  MSN, iCloud, Yahoo, AOL, Proton, Fastmail, Tuta, HEY, Zoho, GMX, mail.com,
  Rediffmail. `gmail.com.attacker.net` is not `gmail.com`.
- **Institutional domains**, with any subdomain: `.edu`, `.gov`, `.mil`, and a
  country's academic or government zone (`.ac.uk`, `.edu.au`, `.ac.in`, `.gov.in`).
- **Anything in `NEURAL_LOG_EMAIL_ALLOWED_DOMAINS`**, a comma-separated list,
  with subdomains, for someone whose employer runs its own mail.

Addresses already on an account keep working; the rule applies when one is
entered. Synthetic accounts are written straight to the database with
`@example.invalid` addresses and never pass through it; they cannot receive
mail or confirm an app connection anyway. Admin addresses are not checked.
Tests turn the rule off unless marked `email_policy`, because the suite signs
everyone up at `example.com`.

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
| `NEURAL_LOG_EMAIL_ALLOWED_DOMAINS` | unset | Extra domains people may join with, beyond the built-in providers and institutions |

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
