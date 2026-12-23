"""Pulse logs on the person's own date, and never on a future one.

The bug: at 8:09 PM in New York the server (UTC) was already on the next day,
and Pulse took the server's date as "today", so a lunch said in the evening
landed on tomorrow and did not show on the Nutrition page. Two fixes, both
checked here: "today" is the account's local date, and a log (a record of what
happened) cannot be dated after it. Plans and tasks still can.

No model is called in this file.
"""
from datetime import datetime as real_datetime, timezone

import pytest

import assistant.tools as tools
import time_zones
from conftest import register

TODAY = '2026-12-22'
TOMORROW = '2026-12-23'


def context(app_module, today=TODAY):
    return tools.ToolContext(app_module.get_db_connection(), 1, today=today)


def food_id(ctx, name='Oat'):
    return ctx.conn.execute('SELECT id FROM foods WHERE name LIKE ? LIMIT 1',
                            (f'%{name}%',)).fetchone()['id']


class _EveningInNewYork(real_datetime):
    """8:09 PM on Dec 22 in New York, which is 01:09 on Dec 23 in UTC."""

    @classmethod
    def now(cls, tz=None):
        moment = real_datetime(2026, 12, 23, 1, 9, tzinfo=timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)


@pytest.fixture
def new_york_evening(app_module, client, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    conn.execute("UPDATE users SET time_zone = 'America/New_York' WHERE id = 1")
    conn.commit()
    conn.close()
    monkeypatch.setattr(time_zones, 'datetime', _EveningInNewYork)


# --- today is the person's date --------------------------------------------------

def test_pulse_today_is_the_account_date_not_the_server_date(app_module, new_york_evening):
    import assistant_api

    with app_module.app.test_request_context('/api/assistant/chat'):
        from flask import session
        session['user_id'] = 1
        assert assistant_api._today() == TODAY


def test_a_tool_context_without_a_date_uses_the_account_date(app_module, new_york_evening):
    ctx = tools.ToolContext(app_module.get_db_connection(), 1)
    assert ctx.today == TODAY


def test_a_lunch_said_in_the_evening_lands_on_today(app_module, new_york_evening):
    ctx = tools.ToolContext(app_module.get_db_connection(), 1)
    tools.propose_meal(ctx, date=None, meal='lunch',
                       items=[{'food_id': food_id(ctx), 'name': 'Oats', 'grams': 80}])
    assert ctx.queued[0]['date'] == TODAY


# --- no future logs --------------------------------------------------------------

def test_a_meal_for_tomorrow_is_refused(app_module, client):
    register(client)
    ctx = context(app_module)
    with pytest.raises(tools.FutureLog) as error:
        tools.propose_meal(ctx, date=TOMORROW, meal='lunch',
                           items=[{'food_id': food_id(ctx), 'name': 'Oats', 'grams': 80}])
    assert 'has not happened yet' in str(error.value)
    assert ctx.queued == []


def test_a_meal_for_today_or_a_past_day_is_fine(app_module, client):
    register(client)
    ctx = context(app_module)
    for day in (TODAY, '2026-12-20'):
        tools.propose_meal(ctx, date=day, meal='lunch',
                           items=[{'food_id': food_id(ctx), 'name': 'Oats', 'grams': 80}])
    assert [entry['date'] for entry in ctx.queued] == [TODAY, '2026-12-20']


@pytest.mark.parametrize('propose, kwargs', [
    (tools.propose_sleep, {'bedtime': '23:00', 'wake_time': '07:00'}),
    (tools.propose_workout, {'name': 'Run', 'exercises': []}),
])
def test_other_logs_for_tomorrow_are_refused(app_module, client, propose, kwargs):
    register(client)
    ctx = context(app_module)
    with pytest.raises(tools.ToolError):
        propose(ctx, date=TOMORROW, **kwargs)
    assert ctx.queued == []


def test_a_task_due_tomorrow_is_still_allowed(app_module, client):
    """Plans are not logs."""
    register(client)
    ctx = context(app_module)
    tools.propose_tasks(ctx, tasks=[{'title': 'Revise chapter 3', 'due_date': TOMORROW,
                                     'priority': 2, 'goal_id': None}])
    assert ctx.queued[0]['tasks'][0]['due_date'] == TOMORROW


def test_applying_an_edited_card_dated_tomorrow_is_refused(app_module, client):
    """The person can change the date on the card, so apply checks again."""
    register(client)
    ctx = context(app_module)
    action = {'type': 'meal', 'date': TOMORROW, 'meal': 'lunch',
              'items': [{'food_id': food_id(ctx), 'name': 'Oats', 'grams': 80}]}
    with pytest.raises(tools.FutureLog):
        tools.apply_action(ctx, action)
    assert ctx.conn.execute('SELECT COUNT(*) AS n FROM food_entries').fetchone()['n'] == 0


def test_the_date_block_tells_the_model_the_rule():
    from assistant import context as pulse_context

    text = pulse_context.date_block(TODAY)
    assert 'Tuesday 2026-12-22' in text
    assert 'never on a future date' in text
