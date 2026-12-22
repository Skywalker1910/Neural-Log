"""The Sunday letter by email: a notice, the full letter, or nothing - once a week."""
import json

import pytest

import email_letter
import mailer
import weekly_reviews
from assistant import config
from conftest import register_quietly as register
from test_weekly_posts import provider
from test_weekly_reviews import AFTER_SUMMER_SUNDAY


def _conn(app_module):
    return app_module.get_db_connection()


def _execute(app_module, sql, params=()):
    conn = _conn(app_module)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _id(app_module, username):
    conn = _conn(app_module)
    try:
        return conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()['id']
    finally:
        conn.close()


def _letters(app_module):
    conn = _conn(app_module)
    try:
        return [dict(row) for row in conn.execute(
            "SELECT o.*, u.username FROM email_outbox o JOIN users u ON u.id = o.user_id "
            "WHERE o.kind = 'weekly_letter' ORDER BY u.username")]
    finally:
        conn.close()


def _mode(app_module, username, mode):
    conn = _conn(app_module)
    mailer.set_preferences(conn, _id(app_module, username), weekly_letter=mode)
    conn.commit()
    conn.close()


HOSTILE = {
    'title': 'A week of <b>steady</b> sleep',
    'summary': 'You slept **well** on most nights.\n\n<img src=x onerror=alert(1)>',
    'strengths': [{'title': 'Bedtime', 'body': 'Lights out by 11.\n- Mon\n- Tue'}],
    'opportunities': [{'title': 'Water', 'body': 'See [this](javascript:alert(1)) and https://example.com/water.'}],
    'next_steps': [{'title': 'Log a meal', 'body': 'One is enough.', 'workspace': 'nutrition'}],
    'coverage_note': 'Three of seven days recorded.',
}


@pytest.fixture
def accounts(client, app_module, monkeypatch):
    """notice (default), full, off, unconfirmed and synthetic; all logged three days."""
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    for name in ('notice', 'full', 'off', 'unconfirmed', 'synthetic'):
        register(client, username=name)
        for day in ('2026-09-16', '2026-09-17', '2026-09-18'):
            client.post('/api/sleep', json={'date': day, 'duration_minutes': 450})
        client.post('/logout')
    for name in ('notice', 'full', 'off', 'synthetic'):
        _execute(app_module, 'UPDATE users SET email = ?, email_verified_at = CURRENT_TIMESTAMP WHERE username = ?',
                 (f'{name}@example.com', name))
    _execute(app_module, "UPDATE users SET email = 'unconfirmed@example.com' WHERE username = 'unconfirmed'")
    _execute(app_module, "UPDATE users SET is_synthetic = 1 WHERE username = 'synthetic'")
    _mode(app_module, 'full', 'full')
    _mode(app_module, 'off', 'off')
    return app_module


def test_notice_full_and_off(accounts, monkeypatch):
    provider(monkeypatch)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert tally['written'] == 5

    letters = _letters(accounts)
    assert [row['username'] for row in letters] == ['full', 'notice']
    full, notice = letters
    for row in letters:
        assert row['sender'] == 'letter'
        assert row['subject'] == 'Your week in Neural Log: Sep 14 to 20'
        assert row['dedupe_key'] == f"weekly-letter:{row['user_id']}:2026-09-20"
        headers = json.loads(row['headers_json'])
        assert '/email/unsubscribe?t=' in headers['List-Unsubscribe']
        assert headers['List-Unsubscribe-Post'] == 'List-Unsubscribe=One-Click'
        assert 'http://localhost:5000/feed' in row['html_body'] and 'http://localhost:5000/feed' in row['text_body']

    # The notice says nothing about the week itself.
    assert 'week of September 14 has been filed' in notice['text_body']
    assert 'A rhythm worth keeping' not in notice['html_body'] + notice['text_body']
    assert 'You recorded a night of sleep' not in notice['html_body']
    # The full letter carries it.
    assert 'A rhythm worth keeping' in full['html_body']
    for text in ('You recorded a night of sleep.', 'More observations would help.',
                 'Add your next sleep entry.', 'Missing days are unknown.'):
        assert text in full['html_body'] and text in full['text_body']
    assert "WHAT'S WORKING" in full['text_body'] and 'What\u2019s working' in full['html_body']

    assert mailer.run_due(accounts.get_db_connection, sleep=None) == 2
    assert sorted(msg['To'] for msg in mailer.SENT) == ['full@example.com', 'notice@example.com']
    assert all(msg['From'] == 'Neural Log Letter <letter@neurallog.adityamore.dev>' for msg in mailer.SENT)


def test_one_email_per_week(accounts, monkeypatch):
    provider(monkeypatch)
    weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    # The manual --retry finds every letter written (200) and queues nothing new.
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY, force=True)
    assert tally['already_written'] == 5
    assert len(_letters(accounts)) == 2


def test_a_letter_opened_in_the_feed_first_still_gets_its_email(accounts, client, monkeypatch):
    provider(monkeypatch)
    from conftest import login
    login(client, username='notice')
    assert client.post('/api/feed/posts', json={'end': '2026-09-20'}).status_code == 201
    assert _letters(accounts) == []      # the Feed itself sends nothing
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert tally['already_written'] == 1
    assert [row['username'] for row in _letters(accounts)] == ['full', 'notice']


def test_the_letter_is_written_even_when_queueing_fails(accounts, monkeypatch):
    provider(monkeypatch)

    def broken(*args, **kwargs):
        raise RuntimeError('template exploded')

    monkeypatch.setattr(mailer, 'enqueue_for_user', broken)
    tally = weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert (tally['written'], tally['failed']) == (5, 0)
    conn = _conn(accounts)
    try:
        assert conn.execute("SELECT COUNT(*) FROM weekly_posts WHERE week_end = '2026-09-20' "
                            "AND status = 'ready'").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM weekly_review_accounts WHERE week_end = '2026-09-20' "
                            'AND finished_at IS NOT NULL').fetchone()[0] == 5
    finally:
        conn.close()
    assert _letters(accounts) == []


def test_a_half_written_email_is_rolled_back(accounts, monkeypatch):
    provider(monkeypatch)
    real = mailer.enqueue_for_user

    def half(conn, *args, **kwargs):
        real(conn, *args, **kwargs)
        raise RuntimeError('after the insert')

    monkeypatch.setattr(mailer, 'enqueue_for_user', half)
    weekly_reviews.run_due(accounts.get_db_connection, now=AFTER_SUMMER_SUNDAY)
    assert _letters(accounts) == []


def test_the_full_letter_is_rendered_safely(app_module, client):
    register(client, username='reader')
    uid = _id(app_module, 'reader')
    _execute(app_module, "UPDATE users SET email = 'r@example.com', email_verified_at = CURRENT_TIMESTAMP WHERE id = ?",
             (uid,))
    _mode(app_module, 'reader', 'full')
    conn = _conn(app_module)
    outbox_id = email_letter.queue_letter(conn, uid, '2026-12-20', {'report': HOSTILE, 'source': 'assistant'})
    conn.commit()
    row = dict(conn.execute('SELECT * FROM email_outbox WHERE id = ?', (outbox_id,)).fetchone())
    conn.close()
    html = row['html_body']
    assert row['subject'] == 'Your week in Neural Log: Dec 14 to 20'
    assert '<img src=x' not in html and '&lt;img src=x onerror=alert(1)&gt;' in html
    assert '<b>steady</b>' not in html and '&lt;b&gt;steady&lt;/b&gt;' in html
    assert 'href="javascript' not in html
    assert '<a href="https://example.com/water"' in html
    assert '<strong>well</strong>' in html and '<li ' in html
    # Plain text is the letter as written.
    assert 'You slept **well** on most nights.' in row['text_body']
    assert '<img src=x onerror=alert(1)>' in row['text_body']


def test_the_template_edition_says_so(app_module, client):
    register(client, username='quiet')
    uid = _id(app_module, 'quiet')
    _execute(app_module, "UPDATE users SET email = 'q@example.com', email_verified_at = CURRENT_TIMESTAMP WHERE id = ?",
             (uid,))
    _mode(app_module, 'quiet', 'full')
    conn = _conn(app_module)
    email_letter.queue_letter(conn, uid, '2026-11-01', {'report': HOSTILE, 'source': 'template'})
    conn.commit()
    row = conn.execute("SELECT subject, text_body FROM email_outbox WHERE kind = 'weekly_letter'").fetchone()
    conn.close()
    assert row['subject'] == 'Your week in Neural Log: Oct 26 to Nov 1'
    assert 'printed from your records, no AI' in row['text_body']


def test_week_labels():
    assert email_letter.week_label('2026-12-20') == 'Dec 14 to 20'
    assert email_letter.week_label('2026-12-06') == 'Nov 30 to Dec 6'
    assert email_letter.week_of('2026-12-06') == 'November 30'
