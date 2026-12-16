"""Building blocks for the cards Pulse shows: one shape, defined once.

cards.py, study.py, recipes.py and planning.py all build the same card and
field dictionaries for the SPA to render. Each used to carry its own copy of
the builders, which is how a key drifts in one flow and the card quietly
renders differently from its siblings. They share these instead.
"""
import re
from datetime import date as _date


def choice_card(card_id, topic, eyebrow, title, prompt, **extra):
    """A server-built card the person answers by tapping. `extra` overrides or
    adds keys (options, fields, mode, allow_other, submit_label...)."""
    return {
        'id': card_id, 'source': 'server', 'mode': 'choice', 'topic': topic,
        'eyebrow': eyebrow, 'title': title, 'prompt': prompt,
        'allow_other': False, 'submit_label': 'Continue', **extra,
    }


def field(field_id, label, kind, value=None, required=False, placeholder=None,
          minimum=None, maximum=None, step=None, unit=None, options=None):
    """One input on a form card, with every key the SPA reads present."""
    built = {'id': field_id, 'label': label, 'type': kind, 'required': required, 'value': value,
             'placeholder': placeholder, 'min': minimum, 'max': maximum, 'step': step, 'unit': unit}
    if options:
        built['options'] = options
    return built


def slug(value):
    """'Machine Learning!' -> 'machine-learning'. Safe to put inside a [[tag]]."""
    return re.sub(r'[^a-z0-9]+', '-', (value or '').lower()).strip('-')


def short_date(day):
    """'Mar 4': strftime's %-d is not portable to Windows, so strip the zero by hand."""
    moment = _date.fromisoformat(day)
    return f'{moment.strftime("%b")} {moment.day}'
