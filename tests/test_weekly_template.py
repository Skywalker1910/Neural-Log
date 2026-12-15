"""Sparse weeks get a template edition, printed without calling the AI."""
import pytest

import weekly_template
from assistant import config, usage, weekly
from conftest import register
from test_weekly_posts import END, provider


def day(date, **values):
    base = {'date': date, 'calories': None, 'protein_g': None, 'sessions': 0, 'sets': 0, 'volume': 0,
            'sleep_minutes': None, 'water_ml': None, 'steps': None, 'mood': None, 'study_minutes': 0}
    return {**base, **values}


WEEK = [f'2026-09-{14 + offset}' for offset in range(7)]


def snapshot(days, previous=None):
    return {'start': WEEK[0], 'end': WEEK[-1], 'days': days, 'previous_days': previous or [day(d) for d in WEEK]}


@pytest.fixture
def quiet_reader(client, app_module, monkeypatch):
    """An account that existed all week and recorded nothing."""
    register(client, username='quiet_reader')
    conn = app_module.get_db_connection()
    conn.execute("UPDATE users SET created_at = '2026-01-01 00:00:00' WHERE username = 'quiet_reader'")
    conn.commit()
    conn.close()
    return client


# --- the template itself ------------------------------------------------------

def test_three_recorded_days_is_the_line():
    assert weekly_template.is_sparse([day(d) for d in WEEK])
    two = [day(d, sleep_minutes=420) if i < 2 else day(d) for i, d in enumerate(WEEK)]
    three = [day(d, sleep_minutes=420) if i < 3 else day(d) for i, d in enumerate(WEEK)]
    assert weekly_template.is_sparse(two)
    assert not weekly_template.is_sparse(three)


def test_a_quiet_week_is_a_short_valid_edition():
    report = weekly_template.build(snapshot([day(d) for d in WEEK]))
    weekly.validate(report)
    assert report['title'] == 'A quiet week on the record'
    assert 'Sep 14 to Sep 20' in report['summary']
    assert report['strengths'][0]['title'] == 'A clean page'
    assert [step['workspace'] for step in report['next_steps']] == ['lifestyle', 'nutrition', 'training']
    assert 'without the AI assistant' in report['coverage_note']


def test_a_quiet_week_after_an_active_one_says_so():
    previous = [day(d, steps=6000) for d in WEEK[:4]] + [day(d) for d in WEEK[4:]]
    report = weekly_template.build(snapshot([day(d) for d in WEEK], previous))
    assert report['strengths'][0]['body'].startswith('The week before, you recorded something on 4 of 7 days')


def test_a_sparse_week_lists_what_was_recorded_and_what_was_not():
    days = [day(d) for d in WEEK]
    days[1] = day(WEEK[1], sessions=1, sets=12, sleep_minutes=450)
    days[4] = day(WEEK[4], sleep_minutes=390, calories=2100.0, protein_g=120.0)
    report = weekly_template.build(snapshot(days))
    weekly.validate(report)
    assert report['title'] == 'Two days on the record'
    assert 'Tuesday, Sep 15 and Friday, Sep 18' in report['summary']
    assert [item['title'] for item in report['strengths']] == [
        'Training on the record', 'Meals on the record', 'Sleep on the record']
    assert report['strengths'][0]['body'] == '1 session with 12 working sets.'
    assert report['strengths'][2]['body'] == '2 nights recorded, averaging 7h 00m.'
    assert 'steps or water and learning' in report['opportunities'][0]['body']
    assert [step['workspace'] for step in report['next_steps']] == ['lifestyle', 'learning']


# --- through the Feed ---------------------------------------------------------

def test_quiet_week_template_needs_no_key_budget_or_ai(quiet_reader, monkeypatch):
    fake = provider(monkeypatch)
    monkeypatch.setattr(config, 'is_configured', lambda: False)
    monkeypatch.setattr(usage, 'check_budget', lambda *args: (False, 'Budget reached'))
    response = quiet_reader.post('/api/feed/posts', json={'end': END})
    assert response.status_code == 201
    post = response.get_json()
    assert post['source'] == 'template'
    assert post['report']['title'] == 'A quiet week on the record'
    assert fake.requests == []
    assert quiet_reader.get('/api/feed/posts').get_json()['posts'] == [post]


def test_a_week_before_the_account_existed_has_nothing_to_report(client, monkeypatch):
    register(client, username='newcomer')
    fake = provider(monkeypatch)
    assert client.post('/api/feed/posts', json={'end': END}).status_code == 422
    assert fake.requests == []


def test_a_sparse_week_is_templated_until_there_is_enough_for_the_ai(client, monkeypatch):
    register(client, username='sparse_reader')
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    fake = provider(monkeypatch)
    client.post('/api/sleep', json={'date': '2026-09-18', 'duration_minutes': 480})
    first = client.post('/api/feed/posts', json={'end': END}).get_json()
    assert (first['source'], first['report']['title']) == ('template', 'One day on the record')
    assert fake.requests == []

    for date in ('2026-09-16', '2026-09-17'):
        client.post('/api/sleep', json={'date': date, 'duration_minutes': 480})
    updated = client.post('/api/feed/posts', json={'end': END, 'refresh': True})
    assert updated.status_code == 201
    assert updated.get_json()['id'] == first['id']
    assert updated.get_json()['source'] == 'assistant'
    assert len(fake.requests) == 1


def test_written_reviews_say_they_came_from_the_assistant(client, monkeypatch):
    register(client, username='full_reader')
    monkeypatch.setattr(config, 'is_configured', lambda: True)
    provider(monkeypatch)
    for date in ('2026-09-16', '2026-09-17', '2026-09-18'):
        client.post('/api/sleep', json={'date': date, 'duration_minutes': 480})
    assert client.post('/api/feed/posts', json={'end': END}).get_json()['source'] == 'assistant'
