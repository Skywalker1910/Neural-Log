"""Helpers every blueprint shares.

The blueprints never import app.py: the test suite reloads modules per test, and
a blueprint that imported app would bind to whichever copy was loaded first. So
app.py hands each one its `login_required` (and `admin_required`) at
registration time, and the routes need a decorator that looks the real one up
when a request arrives rather than when the module is imported. Every blueprint
used to carry its own copy of that wrapper; this is the one copy.
"""


def deferred(get_decorator):
    """A route decorator that applies `get_decorator()` at request time.

    `get_decorator` is called on every request, so it sees the decorator that
    app.py injected after import, e.g. `deferred(lambda: _login_required)`.
    The wrapper keeps the view's name, which Flask uses as the endpoint name.
    """
    def apply(view):
        def wrapper(*args, **kwargs):
            return get_decorator()(view)(*args, **kwargs)
        wrapper.__name__ = view.__name__
        return wrapper
    return apply


def owns(conn, table, row_id, user_id):
    """Whether `row_id` in `table` belongs to `user_id`.

    No id at all is fine - an optional reference (an unfiled topic, a task with
    no goal) was not given, so there is nothing to own. `table` is always a
    literal from the calling code, never request input.
    """
    if not row_id:
        return True
    return conn.execute(
        f'SELECT 1 FROM {table} WHERE id = ? AND user_id = ?', (row_id, user_id)
    ).fetchone() is not None
