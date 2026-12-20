"""The account time zone: one setting, read by everything that asks "when?"."""
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import time_zones
from assistant import config, proactive
from conftest import register

MIGRATION = Path(__file__).resolve().parent.parent / 'migrations' / '039_time_zone.sql'


class _Frozen(datetime):
    """datetime with a fixed now(), for the modules that read the real clock."""
    instant = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)


@pytest.fixture
def frozen(monkeypatch):
    """20:00 UTC on Saturday 2026-12-19: already Sunday the 20th east of UTC+4."""
    monkeypatch.setattr(time_zones, 'datetime', _Frozen)
    return _Frozen.instant


def _uid(app_module, name='alice'):
    conn = app_module.get_db_connection()
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (name,)).fetchone()['id']
    finally:
        conn.close()


def _stored(app_module, name='alice'):
    conn = app_module.get_db_connection()
    try:
        return conn.execute('SELECT time_zone FROM users WHERE username = ?', (name,)).fetchone()['time_zone']
    finally:
        conn.close()


# --- the setting ------------------------------------------------------------------

def test_a_new_account_reads_as_new_york_until_it_chooses(client):
    register(client)
    body = client.get('/api/account/time-zone').get_json()
    assert (body['time_zone'], body['chosen'], body['default']) == ('America/New_York', False, 'America/New_York')


def test_choosing_a_zone_saves_it_and_reports_that_zones_today(client, app_module, frozen):
    register(client)
    body = client.put('/api/account/time-zone', json={'time_zone': 'Asia/Kolkata'}).get_json()
    assert (body['time_zone'], body['chosen'], body['today']) == ('Asia/Kolkata', True, '2026-12-20')
    assert client.get('/api/account/time-zone').get_json()['time_zone'] == 'Asia/Kolkata'
    assert _stored(app_module) == 'Asia/Kolkata'


@pytest.mark.parametrize('bad', ['Mars/Olympus', '', None, 5, '../etc/passwd', 'america/new_york'])
def test_only_real_zone_names_are_accepted(client, app_module, bad):
    register(client)
    response = client.put('/api/account/time-zone', json={'time_zone': bad})
    assert response.status_code == 400 and response.get_json()['error']
    assert _stored(app_module) is None


def test_the_setting_needs_a_signed_in_person(client):
    assert client.get('/api/account/time-zone').status_code in (302, 401)
    assert client.put('/api/account/time-zone', json={'time_zone': 'UTC'}).status_code in (302, 401)


def test_sign_up_keeps_the_browsers_zone_when_it_sends_a_real_one(client, app_module):
    register(client, username='sent_zone', time_zone='Europe/London')
    client.post('/logout')
    register(client, username='sent_nonsense', time_zone='Nowhere/Special')
    assert _stored(app_module, 'sent_zone') == 'Europe/London'
    assert _stored(app_module, 'sent_nonsense') is None


def test_one_person_choosing_a_zone_leaves_everyone_else_alone(client, app_module):
    register(client, username='first')
    client.put('/api/account/time-zone', json={'time_zone': 'Asia/Tokyo'})
    client.post('/logout')
    register(client, username='second')
    assert client.get('/api/account/time-zone').get_json()['time_zone'] == 'America/New_York'
    assert _stored(app_module, 'first') == 'Asia/Tokyo'


# --- everything reads it ------------------------------------------------------------

def test_pulse_notes_use_the_account_zone(client, app_module, monkeypatch):
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    register(client)
    client.put('/api/account/time-zone', json={'time_zone': 'Asia/Kolkata'})
    assert client.get('/api/pulse/preferences').get_json()['preferences']['time_zone'] == 'Asia/Kolkata'

    uid = _uid(app_module)
    conn = app_module.get_db_connection()
    try:
        proactive.save_preferences(conn, uid, {f'{kind}_enabled': kind == 'streak' for kind in proactive.KINDS})
        conn.execute("INSERT INTO activities (user_id, date, activity_name) VALUES (?, '2026-12-17', 'Check-in')",
                     (uid,))
        conn.commit()
    finally:
        conn.close()
    # 14:35 UTC on the 18th is 20:05 in Kolkata (streak time) and 09:35 in New York.
    proactive.run_due(app_module.get_db_connection, now=datetime(2026, 12, 18, 14, 35, tzinfo=timezone.utc),
                      holder='w', client_factory=lambda: None)
    conn = app_module.get_db_connection()
    try:
        [note] = conn.execute('SELECT kind, local_date FROM pulse_notes WHERE user_id = ?', (uid,)).fetchall()
    finally:
        conn.close()
    assert (note['kind'], note['local_date']) == ('streak', '2026-12-18')


def test_the_old_pulse_setting_now_changes_the_account_zone(client, app_module):
    register(client)
    client.put('/api/pulse/preferences', json={'time_zone': 'Europe/London'})
    assert client.get('/api/account/time-zone').get_json()['time_zone'] == 'Europe/London'
    client.put('/api/account/time-zone', json={'time_zone': 'Asia/Tokyo'})
    assert client.get('/api/pulse/preferences').get_json()['preferences']['time_zone'] == 'Asia/Tokyo'


def test_connected_apps_log_to_the_account_zones_today(client, app_module, frozen):
    import mcp_server
    register(client)
    conn = app_module.get_db_connection()
    try:
        uid = _uid(app_module)
        assert mcp_server._today(conn, uid) == '2026-12-19'               # 15:00 in New York
        time_zones.set_user_time_zone(conn, uid, 'Asia/Kolkata')
        assert mcp_server._today(conn, uid) == '2026-12-20'               # 01:30 in Kolkata
    finally:
        conn.close()


def test_the_server_falls_back_to_the_account_zone_without_a_browser_date(client, app_module, frozen, monkeypatch):
    register(client)
    client.put('/api/account/time-zone', json={'time_zone': 'Pacific/Kiritimati'})   # UTC+14
    monkeypatch.setattr(app_module, 'datetime', _Frozen)
    with app_module.app.test_request_context('/'):
        from flask import session
        session['user_id'] = _uid(app_module)
        assert app_module.client_today(None) == date(2026, 12, 20)
        assert app_module.client_today('garbage') == date(2026, 12, 20)
        # A believable browser date still wins.
        assert app_module.client_today('2026-12-19') == date(2026, 12, 19)
    # Outside a request, the server's own date, as before.
    assert app_module.client_today(None) == date(2026, 12, 19)


def test_the_feeds_latest_week_follows_the_account_zone(client, app_module, monkeypatch):
    import weekly_reviews
    register(client)
    client.put('/api/account/time-zone', json={'time_zone': 'Asia/Kolkata'})
    seen = []
    real = weekly_reviews.due_week_end

    def spy(now=None, zone=None):
        seen.append(zone)
        return real(datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc), zone)    # 08:30 Sunday in Kolkata

    monkeypatch.setattr(weekly_reviews, 'due_week_end', spy)
    assert client.get('/api/feed/posts').get_json()['latest_week_end'] == '2026-12-20'
    assert seen == ['Asia/Kolkata']
    # A week whose Sunday 08:00 has not come is refused.
    assert client.post('/api/feed/posts', json={'end': '2026-12-27'}).status_code == 400


# --- the migration ------------------------------------------------------------------

def test_the_migration_keeps_the_zone_people_chose_for_pulse_notes(client, app_module):
    register(client, username='had_one')
    client.post('/logout')
    register(client, username='never_set')
    conn = app_module.get_db_connection()
    try:
        conn.execute('UPDATE users SET time_zone = NULL')
        conn.execute("INSERT INTO pulse_preferences (user_id, time_zone) VALUES (?, 'Europe/Berlin')",
                     (_uid(app_module, 'had_one'),))
        text = MIGRATION.read_text()
        backfill = text[text.index('UPDATE users SET time_zone'):]
        conn.execute(backfill[:backfill.index(';')])
        conn.commit()
    finally:
        conn.close()
    assert _stored(app_module, 'had_one') == 'Europe/Berlin'
    assert _stored(app_module, 'never_set') is None


def test_an_unknown_stored_zone_reads_as_the_default(client, app_module):
    register(client)
    conn = app_module.get_db_connection()
    try:
        conn.execute("UPDATE users SET time_zone = 'Atlantis/Lost'")
        conn.commit()
        assert time_zones.user_time_zone(conn, _uid(app_module)) == 'America/New_York'
    finally:
        conn.close()
