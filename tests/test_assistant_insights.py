"""Pulse's analytics tools and the read-back after saving.

The numbers Pulse quotes about trends are computed in assistant/insights.py, so
they are tested here the way any other arithmetic is: seeded rows in, exact
numbers out. The properties that matter most are the honesty rules:

- an unlogged day is missing, never a zero;
- every answer carries its range and its n;
- a correlation below the minimum number of paired days is "not enough data";
- nobody can read anybody else's numbers through any metric.

No model is called anywhere in this file.
"""
import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import assistant.agent as agent
import assistant.insights as insights
import assistant.readback as readback
import assistant.store as store
import assistant.tools as tools
from conftest import register

TODAY = '2026-12-17'


# --- seeding --------------------------------------------------------------------

def users(app_module, client):
    register(client, username='alice')
    register(client, username='mallory')
    conn = app_module.get_db_connection()
    ids = {row['username']: row['id'] for row in conn.execute('SELECT id, username FROM users')}
    return conn, ids['alice'], ids['mallory']


def ctx_for(conn, user_id):
    return tools.ToolContext(conn, user_id, today=TODAY)


def day(offset):
    """TODAY minus offset days, as ISO."""
    return (date.fromisoformat(TODAY) - timedelta(days=offset)).isoformat()


def make_food(conn, user_id):
    """A food with round numbers: per 100 g, 200 kcal, 10 protein, 30 carbs, 5 fat."""
    slug = f'test-food-{user_id}'
    row = conn.execute('SELECT id FROM foods WHERE slug = ?', (slug,)).fetchone()
    if row:
        return row['id']
    return conn.execute(
        "INSERT INTO foods (name, slug, user_id, source, kcal_per_100g, protein_per_100g, "
        "                   carbs_per_100g, fat_per_100g) VALUES (?, ?, ?, 'custom', 200, 10, 30, 5)",
        (f'Test food {user_id}', slug, user_id),
    ).lastrowid


def an_exercise(conn):
    return conn.execute('SELECT id FROM exercises WHERE user_id IS NULL ORDER BY id LIMIT 1').fetchone()['id']


def seed_day(conn, user_id, on, scale=1.0):
    """One of every metric on one day, scaled so two people's days differ."""
    food = make_food(conn, user_id)
    conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                 (user_id, on, int(420 * scale)))
    conn.execute("INSERT INTO food_entries (user_id, date, meal, food_id, grams) VALUES (?, ?, 'lunch', ?, ?)",
                 (user_id, on, food, 150 * scale))
    conn.execute('INSERT INTO workout_sessions (user_id, date, name, total_volume, total_sets) VALUES (?, ?, ?, ?, 10)',
                 (user_id, on, 'Lift', 1000 * scale))
    conn.execute('INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                 (user_id, on, int(45 * scale)))
    conn.execute('INSERT INTO lifestyle_days (user_id, date, water_ml, steps, mood, energy) VALUES (?, ?, ?, ?, ?, ?)',
                 (user_id, on, int(2000 * scale), int(8000 * scale), 4, 3))
    conn.execute("INSERT INTO body_measurements (user_id, date, metric, value, unit) VALUES (?, ?, 'weight', ?, 'kg')",
                 (user_id, on, 80 * scale))
    conn.execute('INSERT INTO daily_xp (user_id, date, base_xp, streak_multiplier_pct, total_xp) VALUES (?, ?, 100, 0, ?)',
                 (user_id, on, int(120 * scale)))
    conn.commit()


EXPECTED = {
    'sleep_hours': 7.0, 'kcal': 300, 'protein_g': 15, 'carbs_g': 45, 'fat_g': 7.5,
    'training_volume_kg': 1000, 'workouts': 1, 'study_minutes': 45, 'steps': 8000,
    'water_ml': 2000, 'mood': 4, 'energy': 3, 'weight_kg': 80, 'xp': 120,
}


# --- every metric reads its real source --------------------------------------------

def test_every_metric_is_covered_by_this_suite():
    assert set(EXPECTED) == set(insights.METRICS)


@pytest.mark.parametrize('metric', sorted(EXPECTED))
def test_each_metric_reads_its_source(app_module, client, metric):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))

    daily = insights.daily_values(conn, alice, metric, date.fromisoformat(day(5)), date.fromisoformat(TODAY))

    assert daily == {day(1): pytest.approx(EXPECTED[metric])}


def test_weight_entered_in_pounds_is_read_in_kilograms(app_module, client):
    conn, alice, _ = users(app_module, client)
    conn.execute("INSERT INTO body_measurements (user_id, date, metric, value, unit) VALUES (?, ?, 'weight', 176, 'lb')",
                 (alice, day(0)))
    conn.commit()

    daily = insights.daily_values(conn, alice, 'weight_kg', date.fromisoformat(day(1)), date.fromisoformat(TODAY))

    assert daily[day(0)] == pytest.approx(79.83, abs=0.01)


# --- missing is not zero -------------------------------------------------------------

def test_unlogged_days_are_missing_not_zero(app_module, client):
    conn, alice, _ = users(app_module, client)
    conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, 480)', (alice, day(2)))
    conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, 360)', (alice, day(6)))
    conn.commit()

    result = insights.trend(conn, alice, TODAY, 'sleep_hours', day(9), TODAY, 'day')

    # Seven hours across the two logged nights - not 1.4 h across ten.
    assert result['mean'] == 7.0
    assert result['days'] == 10 and result['observed_days'] == 2 and result['missing_days'] == 8
    values = {point['x']: point['value'] for point in result['points']}
    assert values[day(2)] == 8.0 and values[day(6)] == 6.0
    assert [value for key, value in values.items() if key not in (day(2), day(6))] == [None] * 8
    assert result['chart']['missing_days'] == 8 and result['chart']['observed_days'] == 2
    assert '2 of 10 days' in result['summary'] and 'not counted as zero' in result['summary']


def test_nothing_logged_is_reported_as_no_data(app_module, client):
    conn, alice, _ = users(app_module, client)

    result = insights.trend(conn, alice, TODAY, 'mood', None, None, 'day')

    assert result['enough_data'] is False and result['chart'] is None
    assert result['observed_days'] == 0 and 'No mood logged' in result['summary']


def test_weekly_buckets_sum_totals_and_average_averages(app_module, client):
    conn, alice, _ = users(app_module, client)
    # 2026-12-14 is a Monday. Two study days and two nights in that week.
    for on, minutes, sleep in (('2026-12-14', 30, 420), ('2026-12-15', 60, 480)):
        conn.execute('INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                     (alice, on, minutes))
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                     (alice, on, sleep))
    conn.commit()

    study = insights.trend(conn, alice, TODAY, 'study_minutes', '2026-12-07', TODAY, 'week')
    sleep = insights.trend(conn, alice, TODAY, 'sleep_hours', '2026-12-07', TODAY, 'week')

    assert [(p['x'], p['value'], p['observed_days']) for p in study['points']] == [
        ('2026-12-07', None, 0), ('2026-12-14', 90, 2)]
    assert sleep['points'][1]['value'] == 7.5
    assert study['total'] == 90 and study['chart']['type'] == 'bar'
    assert sleep['chart']['type'] == 'line'


def test_a_monthly_bucket_labels_by_month(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, '2026-11-20')
    seed_day(conn, alice, '2026-12-02')

    result = insights.trend(conn, alice, TODAY, 'kcal', '2026-11-01', TODAY, 'month')

    assert [(p['label'], p['value']) for p in result['points']] == [('Nov 2026', 300), ('Dec 2026', 300)]


def test_a_trend_slope_needs_enough_days(app_module, client):
    conn, alice, _ = users(app_module, client)
    for offset in range(5):
        conn.execute('INSERT INTO lifestyle_days (user_id, date, steps) VALUES (?, ?, ?)',
                     (alice, day(offset), 1000 * (5 - offset)))
    conn.commit()
    few = insights.trend(conn, alice, TODAY, 'steps', day(9), TODAY)
    assert few['change_per_week'] is None

    for offset in range(5, 10):
        conn.execute('INSERT INTO lifestyle_days (user_id, date, steps) VALUES (?, ?, ?)',
                     (alice, day(offset), 1000 * (5 - offset) + 20000))
    conn.commit()
    enough = insights.trend(conn, alice, TODAY, 'steps', day(9), TODAY)
    assert enough['change_per_week'] is not None


# --- input validation and range caps --------------------------------------------------

def test_a_range_over_366_days_is_refused(app_module, client):
    conn, alice, _ = users(app_module, client)
    insights.trend(conn, alice, TODAY, 'kcal', day(365), TODAY)  # 366 days: fine
    with pytest.raises(tools.ToolError, match='366'):
        insights.trend(conn, alice, TODAY, 'kcal', day(366), TODAY)
    with pytest.raises(tools.ToolError, match='366'):
        insights.correlation(conn, alice, TODAY, 'kcal', 'mood', 0, day(400), TODAY)
    with pytest.raises(tools.ToolError, match='366'):
        insights.compare(conn, alice, TODAY, 'kcal', day(400), TODAY, day(7), TODAY)


@pytest.mark.parametrize('call, message', [
    (lambda c, u: insights.trend(c, u, TODAY, 'happiness'), 'Unknown metric'),
    (lambda c, u: insights.trend(c, u, TODAY, 'kcal', 'last week'), 'not a date'),
    (lambda c, u: insights.trend(c, u, TODAY, 'kcal', '2026-12-10', '2026-12-01'), 'after the end'),
    (lambda c, u: insights.trend(c, u, TODAY, 'kcal', '2027-01-01', None), 'after the end'),
    (lambda c, u: insights.trend(c, u, TODAY, 'kcal', None, None, 'year'), 'bucket'),
    (lambda c, u: insights.correlation(c, u, TODAY, 'kcal', 'mood', 4), 'lag_days'),
    (lambda c, u: insights.correlation(c, u, TODAY, 'kcal', 'mood', -1), 'lag_days'),
    (lambda c, u: insights.correlation(c, u, TODAY, 'kcal', 'mood', '1'), 'lag_days'),
    (lambda c, u: insights.correlation(c, u, TODAY, 'mood', 'mood', 0), 'two different'),
    (lambda c, u: insights.compare(c, u, TODAY, 'kcal', None, TODAY, day(7), TODAY), 'start and an end'),
    (lambda c, u: insights.records(c, u, TODAY, 'everything'), 'kind'),
])
def test_bad_input_is_refused_with_a_reason(app_module, client, call, message):
    conn, alice, _ = users(app_module, client)
    with pytest.raises(tools.ToolError, match=message):
        call(conn, alice)


def test_a_future_end_is_pulled_back_to_today(app_module, client):
    conn, alice, _ = users(app_module, client)
    result = insights.trend(conn, alice, TODAY, 'kcal', day(6), '2027-03-01')
    assert result['to'] == TODAY and result['days'] == 7


# --- compare_periods --------------------------------------------------------------------

def test_compare_reports_both_periods_and_the_difference(app_module, client):
    conn, alice, _ = users(app_module, client)
    for offset in (1, 2):
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, 480)', (alice, day(offset)))
    for offset in (8, 9, 10):
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, 420)', (alice, day(offset)))
    conn.commit()

    result = insights.compare(conn, alice, TODAY, 'sleep_hours', day(6), TODAY, day(13), day(7))

    assert result['period_a']['value'] == 8.0 and result['period_a']['observed_days'] == 2
    assert result['period_b']['value'] == 7.0 and result['period_b']['observed_days'] == 3
    assert result['difference_a_minus_b'] == 1.0
    assert result['percent_change_from_b'] == pytest.approx(14.3)
    assert result['enough_data'] is True
    assert '2 of 7 days logged' in result['summary'] and '3 of 7 days logged' in result['summary']
    assert result['chart']['type'] == 'bar' and len(result['chart']['series'][0]['points']) == 2


def test_compare_with_an_empty_period_is_not_enough_data(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))

    result = insights.compare(conn, alice, TODAY, 'kcal', day(6), TODAY, day(13), day(7))

    assert result['enough_data'] is False
    assert result['difference_a_minus_b'] is None and result['percent_change_from_b'] is None
    assert result['period_b']['value'] is None  # not 0
    assert result['chart'] is None and result['summary'].startswith('Not enough data')


def test_totals_over_unequal_periods_compare_per_day(app_module, client):
    conn, alice, _ = users(app_module, client)
    conn.execute('INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, 70)', (alice, day(1)))
    conn.execute('INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, 140)', (alice, day(20)))
    conn.commit()

    result = insights.compare(conn, alice, TODAY, 'study_minutes', day(6), TODAY, day(33), day(7))

    assert result['compared_on'] == 'total per calendar day'
    assert result['period_a']['compared_value'] == 10  # 70 min / 7 days
    assert result['period_b']['compared_value'] == 5   # 140 min / 27 days, rounded


# --- correlate ---------------------------------------------------------------------------

def seed_pairs(conn, user_id, count, mood_for, lag=0):
    """`count` nights of sleep with a mood `lag` days later."""
    for index in range(count):
        night = day(index + lag + 1)
        minutes = 360 + index * 10
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                     (user_id, night, minutes))
        conn.execute('INSERT INTO lifestyle_days (user_id, date, mood) VALUES (?, ?, ?)',
                     (user_id, day(index + 1), mood_for(index)))
    conn.commit()


def test_thirteen_paired_days_is_not_enough(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_pairs(conn, alice, 13, lambda index: 1 + index % 5)

    result = insights.correlation(conn, alice, TODAY, 'sleep_hours', 'mood')

    assert result['enough_data'] is False and result['n'] == 13 and result['min_pairs'] == 14
    assert 'spearman' not in result and result['chart'] is None
    assert result['summary'].startswith('Not enough data')


def test_fourteen_paired_days_give_an_answer_with_n(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_pairs(conn, alice, 14, lambda index: min(5, 1 + index // 3))

    result = insights.correlation(conn, alice, TODAY, 'sleep_hours', 'mood')

    assert result['enough_data'] is True and result['n'] == 14
    assert result['spearman'] > 0.9 and result['strength'] == 'strong' and result['direction'] == 'positive'
    assert 'not proof' in result['summary'] and '14 days' in result['summary']
    assert 'cause' not in result['summary'].replace('not proof that one causes the other', '')
    assert [group['n'] for group in result['groups_by_a']] == [5, 4, 5]
    assert result['chart']['type'] == 'bar' and len(result['chart']['series'][0]['points']) == 3


def test_a_lag_pairs_each_day_with_a_later_one(app_module, client):
    conn, alice, _ = users(app_module, client)
    # Sleep on day d, mood on day d+1 rises with it; same-day pairs barely exist.
    for index in range(20):
        night = day(2 * index + 2)
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, ?)',
                     (alice, night, 360 + index * 10))
        conn.execute('INSERT INTO lifestyle_days (user_id, date, mood) VALUES (?, ?, ?)',
                     (alice, day(2 * index + 1), 1 + (19 - index) // 4))
    conn.commit()

    same_day = insights.correlation(conn, alice, TODAY, 'sleep_hours', 'mood', 0)
    next_day = insights.correlation(conn, alice, TODAY, 'sleep_hours', 'mood', 1)

    assert same_day['n'] == 0 and same_day['enough_data'] is False
    assert next_day['n'] == 20 and next_day['direction'] == 'negative'
    assert 'the next day' in next_day['summary']


def test_a_metric_that_never_changes_relates_to_nothing(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_pairs(conn, alice, 15, lambda index: 3)

    result = insights.correlation(conn, alice, TODAY, 'sleep_hours', 'mood')

    assert result['spearman'] is None and result['strength'] == 'none'


@pytest.mark.parametrize('rho, label', [
    (0.0, 'no clear relationship'), (0.09, 'no clear relationship'), (-0.1, 'weak'), (0.29, 'weak'),
    (0.3, 'moderate'), (-0.49, 'moderate'), (0.5, 'strong'), (-0.95, 'strong'), (None, 'none'),
])
def test_strength_labels(rho, label):
    assert insights.strength_label(rho) == label


def test_spearman_handles_ties():
    assert insights.spearman([1, 2, 2, 3], [10, 20, 20, 30]) == pytest.approx(1.0)
    assert insights._ranks([5, 1, 5, 3]) == [3.5, 1.0, 3.5, 2.0]


# --- records -------------------------------------------------------------------------

def test_lift_records_rank_by_kilograms_not_raw_numbers(app_module, client):
    conn, alice, _ = users(app_module, client)
    first, second = [row['id'] for row in conn.execute(
        'SELECT id FROM exercises WHERE user_id IS NULL ORDER BY id LIMIT 2')]
    session = conn.execute("INSERT INTO workout_sessions (user_id, date) VALUES (?, ?)", (alice, day(3))).lastrowid
    conn.execute("INSERT INTO exercise_sets (session_id, exercise_id, weight, weight_unit, reps) VALUES (?, ?, 135, 'lb', 5)",
                 (session, first))
    conn.execute("INSERT INTO exercise_sets (session_id, exercise_id, weight, weight_unit, reps) VALUES (?, ?, 100, 'kg', 3)",
                 (session, second))
    conn.execute("INSERT INTO exercise_sets (session_id, exercise_id, weight, weight_unit, reps, is_warmup) "
                 "VALUES (?, ?, 300, 'kg', 1, 1)", (session, first))
    conn.commit()

    result = insights.records(conn, alice, TODAY, 'lifts')

    lifts = result['heaviest_sets']
    assert [lift['weight_kg'] for lift in lifts] == [100.0, 61.2]  # warm-up ignored, lb converted
    assert lifts[1]['unit'] == 'lb' and lifts[1]['weight'] == 135
    assert result['chart']['type'] == 'bar' and result['chart']['unit'] == 'kg'


def test_streak_records_say_when(app_module, client):
    conn, alice, _ = users(app_module, client)
    for offset in [0, 1, 10, 11, 12, 13, 20]:
        conn.execute("INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, 'checklist')",
                     (alice, day(offset)))
    conn.commit()

    streaks = insights.records(conn, alice, TODAY, 'streaks')['streaks']

    assert streaks['longest_checkin_streak'] == {'days': 4, 'from': day(13), 'to': day(10)}
    assert streaks['current_checkin_streak_days'] == 2
    assert streaks['checkin_days_total'] == 7


def test_best_sleep_week_needs_four_nights(app_module, client):
    conn, alice, _ = users(app_module, client)
    # Week of 2026-12-14: two long nights only. Week of 2026-12-07: four decent ones.
    for on, minutes in (('2026-12-14', 600), ('2026-12-15', 600),
                        ('2026-12-07', 450), ('2026-12-08', 450), ('2026-12-09', 450), ('2026-12-10', 450)):
        conn.execute('INSERT INTO sleep_entries (user_id, date, duration_minutes) VALUES (?, ?, ?)', (alice, on, minutes))
    conn.commit()

    sleep = insights.records(conn, alice, TODAY, 'sleep')['sleep']

    assert sleep['best_week_average'] == {'week_of': '2026-12-07', 'value': 7.5, 'unit': 'h', 'logged_days': 4}
    assert sleep['longest_night']['value'] == 10.0 and sleep['nights_logged'] == 6


def test_all_records_on_an_empty_account_are_empty_not_zero(app_module, client):
    conn, alice, _ = users(app_module, client)

    result = insights.records(conn, alice, TODAY, 'all')

    assert result['heaviest_sets'] == [] and result['chart'] is None
    assert result['sleep']['longest_night'] is None and result['study']['biggest_day'] is None
    assert result['streaks']['longest_checkin_streak']['days'] == 0


# --- isolation --------------------------------------------------------------------------

def test_alice_cannot_read_mallorys_numbers_through_any_metric(app_module, client):
    conn, alice, mallory = users(app_module, client)
    for offset in range(20):
        seed_day(conn, mallory, day(offset), scale=1 + offset / 10)
    for offset in range(20):
        conn.execute("INSERT INTO activities (user_id, date, activity_name) VALUES (?, ?, 'x')", (mallory, day(offset)))
    exercise = an_exercise(conn)
    session = conn.execute('SELECT id FROM workout_sessions WHERE user_id = ? LIMIT 1', (mallory,)).fetchone()['id']
    conn.execute("INSERT INTO exercise_sets (session_id, exercise_id, weight, reps) VALUES (?, ?, 200, 1)",
                 (session, exercise))
    conn.commit()

    for metric in insights.METRICS:
        assert insights.trend(conn, alice, TODAY, metric, day(30), TODAY)['observed_days'] == 0, metric
        assert insights.compare(conn, alice, TODAY, metric, day(6), TODAY, day(13), day(7))['enough_data'] is False
        other = 'mood' if metric != 'mood' else 'kcal'
        assert insights.correlation(conn, alice, TODAY, metric, other)['n'] == 0, metric
        # And mallory does see her own, so the zero above is isolation, not a broken query.
        assert insights.trend(conn, mallory, TODAY, metric, day(30), TODAY)['observed_days'] == 20, metric

    mine = insights.records(conn, alice, TODAY, 'all')
    assert mine['heaviest_sets'] == [] and mine['streaks']['checkin_days_total'] == 0
    assert mine['xp']['best_day'] is None and mine['training']['sessions_logged'] == 0
    assert insights.records(conn, mallory, TODAY, 'lifts')['heaviest_sets'][0]['weight_kg'] == 200


def test_the_tools_use_the_context_user_and_nothing_the_model_says(app_module, client):
    """There is no user parameter to forge: the schema is closed."""
    for name in ('get_trend', 'compare_periods', 'correlate', 'get_records'):
        spec = tools.TOOLS[name]
        assert spec['writes'] is False
        assert not any('user' in key for key in spec['parameters']['properties'])


# --- the tool wrappers and the chart ----------------------------------------------------------

def test_the_chart_goes_to_the_context_and_the_model_gets_numbers(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))
    ctx = ctx_for(conn, alice)

    out = tools.TOOLS['get_trend']['handler'](ctx, metric='kcal', start=None, end=None, bucket=None)

    assert out['mean'] == 300 and out['observed_days'] == 1 and out['days'] == 30
    assert isinstance(out['chart'], str)  # a note, not the spec
    [chart] = ctx.charts
    assert chart['id'] == 'chart-1' and chart['type'] == 'line' and chart['unit'] == 'kcal'
    assert chart['range'] == {'from': day(29), 'to': TODAY, 'days': 30}
    assert len(chart['series'][0]['points']) == 30 and chart['summary'] == out['summary']
    json.dumps(chart)  # it travels as JSON


def test_long_series_are_summarised_for_the_model_but_drawn_in_full(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))
    ctx = ctx_for(conn, alice)

    out = tools.TOOLS['get_trend']['handler'](ctx, metric='kcal', start=day(89), end=None, bucket='day')

    assert out['points'] is None and out['points_note']
    assert len(ctx.charts[0]['series'][0]['points']) == 90


def test_at_most_three_charts_a_turn(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))
    ctx = ctx_for(conn, alice)

    outs = [tools.TOOLS['get_trend']['handler'](ctx, metric=metric, start=None, end=None, bucket=None)
            for metric in ('kcal', 'protein_g', 'carbs_g', 'fat_g')]

    assert len(ctx.charts) == 3 and outs[3]['chart'] is None


def test_the_done_event_carries_the_charts(app_module, client):
    conn, alice, _ = users(app_module, client)
    seed_day(conn, alice, day(1))

    def turn(text='', calls=()):
        return SimpleNamespace(output=list(calls), output_text=text,
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                                                     input_tokens_details=SimpleNamespace(cached_tokens=0)))

    script = [
        turn(calls=[SimpleNamespace(type='function_call', name='get_trend', call_id='c1',
                                    arguments=json.dumps({'metric': 'sleep_hours', 'start': None,
                                                          'end': None, 'bucket': None}))]),
        turn(text='You averaged 7 h on the 1 night you logged in the last 30 days.'),
    ]
    fake = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: script.pop(0)))

    events = list(agent.run_turn(conn, alice, [], 'how has my sleep been?', client=fake, today=TODAY))
    done = next(event for event in events if event['type'] == 'done')

    assert [chart['metric'] for chart in done['charts']] == ['sleep_hours']
    assert done['reply'].startswith('You averaged')


def test_a_reply_without_analytics_has_no_charts(app_module, client):
    conn, alice, _ = users(app_module, client)
    fake = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: SimpleNamespace(
        output=[], output_text='Hello.',
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, input_tokens_details=None))))

    done = next(event for event in agent.run_turn(conn, alice, [], 'hi', client=fake, today=TODAY)
                if event['type'] == 'done')

    assert done['charts'] == []


def test_the_prompt_states_the_honesty_rules():
    prompt = agent.SYSTEM_PROMPT
    assert 'get_trend' in prompt and 'never a cause' in prompt and 'not enough data' in prompt


# --- read-back after saving --------------------------------------------------------------------

def apply_now(conn, user_id, actions):
    conversation = store.open_conversation(conn, user_id)
    proposal = store.create_applied(conn, user_id, conversation, actions)
    return store.apply(conn, user_id, proposal, today=TODAY)


def a_food(conn):
    return conn.execute("SELECT id, name FROM foods WHERE user_id IS NULL AND name LIKE '%Oat%' LIMIT 1").fetchone()


def test_a_saved_meal_reports_what_was_stored(app_module, client):
    conn, alice, _ = users(app_module, client)
    oats = a_food(conn)

    result = apply_now(conn, alice, [{'type': 'meal', 'summary': 'Breakfast: oats', 'date': day(0),
                                      'meal': 'breakfast',
                                      'items': [{'food_id': oats['id'], 'name': 'Oats', 'grams': 80}]}])

    [action] = result['actions']
    assert result['warnings'] == [] and action['warning'] is None
    assert action['stored_summary'] == f'Breakfast on {day(0)}: {oats["name"]} 80 g'


def test_lifestyle_reads_back_the_merged_row(app_module, client):
    """Steps typed this morning survive a chat about water, and the read-back says so."""
    conn, alice, _ = users(app_module, client)
    conn.execute('INSERT INTO lifestyle_days (user_id, date, steps) VALUES (?, ?, 9000)', (alice, day(0)))
    conn.commit()

    result = apply_now(conn, alice, [{'type': 'lifestyle', 'summary': 'Water', 'date': day(0), 'water_ml': 1500}])

    [action] = result['actions']
    assert action['warning'] is None
    assert action['stored_summary'] == f'{day(0)}: water ml 1500, steps 9000'


def test_sleep_reads_back_the_worked_out_duration(app_module, client):
    conn, alice, _ = users(app_module, client)

    result = apply_now(conn, alice, [{'type': 'sleep', 'summary': 'Sleep', 'date': day(0),
                                      'bedtime': '23:30', 'wake_time': '07:00'}])

    assert result['actions'][0]['stored_summary'] == f'Sleep on {day(0)}: 7 h 30 min, 23:30 to 07:00'
    assert result['warnings'] == []


def test_a_mismatch_between_asked_and_stored_is_surfaced(app_module, client, monkeypatch):
    conn, alice, _ = users(app_module, client)
    oats = a_food(conn)
    original = tools._APPLIERS['meal']

    def halving(ctx, action, recompute):
        message = original(ctx, action, recompute)
        ctx.conn.execute('UPDATE food_entries SET grams = grams / 2 WHERE user_id = ?', (ctx.user_id,))
        ctx.conn.commit()
        return message

    monkeypatch.setitem(tools._APPLIERS, 'meal', halving)

    result = apply_now(conn, alice, [{'type': 'meal', 'summary': 'Breakfast: oats', 'date': day(0),
                                      'meal': 'breakfast',
                                      'items': [{'food_id': oats['id'], 'name': 'Oats', 'grams': 80}]}])

    [action] = result['actions']
    assert action['warning'] and 'asked for 80, stored 40' in action['warning']
    assert result['warnings'] == [action['warning']]
    assert action['stored_summary'].endswith('40 g')  # the truth, not the intention


def test_a_row_that_never_appeared_is_surfaced(app_module, client):
    conn, alice, _ = users(app_module, client)

    check = readback.read_back(conn, alice, {'type': 'study', 'duration_minutes': 30, 'date': day(0)},
                               {'created': {'learning_sessions': [999999]}})

    assert check['warning'] and check['mismatches'][0]['stored'] is None


def test_read_back_is_scoped_to_the_person(app_module, client):
    """A forged effect naming mallory's row reads nothing of hers."""
    conn, alice, mallory = users(app_module, client)
    row = conn.execute('INSERT INTO learning_sessions (user_id, date, duration_minutes) VALUES (?, ?, 50)',
                       (mallory, day(0))).lastrowid
    conn.commit()

    check = readback.read_back(conn, alice, {'type': 'study', 'duration_minutes': 50, 'date': day(0)},
                               {'created': {'learning_sessions': [row]}})

    assert check['stored_summary'] is None and check['warning']


def test_a_failed_read_back_does_not_fail_the_save(app_module, client, monkeypatch):
    conn, alice, _ = users(app_module, client)

    def broken(*args):
        raise RuntimeError('disk on fire')

    monkeypatch.setitem(readback._READERS, 'study', broken)
    result = apply_now(conn, alice, [{'type': 'study', 'summary': 'Study', 'date': day(0),
                                      'topic': 'Spanish', 'duration_minutes': 30}])

    assert result['failed'] is None and len(result['applied']) == 1
    assert 'could not be read back' in result['warnings'][0]


def test_the_applied_event_and_apply_endpoint_carry_warnings(app_module, client, monkeypatch):
    register(client)
    conn = app_module.get_db_connection()
    oats = a_food(conn)
    script = [
        SimpleNamespace(output=[SimpleNamespace(type='function_call', name='propose_meal', call_id='c1',
                                                arguments=json.dumps({'date': None, 'meal': 'breakfast',
                                                                      'items': [{'food_id': oats['id'],
                                                                                 'name': 'Oats', 'grams': 80}]}))],
                        output_text='', usage=None),
        SimpleNamespace(output=[], output_text='Adding oats.', usage=None),
    ]
    monkeypatch.setattr(agent, 'build_client',
                        lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: script.pop(0))))

    body = client.post('/api/assistant/chat', json={'message': 'oats for breakfast', 'auto_apply': True})
    events = [json.loads(line[6:]) for line in body.get_data(as_text=True).splitlines() if line.startswith('data: ')]

    applied = next(event for event in events if event['type'] == 'applied')
    assert applied['warnings'] == []
    assert applied['actions'][0]['stored_summary'].endswith('80 g')
    done = next(event for event in events if event['type'] == 'done')
    assert done['charts'] == []
