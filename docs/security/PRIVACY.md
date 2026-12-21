# The privacy policy

People trust Neural Log with their meals, sleep, moods and journal. They deserve
a plain statement of what happens to that data, readable before they sign up.
The policy is that statement, and it is served by the app itself at **`/privacy`**.

## Where it lives

| | |
|---|---|
| Page | `templates/privacy.html`, public, server-rendered, no JavaScript |
| Route | `privacy_page.py` (`GET /privacy`), no sign-in needed |
| Effective date | `EFFECTIVE_DATE` in `privacy_page.py` (2026-12-20) |
| Contact | `NEURAL_LOG_CONTACT_EMAIL`. Unset, the page says to contact the person who invited you. No address is hard-coded. |
| Linked from | Help (`/help`), the walkthrough's card footer |

## What it promises

Neural Log does not sell, rent or share users' data with outside parties or
applications for their own purposes, and users control their data. It names
the processors that act on Neural Log's behalf, and why:

- **AWS.** Lightsail hosts the app and database. S3 holds nightly backups, if
  configured. See [BACKUPS.md](../operations/BACKUPS.md).
- **OpenAI.** Pulse's chat, photo and label reading, the weekly letter, the
  morning brief and evening wrap-up, and memory suggestions. Every call sets
  `store=False`. The page points to OpenAI's own terms for what happens on
  their side, rather than restating them as fact.
- **Amazon SES (AWS).** Delivers the app's email: invitations, confirmation
  and reset links, account and security notices, and, if the person keeps them
  on, the Sunday letter and product news. See
  [EMAIL.md](../operations/EMAIL.md).
- **Browser push services.** Only for notifications the person turns on. The
  payload is encrypted to the device (`assistant/push.py`).
- **Connected apps.** Claude and ChatGPT get data only after the person
  connects them, for that account only. See [MCP.md](../pulse/MCP.md).

## Keeping it true

Every claim on the page was checked against the code. Change the page, and bump
`EFFECTIVE_DATE`, in the same pull request as any change to:

- what is collected;
- who processes it;
- cookies or tracking;
- retention (account deletion, backups);
- the controls in Settings.

`tests/test_privacy_page.py` pins the essentials: the promise, every
processor, the contact fallback, no scripts and no hard-coded address.
