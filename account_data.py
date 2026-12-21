"""Which rows belong to a person: the one list both deletion and export read.

Deleting an account and handing somebody a copy of their data are the same
question asked twice - "what is theirs?" - and two hand-kept lists answering it
would drift the first time a table was added. The admin deletion used to be a
literal tuple of table names in app.py; a new table that nobody remembered to
add there outlived its owner.

So the answer is read from the schema itself:

- every table with a `user_id` column is the person's, rows where it matches;
- a handful of tables hang off one of those through a parent id instead (a
  workout's sets, a conversation's messages) and are listed in CHILD_TABLES;
- every other table is shared (the achievement catalogue, migrations, leases)
  and is listed in SHARED_TABLES.

tests/test_account_deletion.py fails if a table is in none of the three, so a
new table is a decision somebody has to make rather than a leak nobody noticed.

Nothing here commits; callers own the transaction.
"""
import re
import sqlite3

# Tables whose rows belong to a person through a parent row rather than a
# user_id column of their own: (table, [(column, parent table), ...]). A row
# matches if any of its columns points at a parent the person owns.
CHILD_TABLES = (
    ('exercise_sets', (('session_id', 'workout_sessions'),)),
    ('routine_exercises', (('routine_id', 'routines'),)),
    ('recipe_ingredients', (('recipe_id', 'recipes'),)),
    ('goal_habits', (('goal_id', 'goals'), ('habit_id', 'habits'))),
    ('ai_messages', (('conversation_id', 'ai_conversations'),)),
    ('ai_action_entities', (('action_id', 'ai_actions'),)),
)

# Tables that hold nobody's personal rows, or not by user id. invite_codes
# names its creator and redeemer but is the admin's ledger of codes;
# login_attempts is keyed by the username typed, and ages out on its own within
# the hour. The email tables are the admin's too: account_requests come from
# people who have no account yet, email_campaigns are the news an admin wrote,
# and email_suppressions must outlive an account so a bouncing address stays
# blocked.
SHARED_TABLES = frozenset({
    'achievements', 'invite_codes', 'job_leases', 'login_attempts', 'oauth_clients',
    'schema_migrations', 'sqlite_sequence', 'sqlite_stat1', 'weekly_review_runs',
    'account_requests', 'email_campaigns', 'email_suppressions',
    # The admin center's own accounts and records (admin/): admins are not users,
    # so nothing here belongs to anyone's export or purge.
    'admins', 'admin_sessions', 'admin_audit', 'admin_login_attempts',
})

# Kept when an account is purged, because they are operating ledgers that hold
# no content: ai_usage is the spend report the admin reads; ai_traces is
# timings and token counts, and loses its user_id instead of its rows.
PURGE_KEEPS = frozenset({'ai_usage'})
PURGE_ANONYMISES = frozenset({'ai_traces'})

# Never in an export. Tokens and codes are credentials even as hashes, and the
# journal index is a copy of lifestyle_days.journal, which is exported already.
# email_tokens are the hashes behind confirm and reset links.
EXPORT_SKIPS = frozenset({'oauth_tokens', 'oauth_codes', 'journal_fts', 'email_tokens'})

# Columns never exported, from any table: password and secret hashes, the
# session counter, OAuth PKCE challenges, and a push subscription's endpoint
# and keys (an endpoint is a bearer capability to message that device), and the
# bodies of queued email (a reset link is a credential until it is used; the
# export lists what was sent, by subject, not the links in it).
_SECRET_COLUMN = re.compile(
    r'(^password|_hash$|secret|^token|_token$|^session_version$|^code_challenge$'
    r'|^endpoint$|^p256dh$|^auth$|^html_body$|^text_body$|^headers_json$)'
)


def _tables(conn):
    """{name: (columns, is_virtual)} for every real table, shadow tables excluded."""
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    virtual = {row[0] for row in rows if (row[1] or '').upper().startswith('CREATE VIRTUAL')}
    out = {}
    for row in rows:
        name = row[0]
        # FTS5 keeps its index in shadow tables named after the virtual one.
        if any(name.startswith(v + '_') for v in virtual):
            continue
        columns = [col[1] for col in conn.execute(f'PRAGMA table_info("{name}")')]
        out[name] = (columns, name in virtual)
    return out


def user_tables(conn):
    """Tables keyed directly by user_id, in a stable order. `users` excluded."""
    return [name for name, (columns, _) in _tables(conn).items()
            if 'user_id' in columns and name != 'users']


def unclassified_tables(conn):
    """Tables that are in none of the three groups. Should always be empty."""
    child = {name for name, _ in CHILD_TABLES}
    return sorted(name for name, (columns, _) in _tables(conn).items()
                  if name != 'users' and 'user_id' not in columns
                  and name not in child and name not in SHARED_TABLES)


def _child_where(links):
    clause = ' OR '.join(f'{column} IN (SELECT id FROM {parent} WHERE user_id = ?)'
                         for column, parent in links)
    return clause, len(links)


def purge_user_data(conn, user_id):
    """Delete everything that is the person's, the account row last. No commit.

    The one deletion path: an admin's delete and the 30-day purge both call it.
    Foreign keys are not enforced on these connections, so nothing cascades and
    every table is deleted explicitly - children before the parents their
    subqueries read.
    """
    tables = _tables(conn)
    for table, links in CHILD_TABLES:
        if table not in tables:
            continue
        clause, n = _child_where(links)
        conn.execute(f'DELETE FROM {table} WHERE {clause}', (user_id,) * n)

    for table in user_tables(conn):
        if table in PURGE_KEEPS:
            continue
        if table in PURGE_ANONYMISES:
            conn.execute(f'UPDATE {table} SET user_id = NULL WHERE user_id = ?', (user_id,))
            continue
        conn.execute(f'DELETE FROM {table} WHERE user_id = ?', (user_id,))

    conn.execute('DELETE FROM users WHERE id = ?', (user_id,))


def exportable_columns(columns):
    return [c for c in columns if not _SECRET_COLUMN.search(c)]


def collect_user_data(conn, user_id):
    """Every exportable row of the person's, grouped by table.

    Returns {table: {'columns': [...], 'rows': [tuple, ...]}}, `users` first,
    tables with no rows left out. Shared catalogue rows (the food and exercise
    libraries) have a NULL user_id and so never match; only the person's own
    custom foods and exercises do.
    """
    tables = _tables(conn)
    out = {}

    def take(table, where, params):
        columns, _ = tables[table]
        keep = exportable_columns(columns)
        if not keep:
            return
        select = ', '.join(f'"{c}"' for c in keep)
        try:
            rows = [tuple(r) for r in conn.execute(
                f'SELECT {select} FROM "{table}" WHERE {where} ORDER BY rowid', params)]
        except sqlite3.OperationalError:
            # A table without a rowid (WITHOUT ROWID or a view-like oddity).
            rows = [tuple(r) for r in conn.execute(
                f'SELECT {select} FROM "{table}" WHERE {where}', params)]
        if rows:
            out[table] = {'columns': keep, 'rows': rows}

    take('users', 'id = ?', (user_id,))
    for table in user_tables(conn):
        if table in EXPORT_SKIPS or tables[table][1]:
            continue
        take(table, 'user_id = ?', (user_id,))
    for table, links in CHILD_TABLES:
        if table not in tables or table in EXPORT_SKIPS:
            continue
        clause, n = _child_where(links)
        take(table, clause, (user_id,) * n)
    return out
