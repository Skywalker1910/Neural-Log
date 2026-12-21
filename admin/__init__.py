"""The admin center: a separate application on its own host.

docs/admin/ADMIN-CENTER.md has the design. In short: the main app (app.py)
serves no admin routes at all; this package is a second Flask app, run by its
own Gunicorn in its own container, reachable only through Caddy with a client
certificate, and signed in to with a password and a TOTP code by an account in
the `admins` table - which is not `users`.

It imports the main app's module as a library, for the database connection
and the shared data helpers (purge_account, read_backup_status, mailer). That
builds the main Flask object in memory, which is harmless: this process serves
`admin.server:app`, never `app:app`.
"""
