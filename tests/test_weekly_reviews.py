"""Sunday 9 PM Eastern reviews, written for every account without being asked."""
from datetime import date, datetime, timezone

import pytest

import weekly_reviews
from assistant import config
from conftest import login, register
from test_weekly_posts import provider

# 2026-09-20 is a Sunday in daylight time (UTC-4); 2026-12-13 one in standard (UTC-5).
SUMMER_SUNDAY = date(2026, 9, 20)
WINTER_SUNDAY = date(2026, 12, 13)


def utc(*parts):
    return datetime(*parts, tzinfo=timezone.utc)


# --- when a week is due -------------------------------------------------------

def test_the_week_is_due_at_nine_pm_eastern_not_before():
    # 20:59 EDT is 00:59 UTC on Monday: still last week's review.
    assert weekly_reviews.due_week_end(utc(2026, 9, 21, 0, 59)) == date(2026, 9, 13)
    # 21:00 EDT: this Sunday's.
    assert weekly_reviews.due_week_end(utc(2026, 9, 21, 1, 0)) == SUMMER_SUNDAY


def test_nine_pm_follows_daylight_saving():
    # In December 9 PM Eastern is 02:00 UTC, not 01:00.
    assert weekly_reviews.due_week_end(utc(2026, 12, 14, 1, 30)) == date(2026, 12, 6)
    assert weekly_reviews.due_week_end(utc(2026, 12, 14, 2, 0)) == WINTER_SUNDAY


def test_midweek_the_due_week_is_the_last_one_that_closed():
    assert weekly_reviews.due_week_end(utc(2026, 9, 24, 15, 0)) == SUMMER_SUNDAY   # Thursday
    assert weekly_reviews.due_week_end(utc(2026, 9, 26, 23, 0)) == SUMMER_SUNDAY   # Saturday


# --- the run ----------------------------------------------------------------

AFTER_SUMMER_SUNDAY = utc(2026, 9, 21, 1, 5)


@pytest.fixture
def accounts(client, app_module, monkeypatch):
    """Three accounts: two logged something that week, one did not."""
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    for name, logged in (('active_one', True), ('active_two', True), ('quiet', False)):
        register(client, username=name)
        if logged:
            client.post('/api/sleep', json={'date': '2026-09-18', 'duration_minutes': 450})
        client.post('/logout')
    return app_module


def _posts(app_module):
    conn = app_module.get_db_connection()
    try:
        return conn.execute(
            "SELECT u.username, p.status FROM weekly_posts p JOIN users u ON u.id = p.user_id "
            "WHERE p.week_end = '2026-09-20' ORDER BY u.username").fetchall()
    finally:
        conn.close()


def test_every_account_with_activity_gets_its_review(accounts, monkeypatch):
    fake = provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)

    assert tally['week_end'] == '2026-09-20'
    assert (tally['written'], tally['no_activity'], tally['failed']) == (2, 1, 0)
    assert [(r['username'], r['status']) for r in _posts(accounts)] == [
        ('active_one', 'ready'), ('active_two', 'ready')]
    assert len(fake.requests) == 2


def test_a_week_runs_once_however_often_it_is_asked(accounts, monkeypatch):
    fake = provider(monkeypatch)
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY) is None
    assert len(fake.requests) == 2


def test_a_review_already_opened_in_the_feed_is_not_written_twice(accounts, client, monkeypatch):
    fake = provider(monkeypatch)
    login(client, username='active_one')
    assert client.post('/api/feed/posts', json={'end': '2026-09-20'}).status_code == 201

    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (tally['written'], tally['already_written']) == (1, 1)
    assert len(fake.requests) == 2


def test_another_worker_holding_the_lease_means_this_one_waits(accounts, monkeypatch):
    fake = provider(monkeypatch)
    conn = accounts.get_db_connection()
    assert weekly_reviews._acquire(conn, 'other-worker')
    conn.close()

    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY, holder='me') is None
    assert fake.requests == []


def test_an_expired_lease_is_taken_over(accounts, monkeypatch):
    """A worker that died mid-run must not block Sunday forever."""
    provider(monkeypatch)
    conn = accounts.get_db_connection()
    conn.execute("INSERT INTO job_leases (name, holder, expires_at) "
                 "VALUES ('weekly_reviews', 'dead-worker', datetime('now', '-1 minute'))")
    conn.commit()
    conn.close()

    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY, holder='me')['written'] == 2


def test_one_failing_account_does_not_stop_the_rest(accounts, monkeypatch):
    provider(monkeypatch, text='not json')
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (tally['failed'], tally['no_activity']) == (2, 1)
    # Recorded as done: the Feed still offers "Try again" for those two.
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY) is None


def test_nothing_runs_or_is_recorded_without_the_assistant(accounts, monkeypatch):
    monkeypatch.setattr(config, 'is_configured', lambda: False)
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY) is None
    # Configured later that week: the run still happens.
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    provider(monkeypatch)
    assert weekly_reviews.run_due(accounts.get_db_connection, now=utc(2026, 9, 23, 12, 0))['written'] == 2


def test_inactive_accounts_are_skipped(accounts, monkeypatch):
    provider(monkeypatch)
    conn = accounts.get_db_connection()
    conn.execute("UPDATE users SET is_active = 0 WHERE username = 'active_two'")
    conn.commit()
    conn.close()
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (tally['accounts'], tally['written']) == (2, 1)


def test_the_scheduler_can_be_switched_off(monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_WEEKLY_REVIEWS', '0')
    monkeypatch.setattr(weekly_reviews, '_started', False)
    weekly_reviews.start(lambda: None)
    assert weekly_reviews._started is False


def test_gunicorn_starts_the_scheduler_in_each_worker(app_module, monkeypatch):
    """Not at import: preload_app forks after importing, and threads do not survive a fork."""
    import runpy
    started = []
    monkeypatch.setattr(weekly_reviews, 'start', lambda get_db: started.append(get_db))
    from pathlib import Path
    hooks = runpy.run_path(str(Path(__file__).resolve().parent.parent / 'gunicorn.conf.py'))
    assert hooks['preload_app'] is True
    hooks['post_fork'](server=None, worker=None)
    assert started == [app_module.get_db_connection]
