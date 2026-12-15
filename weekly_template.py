"""Weekly letters for weeks with little or nothing recorded, written without the AI.

A review of a week with two entries in it is mostly the model politely saying
it cannot say much, and it costs a call to say it. A week with nothing in it is
worse: there is nothing to send. So below SPARSE_DAYS recorded days the letter
is printed from this template instead:

- nothing recorded: a short "quiet week" edition that points at the easiest
  first entries, and at last week if there was one;
- one or two days: an honest list of what was recorded, what was missing, and
  where to add it - no trends read into two data points.

The output has the same shape the AI's review has (assistant/weekly.py
validates both), so the Feed, the newspaper and the scheduler treat it like any
other edition. It is stored with model = 'template', and the Feed says so.
"""
from datetime import date

SPARSE_DAYS = 3
TEMPLATE_MODEL = 'template'

_OBSERVED_KEYS = ('calories', 'sleep_minutes', 'water_ml', 'steps', 'mood')


def _observed(day):
    return bool(day['sessions'] or day['study_minutes'] or any(day[key] is not None for key in _OBSERVED_KEYS))


def observed_days(days):
    return [day for day in days if _observed(day)]


def is_sparse(days):
    """True when there is too little for a written review to say anything real."""
    return len(observed_days(days)) < SPARSE_DAYS


def _when(iso):
    day = date.fromisoformat(iso)
    return f"{day.strftime('%A')}, {day.strftime('%b')} {day.day}"


def _short(iso):
    day = date.fromisoformat(iso)
    return f"{day.strftime('%b')} {day.day}"


def _plural(count, word, plural=None):
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _join(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _minutes(total):
    return f'{int(total // 60)}h {int(total % 60):02d}m'


def _facts(days):
    """What was recorded, by area, in the order a reader would care about it."""
    def present(key):
        return [day[key] for day in days if day[key] is not None]

    sessions = sum(day['sessions'] for day in days)
    sets = sum(day['sets'] for day in days)
    calories, protein = present('calories'), present('protein_g')
    sleep, steps, water, mood = present('sleep_minutes'), present('steps'), present('water_ml'), present('mood')
    study = sum(day['study_minutes'] for day in days)
    study_days = sum(1 for day in days if day['study_minutes'])

    facts = []
    if sessions:
        facts.append(('training', 'Training on the record',
                      f"{_plural(sessions, 'session')} with {_plural(sets, 'working set')}."))
    if calories:
        body = f"Meals were logged on {_plural(len(calories), 'day')}, averaging {round(sum(calories) / len(calories)):,} kcal"
        body += f" and {round(sum(protein) / len(protein))} g of protein." if protein else '.'
        facts.append(('nutrition', 'Meals on the record', body))
    if sleep:
        facts.append(('sleep', 'Sleep on the record',
                      f"{_plural(len(sleep), 'night')} recorded, averaging {_minutes(sum(sleep) / len(sleep))}."))
    if steps or water:
        parts = []
        if steps:
            parts.append(f"{round(sum(steps) / len(steps)):,} steps a day on {_plural(len(steps), 'day')}")
        if water:
            parts.append(f"{round(sum(water) / len(water)):,} ml of water on {_plural(len(water), 'day')}")
        facts.append(('daily', 'Daily habits on the record', f"{_join(parts)}."))
    if study:
        facts.append(('learning', 'Learning on the record',
                      f"{_plural(study, 'minute')} of study across {_plural(study_days, 'day')}."))
    if mood and not facts:
        facts.append(('mood', 'Mood on the record', f"Mood was noted on {_plural(len(mood), 'day')}."))
    return facts


# Where to go for each area that had nothing in it, as the review's next steps.
_MISSING = {
    'sleep': ('sleep', {'title': "Record last night's sleep", 'workspace': 'lifestyle',
                        'body': 'Bedtime and wake time are enough. It takes a few seconds.'}),
    'nutrition': ('meals', {'title': 'Log one meal', 'workspace': 'nutrition',
                            'body': 'One meal a day is a useful start. A full day of meals is not needed yet.'}),
    'training': ('training', {'title': 'Log a short session', 'workspace': 'training',
                              'body': 'Even a short session counts, and it starts your training history.'}),
    'daily': ('steps or water', {'title': 'Note your steps or water', 'workspace': 'lifestyle',
                                 'body': 'Your daily totals are enough. Small numbers count too.'}),
    'learning': ('learning', {'title': 'Log a study session', 'workspace': 'learning',
                              'body': 'Record what you read or practised, and for how long.'}),
}


def build(snapshot):
    """The weekly report for a sparse week, in the same shape as the AI's."""
    days, previous = snapshot['days'], snapshot.get('previous_days') or []
    seen = observed_days(days)
    span = f"{_short(snapshot['start'])} to {_short(snapshot['end'])}"
    earlier = len(observed_days(previous))
    template_note = 'This edition was printed from a template, without the AI assistant.'

    if not seen:
        return {
            'title': 'A quiet week on the record',
            'summary': (f'Nothing was recorded from {span}, so this edition is a short one. Weeks like '
                        "this happen. One entry is enough to give next Sunday's letter something to report."),
            'strengths': [{
                'title': 'Last week is still on the record' if earlier else 'A clean page',
                'body': (f"The week before, you recorded something on {earlier} of 7 days. That history is "
                         'saved, ready for you to pick up where you left off.') if earlier else
                        'There is nothing to catch up on. The next thing you log starts the story.',
            }],
            'opportunities': [{
                'title': 'Start with the easiest log',
                'body': ("A night's sleep, a glass of water or a short walk takes seconds to record, "
                         'and that is enough to start.'),
            }],
            'next_steps': [_MISSING[area][1] for area in ('sleep', 'nutrition', 'training')],
            'coverage_note': f'No observations were recorded this week. {template_note}',
        }

    facts = _facts(days)
    recorded = {area for area, _, _ in facts}
    missing = [area for area in ('sleep', 'nutrition', 'training', 'daily', 'learning') if area not in recorded]
    dates = _join([_when(day['date']) for day in seen])
    count = len(seen)
    return {
        'title': f"{'One day' if count == 1 else 'Two days'} on the record",
        'summary': (f'You recorded something on {dates}: {count} of 7 days. With so little to go on, '
                    'this edition lists what was logged and does not read trends into it.'),
        'strengths': [{'title': title, 'body': body} for _, title, body in facts[:3]],
        'opportunities': [{
            'title': 'Fill in more of the week',
            'body': (f"Nothing was recorded for {_join([_MISSING[area][0] for area in missing])}. "
                     if missing else f'Only {_plural(count, "day")} of the week has entries. ')
                    + 'Gaps count as unknown, not zero, so a few more entries make the next review more useful.',
        }],
        'next_steps': [_MISSING[area][1] for area in missing[:3]] or [{
            'title': 'Log on one more day', 'workspace': 'lifestyle',
            'body': 'A third day of entries is enough for a full written review.',
        }],
        'coverage_note': (f'Observations were recorded on {count} of 7 days, fewer than the {SPARSE_DAYS} days '
                          f'a written review needs. {template_note}'),
    }
