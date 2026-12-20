"""Sunday 8 AM letters, written for every account in its own time zone without being asked."""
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

def test_the_week_is_due_at_eight_am_not_before():
    # 07:59 EDT is 11:59 UTC on Sunday: still last week's letter.
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 11, 59)) == date(2026, 9, 13)
    # 08:00 EDT: the letter for the week ending today.
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 12, 0)) == SUMMER_SUNDAY


def test_eight_am_follows_daylight_saving():
    # In December 8 AM Eastern is 13:00 UTC, not 12:00.
    assert weekly_reviews.due_week_end(utc(2026, 12, 13, 12, 30)) == date(2026, 12, 6)
    assert weekly_reviews.due_week_end(utc(2026, 12, 13, 13, 0)) == WINTER_SUNDAY
    # London too: 08:00 BST is 07:00 UTC in September, 08:00 GMT is 08:00 UTC in December.
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 7, 0), 'Europe/London') == SUMMER_SUNDAY
    assert weekly_reviews.due_week_end(utc(2026, 12, 13, 7, 59), 'Europe/London') == date(2026, 12, 6)
    assert weekly_reviews.due_week_end(utc(2026, 12, 13, 8, 0), 'Europe/London') == WINTER_SUNDAY


def test_each_zone_reaches_sunday_morning_at_its_own_moment():
    # 08:00 IST is 02:30 UTC; Saturday evening in New York, Sunday night in London.
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 2, 29), 'Asia/Kolkata') == date(2026, 9, 13)
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 2, 30), 'Asia/Kolkata') == SUMMER_SUNDAY
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 2, 30), 'America/New_York') == date(2026, 9, 13)
    # An unknown or missing zone is read as the default, New York.
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 12, 0), None) == SUMMER_SUNDAY
    assert weekly_reviews.due_week_end(utc(2026, 9, 20, 11, 0), 'Mars/Olympus') == date(2026, 9, 13)


def test_midweek_the_due_week_is_the_last_one_that_closed():
    assert weekly_reviews.due_week_end(utc(2026, 9, 24, 15, 0)) == SUMMER_SUNDAY   # Thursday
    assert weekly_reviews.due_week_end(utc(2026, 9, 26, 23, 0)) == SUMMER_SUNDAY   # Saturday
    # Saturday night in New York is already Sunday 08:00 in Kolkata.
    assert weekly_reviews.due_week_end(utc(2026, 9, 27, 3, 0), 'Asia/Kolkata') == date(2026, 9, 27)


# --- the run ----------------------------------------------------------------

AFTER_SUMMER_SUNDAY = utc(2026, 9, 20, 12, 5)        # 08:05 in New York


@pytest.fixture
def accounts(client, app_module, monkeypatch):
    """Three accounts: two logged three days that week; one, created after it, nothing."""
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    for name, logged in (('active_one', True), ('active_two', True), ('quiet', False)):
        register(client, username=name)
        if logged:
            for day in ('2026-09-16', '2026-09-17', '2026-09-18'):
                client.post('/api/sleep', json={'date': day, 'duration_minutes': 450})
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
    assert tally['finished'] is False


# --- retries ------------------------------------------------------------------

def _run_row(app_module):
    conn = app_module.get_db_connection()
    try:
        return dict(conn.execute("SELECT * FROM weekly_review_runs WHERE week_end = '2026-09-20'").fetchone())
    finally:
        conn.close()


def test_failed_accounts_are_retried_after_a_wait(accounts, monkeypatch):
    """The Dec 13, 2026 run: an expired key failed ten accounts and none was ever retried."""
    from datetime import timedelta
    broken = provider(monkeypatch, text=RuntimeError('Your API key has expired'))
    first = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (first['failed'], first['attempt'], first['finished']) == (2, 1, False)
    assert _run_row(accounts)['finished_at'] is None

    # Not every minute: the next try waits 15 minutes.
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY + timedelta(minutes=14)) is None
    assert len(broken.requests) == 2

    fixed = provider(monkeypatch)
    second = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY + timedelta(minutes=15))
    assert (second['written'], second['failed'], second['attempt'], second['finished']) == (2, 0, 2, True)
    assert len(fixed.requests) == 2
    assert [r['status'] for r in _posts(accounts)] == ['ready', 'ready']
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY + timedelta(hours=9)) is None


def test_a_retry_only_calls_the_ai_for_accounts_that_failed(accounts, client, monkeypatch):
    from datetime import timedelta
    provider(monkeypatch)
    login(client, username='active_one')
    assert client.post('/api/feed/posts', json={'end': '2026-09-20'}).status_code == 201
    failing = provider(monkeypatch, text='not json')
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)['failed'] == 1
    fixed = provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY + timedelta(minutes=20))
    # Only the account that failed is attempted again.
    assert (tally['accounts'], tally['written'], tally['already_written']) == (1, 1, 0)
    assert (len(failing.requests), len(fixed.requests)) == (1, 1)


def test_retries_back_off_and_stop_after_the_last_attempt(accounts, monkeypatch):
    from datetime import timedelta
    assert [weekly_reviews.retry_delay(n) for n in range(1, 8)] == [
        timedelta(minutes=m) for m in (15, 30, 60, 120, 240, 360, 360)]
    provider(monkeypatch, text='not json')
    when, tallies = AFTER_SUMMER_SUNDAY, []
    while (tally := weekly_reviews.run_due(accounts.get_db_connection, now=when)) is not None:
        tallies.append(tally)
        when += weekly_reviews.retry_delay(tally['attempt'])
    assert len(tallies) == weekly_reviews.MAX_ATTEMPTS
    assert tallies[-1]['finished'] is True and tallies[-1]['failed'] == 2
    row = _run_row(accounts)
    assert row['attempts'] == weekly_reviews.MAX_ATTEMPTS and row['finished_at']


def test_a_forced_run_reopens_a_finished_week(accounts, monkeypatch):
    provider(monkeypatch)
    assert weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)['finished']
    fake = provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY, force=True)
    assert (tally['already_written'], tally['written']) == (2, 0)
    assert fake.requests == []


# --- sparse weeks -------------------------------------------------------------

def test_sparse_and_quiet_weeks_get_the_template_without_an_ai_call(accounts, client, monkeypatch):
    register(client, username='one_day')
    client.post('/api/sleep', json={'date': '2026-09-18', 'duration_minutes': 450})
    register(client, username='old_quiet')
    conn = accounts.get_db_connection()
    conn.execute("UPDATE users SET created_at = '2026-01-01 00:00:00' WHERE username = 'old_quiet'")
    conn.commit()
    conn.close()
    fake = provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (tally['written'], tally['templated'], tally['no_activity'], tally['failed']) == (2, 2, 1, 0)
    assert len(fake.requests) == 2
    assert _run_row(accounts)['templated'] == 2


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


# --- one letter per person, at their own Sunday 08:00 --------------------------

ZONES = {'in_new_york': 'America/New_York', 'in_kolkata': 'Asia/Kolkata', 'in_london': 'Europe/London'}


@pytest.fixture
def world(client, app_module, monkeypatch):
    """Three people who logged three days that week, each in a different zone."""
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    for name, zone in ZONES.items():
        register(client, username=name)
        assert client.put('/api/account/time-zone', json={'time_zone': zone}).status_code == 200
        for day in ('2026-09-16', '2026-09-17', '2026-09-18'):
            client.post('/api/sleep', json={'date': day, 'duration_minutes': 450})
        client.post('/logout')
    return app_module


def _letters(app_module, week='2026-09-20'):
    conn = app_module.get_db_connection()
    try:
        return [row['username'] for row in conn.execute(
            'SELECT u.username FROM weekly_posts p JOIN users u ON u.id = p.user_id '
            "WHERE p.week_end = ? AND p.report IS NOT NULL ORDER BY u.username", (week,))]
    finally:
        conn.close()


def test_each_person_gets_their_letter_at_their_own_sunday_8am(world, monkeypatch):
    fake = provider(monkeypatch)
    run = lambda *parts: weekly_reviews.run_due(world.get_db_connection, now=utc(2026, 9, *parts))  # noqa: E731

    run(20, 2, 29)                       # 07:59 in Kolkata: nobody yet
    assert _letters(world) == []
    run(20, 2, 30)                       # 08:00 IST
    assert _letters(world) == ['in_kolkata']
    run(20, 6, 59)                       # 07:59 BST in London
    assert _letters(world) == ['in_kolkata']
    run(20, 7, 0)                        # 08:00 BST
    assert _letters(world) == ['in_kolkata', 'in_london']
    run(20, 11, 59)                      # 07:59 EDT in New York
    assert _letters(world) == ['in_kolkata', 'in_london']
    run(20, 12, 0)                       # 08:00 EDT
    assert _letters(world) == ['in_kolkata', 'in_london', 'in_new_york']
    assert len(fake.requests) == 3

    # Asked again all week, nobody is written twice.
    for day, hour in ((20, 12), (20, 23), (22, 9), (26, 23)):
        assert run(day, hour, 1) is None
    assert len(fake.requests) == 3


def test_the_week_summary_closes_once_everyone_who_reached_it_is_done(world, monkeypatch):
    provider(monkeypatch)
    weekly_reviews.run_due(world.get_db_connection, now=utc(2026, 9, 20, 2, 30))
    summary = _run_row(world)
    assert (summary['accounts'], summary['written']) == (1, 1) and summary['finished_at']
    weekly_reviews.run_due(world.get_db_connection, now=utc(2026, 9, 20, 12, 0))
    summary = _run_row(world)
    assert (summary['accounts'], summary['written'], summary['failed']) == (3, 3, 0)


def test_a_failure_in_one_zone_is_retried_on_its_own_clock(world, monkeypatch):
    from datetime import timedelta
    provider(monkeypatch, text=RuntimeError('provider down'))
    kolkata_morning = utc(2026, 9, 20, 2, 30)
    tally = weekly_reviews.run_due(world.get_db_connection, now=kolkata_morning)
    # The other two are still on the 13th, a week before their accounts existed.
    assert tally['weeks'] == ['2026-09-13', '2026-09-20']
    assert (tally['failed'], tally['no_activity'], tally['finished']) == (1, 2, False)
    assert _run_row(world)['finished_at'] is None
    # Not every minute; after 15 minutes, and then it works.
    assert weekly_reviews.run_due(world.get_db_connection, now=kolkata_morning + timedelta(minutes=10)) is None
    fixed = provider(monkeypatch)
    tally = weekly_reviews.run_due(world.get_db_connection, now=kolkata_morning + timedelta(minutes=15))
    assert (tally['written'], tally['attempt'], tally['finished']) == (1, 2, True)
    assert _letters(world) == ['in_kolkata'] and len(fixed.requests) == 1


def test_a_zone_change_takes_effect_and_never_writes_a_week_twice(world, client, monkeypatch):
    fake = provider(monkeypatch)
    saturday_night_in_new_york = utc(2026, 9, 20, 3, 0)    # Sunday 08:30 in Kolkata
    weekly_reviews.run_due(world.get_db_connection, now=saturday_night_in_new_york)
    assert _letters(world) == ['in_kolkata']

    # New York moves to Kolkata: their Sunday morning has already come.
    login(client, username='in_new_york')
    client.put('/api/account/time-zone', json={'time_zone': 'Asia/Kolkata'})
    weekly_reviews.run_due(world.get_db_connection, now=saturday_night_in_new_york)
    assert _letters(world) == ['in_kolkata', 'in_new_york']

    # ...and back again: their New York Sunday morning finds the letter written.
    client.put('/api/account/time-zone', json={'time_zone': 'America/New_York'})
    before = len(fake.requests)
    weekly_reviews.run_due(world.get_db_connection, now=utc(2026, 9, 20, 12, 0))
    assert _letters(world) == ['in_kolkata', 'in_london', 'in_new_york']
    assert len(fake.requests) == before + 1          # London's, nobody else's
    conn = world.get_db_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM weekly_posts WHERE week_end = '2026-09-20'").fetchone()[0] == 3
    finally:
        conn.close()


def _switch_over_sql():
    """The statement migration 039 runs to close the old job's last week."""
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / 'migrations' / '039_time_zone.sql').read_text()
    return text[text.index('INSERT OR IGNORE INTO weekly_review_accounts'):].rstrip().rstrip(';')


def test_letters_from_the_old_9pm_job_are_not_written_again(accounts, monkeypatch):
    """Sunday 2026-09-20 was written at 9 PM Eastern; the new code arrives on Monday."""
    import feed_api
    provider(monkeypatch)
    conn = accounts.get_db_connection()
    for (user_id,) in conn.execute('SELECT id FROM users').fetchall():
        feed_api.write_review(conn, user_id, SUMMER_SUNDAY, scheduled=True)
    conn.execute("INSERT INTO weekly_review_runs (week_end, finished_at, attempts) "
                 "VALUES ('2026-09-20', '2026-09-21 01:05:00', 1)")
    conn.execute(_switch_over_sql())
    conn.commit()
    conn.close()

    fake = provider(monkeypatch)
    # Monday morning UTC: the 20th is still the due week in every zone.
    assert weekly_reviews.run_due(accounts.get_db_connection, now=utc(2026, 9, 21, 9, 0)) is None
    assert fake.requests == []
    # And next Sunday is business as usual.
    assert weekly_reviews.run_due(accounts.get_db_connection, now=utc(2026, 9, 27, 12, 0))['week_end'] == '2026-09-27'


def test_an_unfinished_week_from_the_old_job_is_picked_up_without_rewriting(accounts, client, monkeypatch):
    """The old job wrote one account and was still retrying the other when the switch came."""
    provider(monkeypatch)
    login(client, username='active_one')
    assert client.post('/api/feed/posts', json={'end': '2026-09-20'}).status_code == 201
    conn = accounts.get_db_connection()
    conn.execute("INSERT INTO weekly_review_runs (week_end, attempts, failed) VALUES ('2026-09-20', 2, 1)")
    conn.execute(_switch_over_sql())
    conn.commit()
    conn.close()

    fake = provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=utc(2026, 9, 21, 9, 0))
    assert (tally['written'], tally['already_written']) == (1, 1)
    assert len(fake.requests) == 1
