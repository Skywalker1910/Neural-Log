import sqlite3
from datetime import date

import pytest
from werkzeug.security import check_password_hash

from conftest import register
from scripts import synthetic_accounts as synthetic


def test_cohort_is_diverse_private_and_does_not_change_real_accounts(app_module, client):
    register(client, 'real-user')
    connection = app_module.get_db_connection()
    before = tuple(connection.execute("SELECT * FROM users WHERE username='real-user'").fetchone())
    accounts = synthetic.plan('test')
    synthetic.validate(connection, accounts)
    assert len({entry['password'] for entry in accounts}) == 10
    for index, account in enumerate(accounts):
        account['user_id'] = synthetic.seed_account(connection, account, index, days=7, end=date(2026, 12, 14))
    rows = connection.execute("SELECT * FROM users WHERE username LIKE 'test_user_%' ORDER BY id").fetchall()
    assert [row['username'] for row in rows] == [f'test_user_{n:03d}' for n in range(1, 11)]
    assert all(not row['is_admin'] and row['leaderboard_opt_out'] for row in rows)
    assert all(row['is_synthetic'] == 1 for row in rows)
    assert all(row['email'].endswith('@example.invalid') for row in rows)
    assert check_password_hash(rows[0]['password_hash'], accounts[0]['password'])
    for account in accounts:
        for table in ('routines', 'workout_sessions', 'food_entries', 'sleep_entries', 'lifestyle_days', 'learning_sessions', 'recipes', 'goals', 'daily_log', 'attribute_scores'):
            assert connection.execute(f'SELECT COUNT(*) FROM {table} WHERE user_id=?', (account['user_id'],)).fetchone()[0] > 0
    assert tuple(connection.execute("SELECT * FROM users WHERE username='real-user'").fetchone()) == before
    assert connection.execute("SELECT is_synthetic FROM users WHERE username='real-user'").fetchone()[0] == 0
    assert len(connection.execute('SELECT DISTINCT birth_year, sex, goal FROM user_profile').fetchall()) >= 8
    assert not connection.execute("SELECT 1 FROM daily_log WHERE source != 'seed'").fetchone()
    assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
    with pytest.raises(ValueError, match='overwrite'):
        synthetic.validate(connection, accounts)
    connection.close()


def test_missing_food_rolls_back_entire_account(app_module):
    connection = app_module.get_db_connection()
    connection.execute("DELETE FROM foods WHERE slug='banana'")
    connection.commit()
    with pytest.raises(ValueError, match='foods are missing'):
        synthetic.seed_account(connection, synthetic.plan('rollback')[0], 0, days=3)
    assert connection.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0
    assert connection.execute('SELECT COUNT(*) FROM routines').fetchone()[0] == 0
    connection.close()


def test_production_requires_explicit_confirmation(app_module, monkeypatch, tmp_path):
    monkeypatch.setenv('NEURAL_LOG_ENV', 'production')
    monkeypatch.setattr('sys.argv', ['synthetic_accounts.py', '--database', app_module.DATABASE,
                                   '--batch', 'guard', '--manifest', str(tmp_path / 'accounts.json'), '--apply'])
    with pytest.raises(SystemExit):
        synthetic.main()
    with sqlite3.connect(app_module.DATABASE) as connection:
        assert connection.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0


def test_dry_run_does_not_create_accounts_or_credentials(app_module, monkeypatch, tmp_path):
    manifest = tmp_path / 'accounts.json'
    monkeypatch.setattr('sys.argv', ['synthetic_accounts.py', '--database', app_module.DATABASE,
                                   '--batch', 'dry', '--manifest', str(manifest)])
    synthetic.main()
    assert not manifest.exists()
    with sqlite3.connect(app_module.DATABASE) as connection:
        assert connection.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0


def test_credentials_file_cannot_be_overwritten(tmp_path):
    target = tmp_path / 'accounts.json'
    synthetic.write_private(target, {'marker': 'original'}, exclusive=True)
    with pytest.raises(FileExistsError):
        synthetic.write_private(target, {}, exclusive=True)


def test_admin_sees_synthetic_tag_and_split_counts(app_module, client):
    register(client, 'admin-user')
    connection = app_module.get_db_connection()
    connection.execute("UPDATE users SET is_admin=1 WHERE username='admin-user'")
    connection.commit()
    account = synthetic.plan('tag', count=1)[0]
    synthetic.seed_account(connection, account, 0, days=2, end=date(2026, 12, 14))
    connection.close()
    users = {row['username']: row for row in client.get('/api/admin/users').get_json()}
    assert users[account['username']]['is_synthetic'] is True
    assert users['admin-user']['is_synthetic'] is False
    accounts = client.get('/api/admin/stats').get_json()['accounts']
    assert (accounts['total'], accounts['synthetic']) == (2, 1)


def test_date_range_backdates_signup_and_builds_streak_xp(app_module, monkeypatch, tmp_path):
    manifest = tmp_path / 'accounts.json'
    monkeypatch.setattr('sys.argv', ['synthetic_accounts.py', '--database', app_module.DATABASE, '--batch', 'range',
                                     '--start', '2026-11-20', '--end', '2026-12-10', '--manifest', str(manifest), '--apply'])
    synthetic.main()
    with sqlite3.connect(app_module.DATABASE) as connection:
        assert connection.execute('SELECT COUNT(*), SUM(is_synthetic) FROM users').fetchone() == (10, 10)
        assert {row[0][:10] for row in connection.execute('SELECT created_at FROM users')} == {'2026-11-20'}
        assert connection.execute('SELECT MIN(date), MAX(date) FROM daily_log').fetchone() == ('2026-11-20', '2026-12-10')
        # Check-ins leave the activity rows streaks are counted from, so a run of
        # logged days earns a multiplier, as it would for a real person.
        assert connection.execute("SELECT COUNT(*) FROM activities WHERE activity_name='Daily Checklist'").fetchone()[0] > 150
        assert connection.execute('SELECT MAX(streak_multiplier_pct) FROM daily_xp').fetchone()[0] > 0
        assert connection.execute('SELECT COUNT(DISTINCT user_id) FROM xp_transactions').fetchone()[0] == 10


def test_history_longer_than_a_year_is_refused(app_module, monkeypatch, tmp_path):
    monkeypatch.setattr('sys.argv', ['synthetic_accounts.py', '--database', app_module.DATABASE, '--batch', 'long',
                                     '--start', '2020-01-01', '--end', '2026-12-10', '--manifest', str(tmp_path / 'a.json')])
    with pytest.raises(SystemExit):
        synthetic.main()


def test_a_new_batch_continues_the_test_user_numbers(app_module):
    connection = app_module.get_db_connection()
    assert synthetic.next_number(connection) == 1
    for account in synthetic.plan('first', count=2):
        connection.execute("INSERT INTO users (username, password_hash, is_synthetic) VALUES (?, 'x', 1)",
                           (account['username'],))
    connection.execute("INSERT INTO users (username, password_hash) VALUES ('test_user_notes', 'x')")
    connection.commit()
    assert synthetic.next_number(connection) == 3
    assert [a['username'] for a in synthetic.plan('second', count=2, first=3)] == ['test_user_003', 'test_user_004']
    connection.close()
