"""Questions about the trend, answered by arithmetic rather than by the model.

"Am I sleeping better?" used to be answered from whatever `get_day` happened to
return for the days the model thought to ask about. That is a language model
doing statistics by eye, and it fails in the ways you would expect: a week with
two logged nights reads as a bad week, a missing day reads as a zero, and two
numbers that moved together read as one causing the other.

So the sums, averages, trends and correlations are computed here, in SQL and
plain Python, and the model only chooses what to ask for and phrases the
answer. Four tools:

- `get_trend` - one metric over a range, bucketed by day, week or month;
- `compare_periods` - one metric, two ranges, the difference between them;
- `correlate` - two metrics over the same days, optionally lagged, with an
  honest strength label and a minimum-data rule;
- `get_records` - personal bests and longest streaks.

## The honesty rules, in code

**A day with nothing logged is missing, not zero.** The daily queries return a
row only for a day that has data, the same rule `analytics_api` follows, and
every answer reports `observed_days` next to `days` so "you averaged 7 h" can
always be read as "across the 9 nights you logged out of 30".

**Every number carries its range and its n.** Each result has a `summary`
sentence written here, not by the model, that states the dates, the count and
what was left out. The chart card shows the same sentence as its caption and
accessible label.

**"Not enough data" is an answer.** A correlation needs at least
`MIN_PAIRS` days where both metrics were logged; below that the tool says so
instead of producing a coefficient from noise.

**Nothing is causal.** A correlation is described as two things that tended to
move together in this person's logs, never as one causing the other.

## How the chart reaches the panel

Each tool builds a small chart spec (`type`, `series`, `unit`, the range, and
observed against missing days) and puts it on the tool context, where the agent
loop emits it in the `done` event next to `card`. The model is told a chart was
shown and gets the compact numbers; it never has to copy a series into its
reply, which would cost tokens and invite transcription errors.

## Why reuse `analytics_api.METRICS`

The Analytics page already decided what "calories on a day" and "sleep on a
day" mean, including the joins that keep an unsubmitted check-in from reading
as a zero. Answering the same question with a second query would let Pulse and
the page disagree about the same number. Metrics the page does not chart
(carbs, fat, workouts, mood, energy, weight) are defined here in the same
one-row-per-observed-day shape.
"""
import math
from datetime import date as _date, timedelta

import analytics_api
from scoring.units import POUNDS_TO_KG, weight_kg_sql

from .tools import ToolError, _obj, tool

#: The longest range one call may cover. A year and a day, so "this year" fits.
MAX_RANGE_DAYS = 366
#: Range used when the model gives no start date.
DEFAULT_TREND_DAYS = 30
DEFAULT_CORRELATION_DAYS = 90
#: Below this many paired days a correlation coefficient is mostly noise.
MIN_PAIRS = 14
#: Fewer observed days than this and a trend slope is not reported.
MIN_TREND_DAYS = 7
#: A turn that asks for more charts than this is asking for a dashboard.
MAX_CHARTS_PER_TURN = 3
#: Above this many points the model gets the summary, not the series.
MAX_POINTS_FOR_MODEL = 40

SUM, AVG = 'sum', 'avg'
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def _analytics_sql(key):
    return next(metric['sql'] for metric in analytics_api.METRICS if metric['key'] == key)


def _macro_sql(column):
    return ('SELECT food_entries.date AS date, '
            f'       SUM(foods.{column} * food_entries.grams / 100.0) AS value '
            'FROM food_entries JOIN foods ON foods.id = food_entries.food_id '
            'WHERE food_entries.user_id = ? AND food_entries.date BETWEEN ? AND ? '
            'GROUP BY food_entries.date')


def _feeling_sql(column):
    # 1-5 self-reports. A null is "not answered", which is missing, not a 0.
    return (f'SELECT date, {column} AS value FROM lifestyle_days '
            f'WHERE user_id = ? AND date BETWEEN ? AND ? AND {column} IS NOT NULL')


#: Every metric the tools can read. Each `sql` returns one row per day that has
#: data, `(date, value)`, for `(user_id, start, end)`. `aggregate` is how days
#: combine: sleep averages (nine hours over two nights is not "more sleep" than
#: eight over seven), training volume sums. `noun` is what one observed day is.
METRICS = {
    'sleep_hours': {
        'label': 'Sleep', 'unit': 'h', 'aggregate': AVG, 'precision': 1, 'accent': 'recovery',
        'scale': 1 / 60, 'noun': 'nights', 'sql': _analytics_sql('sleep_minutes'),
    },
    'kcal': {
        'label': 'Calories', 'unit': 'kcal', 'aggregate': AVG, 'precision': 0, 'accent': 'lifestyle',
        'noun': 'days with food logged', 'sql': _analytics_sql('calories'),
    },
    'protein_g': {
        'label': 'Protein', 'unit': 'g', 'aggregate': AVG, 'precision': 0, 'accent': 'lifestyle',
        'noun': 'days with food logged', 'sql': _analytics_sql('protein_g'),
    },
    'carbs_g': {
        'label': 'Carbs', 'unit': 'g', 'aggregate': AVG, 'precision': 0, 'accent': 'lifestyle',
        'noun': 'days with food logged', 'sql': _macro_sql('carbs_per_100g'),
    },
    'fat_g': {
        'label': 'Fat', 'unit': 'g', 'aggregate': AVG, 'precision': 0, 'accent': 'lifestyle',
        'noun': 'days with food logged', 'sql': _macro_sql('fat_per_100g'),
    },
    'training_volume_kg': {
        # total_volume is kept in kilograms on write (scoring/units.py).
        'label': 'Training volume', 'unit': 'kg', 'aggregate': SUM, 'precision': 0, 'accent': 'fitness',
        'noun': 'training days', 'sql': _analytics_sql('training_volume'),
    },
    'workouts': {
        'label': 'Workouts', 'unit': 'sessions', 'aggregate': SUM, 'precision': 0, 'accent': 'fitness',
        'noun': 'training days',
        'sql': 'SELECT date, COUNT(*) AS value FROM workout_sessions '
               'WHERE user_id = ? AND date BETWEEN ? AND ? GROUP BY date',
    },
    'study_minutes': {
        'label': 'Study time', 'unit': 'min', 'aggregate': SUM, 'precision': 0, 'accent': 'learning',
        'noun': 'study days', 'sql': _analytics_sql('study_minutes'),
    },
    'steps': {
        'label': 'Steps', 'unit': 'steps', 'aggregate': AVG, 'precision': 0, 'accent': 'fitness',
        'noun': 'days with steps logged', 'sql': _analytics_sql('steps'),
    },
    'water_ml': {
        'label': 'Water', 'unit': 'ml', 'aggregate': AVG, 'precision': 0, 'accent': 'recovery',
        'noun': 'days with water logged', 'sql': _analytics_sql('water_ml'),
    },
    'mood': {
        'label': 'Mood', 'unit': '/5', 'aggregate': AVG, 'precision': 1, 'accent': 'discipline',
        'domain': [1, 5], 'noun': 'days rated', 'sql': _feeling_sql('mood'),
    },
    'energy': {
        'label': 'Energy', 'unit': '/5', 'aggregate': AVG, 'precision': 1, 'accent': 'discipline',
        'domain': [1, 5], 'noun': 'days rated', 'sql': _feeling_sql('energy'),
    },
    'weight_kg': {
        # One weigh-in per date (UNIQUE); stored in the unit it was entered in.
        'label': 'Body weight', 'unit': 'kg', 'aggregate': AVG, 'precision': 1, 'accent': 'fitness',
        'noun': 'weigh-ins',
        'sql': "SELECT date, value * CASE WHEN LOWER(COALESCE(unit, 'kg')) "
               f"IN ('lb', 'lbs', 'pound', 'pounds') THEN {POUNDS_TO_KG} ELSE 1 END AS value "
               'FROM body_measurements '
               "WHERE user_id = ? AND date BETWEEN ? AND ? AND metric = 'weight'",
    },
    'xp': {
        'label': 'XP', 'unit': 'XP', 'aggregate': SUM, 'precision': 0, 'accent': 'discipline',
        'noun': 'days with XP', 'sql': _analytics_sql('xp'),
    },
}

METRIC_NAMES = list(METRICS)

HONESTY_NOTE = ('Days with nothing logged are missing, not zero, and are left out. State the '
                'date range and the number of logged days with any number you give.')


# --- small pieces ---------------------------------------------------------------

def _metric(name):
    spec = METRICS.get(name)
    if spec is None:
        raise ToolError(f'Unknown metric "{name}". Use one of: {", ".join(METRIC_NAMES)}.')
    return spec


def _parse(value, field):
    try:
        return _date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        raise ToolError(f'{field}: "{value}" is not a date. Use YYYY-MM-DD.') from None


def resolve_range(today, start, end, default_days):
    """(start, end) as dates, checked: ordered, not in the future, capped.

    An end after today is pulled back to today rather than refused, because
    "this week" on a Wednesday is a sensible question; the days that have not
    happened yet would otherwise all count as missing.
    """
    today = _parse(today, 'today')
    end_day = _parse(end, 'end') if end else today
    end_day = min(end_day, today)
    start_day = _parse(start, 'start') if start else end_day - timedelta(days=default_days - 1)
    if start_day > end_day:
        raise ToolError('The start date is after the end date (or in the future).')
    if (end_day - start_day).days + 1 > MAX_RANGE_DAYS:
        raise ToolError(f'That is more than {MAX_RANGE_DAYS} days. Ask for a shorter range, '
                        'or for several ranges one at a time.')
    return start_day, end_day


def daily_values(conn, user_id, metric, start, end):
    """{iso date: value} for the days this person has this metric logged.

    A date absent from the map was not logged. Nothing here fills it in.
    """
    spec = _metric(metric)
    scale = spec.get('scale', 1)
    rows = conn.execute(spec['sql'], (user_id, start.isoformat(), end.isoformat())).fetchall()
    return {row['date']: float(row['value']) * scale for row in rows if row['value'] is not None}


def _round(spec, value):
    if value is None:
        return None
    return round(value, spec['precision']) if spec['precision'] else int(round(value))


def _fmt(spec, value):
    if value is None:
        return 'no data'
    shown = f'{_round(spec, value):,}'
    unit = spec['unit']
    return f'{shown}{unit}' if unit.startswith('/') else f'{shown} {unit}'


def _aggregate(spec, values):
    if not values:
        return None
    total = sum(values)
    return total / len(values) if spec['aggregate'] == AVG else total


def _days(start, end):
    return (end - start).days + 1


def _short(day):
    return f'{MONTHS[day.month - 1]} {day.day}'


def _span(start, end):
    if start == end:
        return f'{_short(start)} {start.year}'
    year = '' if start.year == end.year else f' {start.year}'
    return f'{_short(start)}{year} to {_short(end)} {end.year}'


def _compact_span(start, end):
    """A short axis label: "Dec 4-10", "Nov 28-Dec 4"."""
    if start == end:
        return _short(start)
    if (start.year, start.month) == (end.year, end.month):
        return f'{_short(start)}-{end.day}'
    return f'{_short(start)}-{_short(end)}'


def _plural(count, word):
    return f'{count} {word}' if count == 1 else f'{count} {word}s'


def _bucket_key(day, bucket):
    if bucket == 'week':
        return day - timedelta(days=day.weekday())
    if bucket == 'month':
        return day.replace(day=1)
    return day


def _bucket_label(key, bucket):
    if bucket == 'week':
        return f'w/c {_short(key)}'
    if bucket == 'month':
        return f'{MONTHS[key.month - 1]} {key.year}'
    return _short(key)


def _emit(ctx, chart):
    """Put a chart on the context for the `done` event. False when over the cap."""
    charts = getattr(ctx, 'charts', None)
    if charts is None:
        charts = ctx.charts = []
    if chart is None or len(charts) >= MAX_CHARTS_PER_TURN:
        return False
    charts.append({**chart, 'id': f'chart-{len(charts) + 1}'})
    return True


def _for_model(ctx, result):
    """What the model reads: the numbers, not the chart's drawing instructions."""
    shown = _emit(ctx, result.get('chart'))
    out = {key: value for key, value in result.items() if key != 'chart'}
    out['chart'] = ('A chart of this is shown to the person under your reply. Do not repeat '
                    'the series; one or two sentences are enough.') if shown else None
    if len(out.get('points') or []) > MAX_POINTS_FOR_MODEL:
        out['points'] = None
        out['points_note'] = 'Too many points to list; use the summary figures.'
    return out


def chart_spec(*, type, title, metric, spec, start, end, observed, days, summary,
               points, bucket=None, unit=None, accent=None):
    """The shape the panel's chart card draws. See ChartSpec in frontend/src/api/assistant.ts."""
    return {
        'type': type,
        'title': title,
        'metric': metric,
        'unit': unit if unit is not None else spec['unit'],
        'accent': accent or spec['accent'],
        'domain': spec.get('domain'),
        'bucket': bucket,
        'range': {'from': start.isoformat(), 'to': end.isoformat(), 'days': days},
        'observed_days': observed,
        'missing_days': days - observed,
        'summary': summary,
        'series': [{'key': metric, 'label': spec['label'], 'points': points}],
    }


# --- get_trend -------------------------------------------------------------------

def _slope_per_week(daily):
    """Least-squares change per week across observed days. Descriptive only."""
    if len(daily) < MIN_TREND_DAYS:
        return None
    days = sorted(daily)
    origin = _date.fromisoformat(days[0])
    xs = [(_date.fromisoformat(day) - origin).days for day in days]
    ys = [daily[day] for day in days]
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mean_x) ** 2 for x in xs)
    if spread == 0:
        return None
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / spread * 7


def trend(conn, user_id, today, metric, start=None, end=None, bucket='day'):
    spec = _metric(metric)
    bucket = bucket or 'day'
    if bucket not in ('day', 'week', 'month'):
        raise ToolError('bucket is day, week or month.')
    start_day, end_day = resolve_range(today, start, end, DEFAULT_TREND_DAYS)
    daily = daily_values(conn, user_id, metric, start_day, end_day)
    days = _days(start_day, end_day)

    buckets = {}
    for offset in range(days):
        day = start_day + timedelta(days=offset)
        entry = buckets.setdefault(_bucket_key(day, bucket), {'days': 0, 'values': []})
        entry['days'] += 1
        if day.isoformat() in daily:
            entry['values'].append(daily[day.isoformat()])

    points = [
        {'x': key.isoformat(), 'label': _bucket_label(key, bucket),
         'value': _round(spec, _aggregate(spec, entry['values'])),
         'observed_days': len(entry['values']), 'days': entry['days']}
        for key, entry in sorted(buckets.items())
    ]

    values = list(daily.values())
    observed = len(values)
    span = _span(start_day, end_day)
    result = {
        'metric': metric, 'label': spec['label'], 'unit': spec['unit'], 'bucket': bucket,
        'from': start_day.isoformat(), 'to': end_day.isoformat(),
        'days': days, 'observed_days': observed, 'missing_days': days - observed,
        'aggregate': spec['aggregate'],
    }

    if not observed:
        result.update({
            'enough_data': False, 'points': points, 'chart': None,
            'summary': f'No {spec["label"].lower()} logged from {span}, so there is no trend to show.',
        })
        return result

    low_day = min(daily, key=daily.get)
    high_day = max(daily, key=daily.get)
    slope = _slope_per_week(daily)
    if spec['aggregate'] == AVG:
        headline = f'{spec["label"]} averaged {_fmt(spec, sum(values) / observed)}'
        result['mean'] = _round(spec, sum(values) / observed)
    else:
        headline = f'{spec["label"]} totalled {_fmt(spec, sum(values))}'
        result['total'] = _round(spec, sum(values))
        result['mean_per_logged_day'] = _round(spec, sum(values) / observed)
    summary = (f'{headline} across {observed} of {days} days logged ({span}). '
               f'{_plural(days - observed, "day")} had nothing logged and '
               f'{"is" if days - observed == 1 else "are"} left out, not counted as zero.')
    result.update({
        'enough_data': True,
        'lowest': {'date': low_day, 'value': _round(spec, daily[low_day])},
        'highest': {'date': high_day, 'value': _round(spec, daily[high_day])},
        # Not reported from fewer than MIN_TREND_DAYS observed days: a slope
        # through four points says more about the four days than the trend.
        'change_per_week': None if slope is None else round(slope, max(spec['precision'], 1)),
        'trend_note': ('Straight-line fit across logged days; describes the data, does not predict.'
                       if slope is not None else f'Fewer than {MIN_TREND_DAYS} logged days: no trend line.'),
        'points': points,
        'summary': summary,
    })
    result['chart'] = chart_spec(
        type='bar' if spec['aggregate'] == SUM else 'line',
        title=f'{spec["label"]} by {bucket}', metric=metric, spec=spec,
        start=start_day, end=end_day, observed=observed, days=days, summary=summary,
        bucket=bucket,
        points=[{'x': point['x'], 'label': point['label'], 'value': point['value']} for point in points],
    )
    return result


# --- compare_periods ---------------------------------------------------------------

def _period(conn, user_id, today, spec, metric, start, end, name):
    if not start or not end:
        raise ToolError(f'{name}: give both a start and an end date.')
    start_day, end_day = resolve_range(today, start, end, 7)
    daily = daily_values(conn, user_id, metric, start_day, end_day)
    values = list(daily.values())
    days = _days(start_day, end_day)
    value = _aggregate(spec, values)
    return {
        'from': start_day.isoformat(), 'to': end_day.isoformat(), 'days': days,
        'observed_days': len(values), 'missing_days': days - len(values),
        'value': _round(spec, value),
        '_raw': value, '_start': start_day, '_end': end_day,
    }


def compare(conn, user_id, today, metric, a_start, a_end, b_start, b_end):
    spec = _metric(metric)
    a = _period(conn, user_id, today, spec, metric, a_start, a_end, 'period a')
    b = _period(conn, user_id, today, spec, metric, b_start, b_end, 'period b')

    # Totals of periods of different lengths are not comparable; their daily
    # rate is. Averages are already per logged day.
    compared_on = 'average per logged day' if spec['aggregate'] == AVG else 'total'
    raw_a, raw_b = a['_raw'], b['_raw']
    if spec['aggregate'] == SUM and a['days'] != b['days']:
        compared_on = 'total per calendar day'
        raw_a = None if raw_a is None else raw_a / a['days']
        raw_b = None if raw_b is None else raw_b / b['days']

    enough = a['observed_days'] > 0 and b['observed_days'] > 0
    difference = pct = None
    if enough:
        difference = raw_a - raw_b
        pct = round(difference / raw_b * 100, 1) if raw_b else None

    def described(period, raw):
        return (f'{_fmt(spec, raw)} ({_span(period["_start"], period["_end"])}, '
                f'{period["observed_days"]} of {period["days"]} days logged)')

    if enough:
        summary = (f'{spec["label"]} ({compared_on}): {described(a, raw_a)} against '
                   f'{described(b, raw_b)}. Unlogged days are left out, not counted as zero.')
    else:
        empty = 'the first period' if not a['observed_days'] else 'the second period'
        summary = (f'Not enough data: nothing was logged for {spec["label"].lower()} in {empty}, '
                   'so the two cannot be compared.')

    def public(period, raw):
        out = {key: value for key, value in period.items() if not key.startswith('_')}
        out['compared_value'] = _round(spec, raw) if raw is not None else None
        return out

    result = {
        'metric': metric, 'label': spec['label'], 'unit': spec['unit'], 'compared_on': compared_on,
        'period_a': public(a, raw_a), 'period_b': public(b, raw_b),
        'enough_data': enough,
        'difference_a_minus_b': None if difference is None else round(difference, max(spec['precision'], 1)),
        'percent_change_from_b': pct,
        'summary': summary,
        'chart': None,
    }
    if enough:
        overall_start, overall_end = min(a['_start'], b['_start']), max(a['_end'], b['_end'])
        result['chart'] = chart_spec(
            type='bar', title=f'{spec["label"]}: two periods', metric=metric, spec=spec,
            start=overall_start, end=overall_end,
            observed=a['observed_days'] + b['observed_days'], days=a['days'] + b['days'],
            summary=summary,
            points=[
                {'x': period['_start'].isoformat(), 'label': _compact_span(period['_start'], period['_end']),
                 'value': _round(spec, raw)}
                for period, raw in ((b, raw_b), (a, raw_a))
            ],
        )
    return result


# --- correlate -----------------------------------------------------------------

def _pearson(xs, ys):
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    sx = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    sy = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / (sx * sy)


def _ranks(values):
    """Ranks from 1, ties sharing their average rank (what Spearman needs)."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        shared = (position + end) / 2 + 1
        for index in order[position:end + 1]:
            ranks[index] = shared
        position = end + 1
    return ranks


def spearman(xs, ys):
    return _pearson(_ranks(xs), _ranks(ys))


def strength_label(rho):
    """A plain-language label for |rho|. Conventional cut-offs, stated as such."""
    if rho is None:
        return 'none'
    size = abs(rho)
    if size < 0.1:
        return 'no clear relationship'
    if size < 0.3:
        return 'weak'
    if size < 0.5:
        return 'moderate'
    return 'strong'


def _thirds(pairs):
    """Split pairs (sorted by a) into three near-equal groups."""
    ordered = sorted(pairs, key=lambda pair: pair[0])
    n = len(ordered)
    cuts = [0, round(n / 3), round(2 * n / 3), n]
    return [ordered[cuts[index]:cuts[index + 1]] for index in range(3)]


def correlation(conn, user_id, today, metric_a, metric_b, lag_days=0, start=None, end=None):
    spec_a, spec_b = _metric(metric_a), _metric(metric_b)
    lag = 0 if lag_days is None else lag_days
    if not isinstance(lag, int) or isinstance(lag, bool) or not 0 <= lag <= 3:
        raise ToolError('lag_days is a whole number from 0 to 3.')
    if metric_a == metric_b and lag == 0:
        raise ToolError('Pick two different metrics, or the same one with a lag.')
    start_day, end_day = resolve_range(today, start, end, DEFAULT_CORRELATION_DAYS)
    a = daily_values(conn, user_id, metric_a, start_day, end_day)
    b = daily_values(conn, user_id, metric_b, start_day, end_day)

    pairs = []
    for day, value in a.items():
        later = (_date.fromisoformat(day) + timedelta(days=lag)).isoformat()
        if later in b:
            pairs.append((value, b[later], day))
    n = len(pairs)
    span = _span(start_day, end_day)
    when = 'the same day' if lag == 0 else ('the next day' if lag == 1 else f'{lag} days later')

    result = {
        'metric_a': metric_a, 'metric_b': metric_b, 'lag_days': lag,
        'from': start_day.isoformat(), 'to': end_day.isoformat(),
        'days': _days(start_day, end_day), 'n': n, 'min_pairs': MIN_PAIRS,
        'days_with_a': len(a), 'days_with_b': len(b),
        'method': 'Spearman rank correlation (Pearson given for reference)',
        'causal_note': ('A correlation says two things moved together in these logs. It does '
                        'not show that one caused the other. Never say it does.'),
        'chart': None,
    }

    if n < MIN_PAIRS:
        result.update({
            'enough_data': False,
            'summary': (f'Not enough data: only {_plural(n, "day")} from {span} '
                        f'{"has" if n == 1 else "have"} both '
                        f'{spec_a["label"].lower()} and {spec_b["label"].lower()} ({when}) logged; '
                        f'at least {MIN_PAIRS} are needed for a fair read.'),
        })
        return result

    xs, ys = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
    rho, r = spearman(xs, ys), _pearson(xs, ys)
    label = strength_label(rho)
    if rho is None:
        summary = (f'Across {n} paired days ({span}), one of the two never changed, so there is '
                   'nothing to relate.')
        direction = None
    elif label == 'no clear relationship':
        direction = None
        summary = (f'Across {n} days with both logged ({span}), {spec_a["label"].lower()} and '
                   f'{spec_b["label"].lower()} {when} showed no clear relationship '
                   f'(Spearman {rho:+.2f}).')
    else:
        direction = 'positive' if rho > 0 else 'negative'
        moves = 'higher' if rho > 0 else 'lower'
        summary = (f'Across {n} days with both logged ({span}), higher {spec_a["label"].lower()} '
                   f'tended to go with {moves} {spec_b["label"].lower()} {when}: a {label} '
                   f'{direction} association (Spearman {rho:+.2f}). That is a pattern in the logs, '
                   'not proof that one causes the other.')

    groups = []
    for group in _thirds(pairs):
        low, high = group[0][0], group[-1][0]
        groups.append({
            'a_from': _round(spec_a, low), 'a_to': _round(spec_a, high), 'n': len(group),
            'b_mean': _round(spec_b, sum(pair[1] for pair in group) / len(group)),
        })

    result.update({
        'enough_data': True,
        'spearman': None if rho is None else round(rho, 2),
        'pearson': None if r is None else round(r, 2),
        'strength': label, 'direction': direction,
        'groups_by_a': groups,
        'summary': summary,
    })

    def range_label(group):
        low, high = _fmt(spec_a, group['a_from']), _fmt(spec_a, group['a_to'])
        return low if low == high else f'{_round(spec_a, group["a_from"]):,}–{high}'

    result['chart'] = chart_spec(
        type='bar', title=f'{spec_b["label"]} ({when}) by {spec_a["label"].lower()}',
        metric=metric_b, spec=spec_b, start=start_day, end=end_day,
        observed=n, days=_days(start_day, end_day), summary=summary,
        points=[{'x': f'third-{index + 1}', 'label': range_label(group), 'value': group['b_mean']}
                for index, group in enumerate(groups)],
    )
    return result


# --- get_records -------------------------------------------------------------------

RECORD_KINDS = ['lifts', 'streaks', 'sleep', 'study', 'training', 'steps', 'xp', 'all']


def _all_time(conn, user_id, metric, today):
    return daily_values(conn, user_id, metric, _date(1970, 1, 1), _parse(today, 'today'))


def _best_day(spec, daily, lowest=False):
    if not daily:
        return None
    day = (min if lowest else max)(daily, key=daily.get)
    return {'date': day, 'value': _round(spec, daily[day]), 'unit': spec['unit']}


def _best_week(spec, daily, min_days=1):
    """The ISO week (Monday start) with the best aggregate, needing min_days logged."""
    weeks = {}
    for day, value in daily.items():
        monday = _bucket_key(_date.fromisoformat(day), 'week')
        weeks.setdefault(monday, []).append(value)
    eligible = {monday: values for monday, values in weeks.items() if len(values) >= min_days}
    if not eligible:
        return None
    monday = max(eligible, key=lambda key: _aggregate(spec, eligible[key]))
    return {'week_of': monday.isoformat(), 'value': _round(spec, _aggregate(spec, eligible[monday])),
            'unit': spec['unit'], 'logged_days': len(eligible[monday])}


def _streaks(conn, user_id, today):
    """Longest and current run of check-in days, by the app's own rule.

    Same definition as app.calculate_longest_streak / calculate_current_streak:
    a distinct date in `activities`, and a current streak survives until the end
    of the day after the last one. Re-stated here because tools cannot import
    app, and extended to say *when* the longest run was.
    """
    dates = sorted({
        _date.fromisoformat(row['date'])
        for row in conn.execute('SELECT DISTINCT date FROM activities WHERE user_id = ? AND date <= ?',
                                (user_id, today))
        if _is_date(row['date'])
    })
    best = {'days': 0, 'from': None, 'to': None}
    run_start = previous = None
    for day in dates:
        if previous is None or (day - previous).days != 1:
            run_start = day
        length = (day - run_start).days + 1
        if length > best['days']:
            best = {'days': length, 'from': run_start.isoformat(), 'to': day.isoformat()}
        previous = day
    current = 0
    if dates and (_parse(today, 'today') - dates[-1]).days <= 1:
        current = 1
        for later, earlier in zip(reversed(dates), list(reversed(dates))[1:]):
            if (later - earlier).days != 1:
                break
            current += 1
    return {'longest_checkin_streak': best, 'current_checkin_streak_days': current,
            'checkin_days_total': len(dates)}


def _is_date(value):
    try:
        _date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def _lifts(conn, user_id, limit):
    rows = conn.execute(
        f'''
        SELECT e.name AS exercise, x.weight, x.weight_unit, x.reps, s.date AS date,
               MAX({weight_kg_sql('x.')}) AS weight_kg
        FROM exercise_sets x
        JOIN workout_sessions s ON s.id = x.session_id
        JOIN exercises e ON e.id = x.exercise_id
        WHERE s.user_id = ? AND x.is_warmup = 0 AND x.weight IS NOT NULL AND x.weight > 0
        GROUP BY e.id ORDER BY weight_kg DESC LIMIT ?
        ''',
        (user_id, limit),
    ).fetchall()
    return [{'exercise': row['exercise'], 'weight': row['weight'], 'unit': row['weight_unit'] or 'kg',
             'reps': row['reps'], 'date': row['date'], 'weight_kg': round(row['weight_kg'], 1)}
            for row in rows]


def records(conn, user_id, today, kind='all'):
    if kind not in RECORD_KINDS:
        raise ToolError(f'kind is one of: {", ".join(RECORD_KINDS)}.')
    every = kind == 'all'
    out = {'kind': kind, 'as_of': today,
           'note': 'All-time bests from what was logged; unlogged days are not counted.'}
    chart = None

    if kind in ('lifts', 'all'):
        lifts = _lifts(conn, user_id, 5 if every else 10)
        out['heaviest_sets'] = lifts
        if lifts:
            first = conn.execute('SELECT MIN(date) AS d FROM workout_sessions WHERE user_id = ?',
                                 (user_id,)).fetchone()['d']
            start, end = _date.fromisoformat(first), _parse(today, 'today')
            spec = {'label': 'Heaviest set', 'unit': 'kg', 'accent': 'fitness'}
            summary = (f'Heaviest working set for your top {len(lifts)} exercises, in kg, '
                       f'from everything logged ({_span(start, end)}).')
            chart = chart_spec(
                type='bar', title='Heaviest sets', metric='heaviest_set_kg', spec=spec,
                start=start, end=end, observed=len(lifts), days=len(lifts), summary=summary,
                points=[{'x': lift['exercise'], 'label': lift['exercise'], 'value': lift['weight_kg']}
                        for lift in lifts],
            )
            # Exercises, not days: "missing" has no meaning here.
            chart['missing_days'] = 0
    if kind in ('streaks', 'all'):
        out['streaks'] = _streaks(conn, user_id, today)
    if kind in ('sleep', 'all'):
        sleep = _all_time(conn, user_id, 'sleep_hours', today)
        spec = METRICS['sleep_hours']
        out['sleep'] = {'longest_night': _best_day(spec, sleep),
                        'best_week_average': _best_week(spec, sleep, min_days=4),
                        'nights_logged': len(sleep),
                        'best_week_rule': 'Weeks with at least 4 nights logged.'}
    if kind in ('study', 'all'):
        study = _all_time(conn, user_id, 'study_minutes', today)
        spec = METRICS['study_minutes']
        out['study'] = {'biggest_day': _best_day(spec, study), 'best_week_total': _best_week(spec, study)}
    if kind in ('training', 'all'):
        volume = _all_time(conn, user_id, 'training_volume_kg', today)
        sessions = _all_time(conn, user_id, 'workouts', today)
        out['training'] = {
            'biggest_volume_day': _best_day(METRICS['training_volume_kg'], volume),
            'biggest_volume_week': _best_week(METRICS['training_volume_kg'], volume),
            'most_sessions_in_a_week': _best_week(METRICS['workouts'], sessions),
            'sessions_logged': int(sum(sessions.values())),
        }
    if kind in ('steps', 'all'):
        out['steps'] = {'best_day': _best_day(METRICS['steps'], _all_time(conn, user_id, 'steps', today))}
    if kind in ('xp', 'all'):
        xp = _all_time(conn, user_id, 'xp', today)
        out['xp'] = {'best_day': _best_day(METRICS['xp'], xp), 'best_week': _best_week(METRICS['xp'], xp)}

    out['chart'] = chart
    return out


# --- the tools ---------------------------------------------------------------------

_DATE = {'type': ['string', 'null'], 'description': 'YYYY-MM-DD.'}
_METRIC = {'type': 'string', 'enum': METRIC_NAMES}


@tool(
    name='get_trend',
    description=(
        'One metric over a date range, computed from their logs, bucketed by day, week or '
        'month, with a chart shown to the person. Use for "how has my sleep been", "my '
        'protein this month", "am I training more". Metrics: sleep_hours, kcal, protein_g, '
        'carbs_g, fat_g, training_volume_kg, workouts, study_minutes, steps, water_ml, mood, '
        'energy (1-5), weight_kg, xp. Null start means the 30 days ending on end; null end '
        'means today; at most 366 days. Unlogged days are missing, never zero. Quote the '
        'summary\'s range and logged-day count with any number, and if enough_data is false '
        'say there is not enough data.'
    ),
    parameters=_obj(
        {'metric': _METRIC, 'start': _DATE, 'end': _DATE,
         'bucket': {'type': ['string', 'null'], 'enum': ['day', 'week', 'month', None],
                    'description': 'Null means day. Use week or month for ranges over ~60 days.'}},
        ['metric', 'start', 'end', 'bucket'],
    ),
)
def get_trend(ctx, metric, start=None, end=None, bucket=None):
    return _for_model(ctx, trend(ctx.conn, ctx.user_id, ctx.today, metric, start, end, bucket or 'day'))


@tool(
    name='compare_periods',
    description=(
        'One metric across two date ranges: "this week vs last week", "November vs October". '
        'Period a is usually the recent one, b the one to compare against. Averages compare '
        'per logged day; totals compare as totals, or per calendar day when the periods differ '
        'in length. Ranges at most 366 days each. Unlogged days are left out, not zeros. State '
        'both ranges and their logged-day counts; if enough_data is false, say so.'
    ),
    parameters=_obj(
        {'metric': _METRIC, 'a_start': {'type': 'string'}, 'a_end': {'type': 'string'},
         'b_start': {'type': 'string'}, 'b_end': {'type': 'string'}},
        ['metric', 'a_start', 'a_end', 'b_start', 'b_end'],
    ),
)
def compare_periods(ctx, metric, a_start, a_end, b_start, b_end):
    return _for_model(ctx, compare(ctx.conn, ctx.user_id, ctx.today, metric, a_start, a_end, b_start, b_end))


@tool(
    name='correlate',
    description=(
        'Whether two metrics moved together on the same days, or with metric_b lag_days later '
        '(0-3): "does my sleep affect my mood", "do I eat more after training". Uses only days '
        'where both were logged and needs at least 14 of them; otherwise it answers not enough '
        'data, which you should pass on. Report n, the range and the strength label. It is a '
        'correlation in their logs: never say one thing causes, improves or leads to the other. '
        'Null start means the 90 days ending on end; at most 366 days.'
    ),
    parameters=_obj(
        {'metric_a': _METRIC, 'metric_b': _METRIC,
         'lag_days': {'type': ['integer', 'null'], 'description': '0-3 days; null means 0.'},
         'start': _DATE, 'end': _DATE},
        ['metric_a', 'metric_b', 'lag_days', 'start', 'end'],
    ),
)
def correlate(ctx, metric_a, metric_b, lag_days=None, start=None, end=None):
    return _for_model(ctx, correlation(ctx.conn, ctx.user_id, ctx.today, metric_a, metric_b,
                                       lag_days, start, end))


@tool(
    name='get_records',
    description=(
        'Personal bests from everything logged: heaviest set per exercise (lifts), longest and '
        'current check-in streak (streaks), longest night and best sleep week, biggest study '
        'day and week, biggest training day and week, best step day, best XP day and week, or '
        'all of them.'
    ),
    parameters=_obj(
        {'kind': {'type': 'string', 'enum': RECORD_KINDS}},
        ['kind'],
    ),
)
def get_records(ctx, kind='all'):
    return _for_model(ctx, records(ctx.conn, ctx.user_id, ctx.today, kind))
