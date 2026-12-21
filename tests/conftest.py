"""Shared pytest fixtures/helpers for the test suite.

Fixtures here (app_module, client) are auto-discovered by pytest for every test
module in this directory. The register()/login() helpers are plain functions -
import them explicitly where needed.
"""
import shutil
import sys

import pytest
from flask.testing import FlaskClient
from werkzeug.datastructures import Headers

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class CsrfClient(FlaskClient):
    """A test client that behaves like a browser the server has met before.

    CSRF protection is on in every environment, including this one - the point of
    which is that four hundred tests exercise it rather than production finding
    the gaps. That only works if the client acts like a browser: holds the
    `csrf_token` cookie the server set, and echoes it back in a header on every
    write.

    Doing it here rather than in each test is what keeps the suite readable. A
    test about recipe servings should be about recipe servings; the day it also
    has to thread a security token through is the day the token starts getting
    disabled in tests.

    The guard itself is tested through `raw_client`, which deliberately does none
    of this.
    """

    def open(self, *args, **kwargs):
        if str(kwargs.get("method", "GET")).upper() not in SAFE_METHODS:
            cookie = self.get_cookie("csrf_token")
            if cookie is None:
                # No cookie yet because this test's first request is a write.
                # Any safe request issues one, same as loading a page would.
                self.get("/login")
                cookie = self.get_cookie("csrf_token")
            if cookie is not None:
                headers = Headers(kwargs.get("headers") or {})
                headers.setdefault("X-CSRF-Token", cookie.value)
                kwargs["headers"] = headers
        return super().open(*args, **kwargs)


@pytest.fixture(autouse=True)
def _edit_window(request, monkeypatch):
    """Keep the 7-day edit lock out of tests that are not about it.

    Much of the suite logs on fixed dates (a known week, a known Monday), which
    the lock would refuse the moment those dates are more than a week old - so
    the suite would start failing on a calendar date rather than on a change.
    Tests that *are* about the lock opt back in with @pytest.mark.edit_lock.
    """
    if request.node.get_closest_marker("edit_lock"):
        return
    import locks
    monkeypatch.setattr(locks, "editable_from", lambda today=None: "0001-01-01")


@pytest.fixture(autouse=True)
def _router_classifier(request, monkeypatch):
    """Keep Pulse's luna classification request out of tests not about it.

    The router sends a message its rules cannot place to the cheap model for a
    verdict. Against a scripted fake that request would consume the turn the
    test scripted for the conversation itself. Tests of the classifier opt back
    in with @pytest.mark.router_classify.
    """
    if request.node.get_closest_marker("router_classify"):
        return
    import assistant.config as assistant_config
    monkeypatch.setattr(assistant_config, "ROUTER_CLASSIFY", False)


@pytest.fixture(autouse=True)
def _email_in_memory(monkeypatch):
    """No test ever talks to a mail server: email goes to mailer.SENT instead.

    Like the OpenAI fakes, this is not optional. Queued mail stays in the
    outbox until a test calls mailer.run_due, and what that "sends" lands in
    mailer.SENT, emptied before every test.
    """
    import mailer

    monkeypatch.setenv("NEURAL_LOG_EMAIL_BACKEND", "memory")
    monkeypatch.delenv("NEURAL_LOG_SMTP_HOST", raising=False)
    mailer.SENT.clear()
    yield
    mailer.SENT.clear()


@pytest.fixture(scope="session")
def database_template(tmp_path_factory):
    """One fully migrated, fully seeded database, built once for the whole run.

    Every test gets its own database, and it used to build each one from nothing:
    fifteen migrations, then seeding 136 exercises, 233 foods and 23 achievements.
    That is 0.73s of setup per test, and with 400-odd tests it was the suite -
    roughly five minutes of the six spent creating databases rather than testing
    anything.

    Copying a prepared file instead costs 0.03s. Same schema, same seed data, same
    isolation - the copy is a separate file, so a test can still do anything it
    likes to it.
    """
    build = tmp_path_factory.mktemp("db-template")
    template = build / "template.db"

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DATABASE", str(template))
        patch.setenv("SECRET_KEY", "test-secret-key")
        patch.setenv("FLASK_DEBUG", "0")
        patch.chdir(build)

        # Importing app runs init_db() at module scope, which is what builds it.
        sys.modules.pop("app", None)
        import app  # noqa: F401
        sys.modules.pop("app", None)

    return template


@pytest.fixture()
def app_module(tmp_path, monkeypatch, database_template):
    """Import a fresh copy of the Flask app pointed at an isolated temp DB."""
    db_path = tmp_path / "test_neural_log.db"
    shutil.copyfile(database_template, db_path)

    monkeypatch.setenv("DATABASE", str(db_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("FLASK_DEBUG", "0")

    # Account deletion removes leftover artifacts/ files relative to the cwd -
    # run inside tmp_path so tests never touch a real artifacts/ directory.
    monkeypatch.chdir(tmp_path)

    # The module still re-imports per test, because DATABASE is read at import
    # time and that is what points this copy of the app at this test's file.
    # init_db() runs again on the way in and finds everything already applied,
    # which is the cheap path and also proves the ledger is honest.
    sys.modules.pop("app", None)
    import app as imported_app

    imported_app.app.config.update(TESTING=True)
    # Set on the app rather than in the client fixture, so a test that builds its
    # own client the ordinary way still gets one that works.
    imported_app.app.test_client_class = CsrfClient
    yield imported_app
    sys.modules.pop("app", None)


@pytest.fixture()
def client(app_module):
    return app_module.app.test_client()


@pytest.fixture()
def raw_client(app_module):
    """A client that sends no CSRF token - for testing that the guard bites."""
    app = app_module.app
    app.test_client_class = FlaskClient
    try:
        return app.test_client()
    finally:
        app.test_client_class = CsrfClient


def register(client, username="alice", password="password123", **extra):
    """Sign up through /register. An email is required, so one is made up per username."""
    payload = {"username": username, "password": password, "email": f"{username}@example.com"}
    payload.update(extra)
    return client.post("/register", json=payload)


def register_quietly(client, *args, **kwargs):
    """register(), then empty the outbox and the email tokens.

    Sign-up queues its own confirm_email (account_email.py). Tests that count
    the mail something else queues start from an empty outbox with this.
    """
    import app as app_module  # the app_module fixture's fresh copy, already imported

    response = register(client, *args, **kwargs)
    db = app_module.get_db_connection()
    db.execute('DELETE FROM email_outbox')
    db.execute('DELETE FROM email_tokens')
    db.commit()
    db.close()
    return response


def survey_items(client):
    """The questions this account is asked, through the compatibility view.

    Migration 011 replaced the four hero Paths with one shared survey, so the
    paths payload now holds exactly one entry and there is no id to look it up
    by - which is why so many tests used to say `p['id'] == 'batman-path'`.
    """
    paths = client.get("/api/paths").get_json()["paths"]
    return paths[0]["checklist_items"] if paths else []


def core_survey(app_module):
    """The shared survey straight from the database.

    For tests that call the scoring engine directly rather than over HTTP.
    user_id=None returns the core set alone.
    """
    import habits

    conn = app_module.get_db_connection()
    try:
        return habits.load_survey(conn, None)
    finally:
        conn.close()


def login(client, username="alice", password="password123"):
    return client.post("/login", json={"username": username, "password": password})
