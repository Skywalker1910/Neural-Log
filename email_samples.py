"""Synthetic samples of every email, for the catalogue and the tests.

Each sample is a context for one of mailer.KINDS, as its real caller builds it,
with made-up people and values (example.com addresses, no real accounts). The
catalogue (scripts/email_catalogue.py) and tests/test_email_templates.py render
these through mailer.render - the production templates themselves - so there
is no second set of mock designs to drift from what is sent.

Nothing here sends anything or touches a database.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

import email_admin
import email_letter
import mailer

APP = 'https://neurallog.example.com'
WEEK_END = date(2026, 12, 20)


@dataclass(frozen=True)
class Sample:
    id: str
    kind: str
    title: str
    trigger: str
    context: dict = field(default_factory=dict)

    @property
    def category(self):
        return mailer.KINDS[self.kind].sender

    @property
    def templates(self):
        return (f'templates/email/{self.kind}.html', f'templates/email/{self.kind}.txt')


def base_context(kind, username='maya'):
    """What mailer.enqueue adds to every context."""
    spec = mailer.KINDS[kind]
    context = {'app_url': APP, 'settings_url': f'{APP}/settings?zone=account',
               'privacy_url': f'{APP}/privacy', 'unsubscribe_url': None}
    if spec.confirmed_only or spec.category or kind in ('email_changed', 'password_reset', 'confirm_email'):
        context['username'] = username
    if spec.category:
        context['unsubscribe_url'] = f'{APP}/email/unsubscribe?t=sample-token'
    return context


# --- weekly letter data ------------------------------------------------------------------

def _day(offset, **values):
    day = {'date': (WEEK_END - timedelta(days=6 - offset)).isoformat(), 'calories': None, 'protein_g': None,
           'sessions': 0, 'sets': 0, 'volume': 0, 'sleep_minutes': None, 'water_ml': None, 'steps': None,
           'mood': None, 'study_minutes': 0}
    day.update(values)
    return day


FULL_SNAPSHOT = {
    'start': (WEEK_END - timedelta(days=6)).isoformat(), 'end': WEEK_END.isoformat(),
    'days': [
        _day(0, sleep_minutes=452, steps=8120, water_ml=2100, protein_g=128.0, calories=2210, sessions=1, sets=18, study_minutes=60),
        _day(1, sleep_minutes=401, steps=6450, water_ml=1800, protein_g=96.5, calories=1980, study_minutes=45),
        _day(2, sleep_minutes=468, steps=10230, water_ml=2400, protein_g=141.0, calories=2350, sessions=1, sets=21),
        _day(3, sleep_minutes=None, steps=5120, protein_g=88.0, calories=1720, study_minutes=120),
        _day(4, sleep_minutes=430, steps=9010, water_ml=2000, protein_g=133.0, calories=2290, sessions=1, sets=16, study_minutes=30),
        _day(5, sleep_minutes=495, steps=12440, water_ml=2600, sessions=1, sets=20),
        _day(6, sleep_minutes=476, steps=4300, water_ml=1500, protein_g=110.0, calories=2050),
    ],
    'previous_days': [
        _day(0, sleep_minutes=420, steps=7000, sessions=1, sets=15), _day(1, sleep_minutes=390, steps=6100),
        _day(2, sleep_minutes=None, steps=8800, sessions=1, sets=18, study_minutes=40), _day(3, sleep_minutes=410),
        _day(4, steps=9100, protein_g=120.0), _day(5, sleep_minutes=440, sessions=1, sets=17), _day(6),
    ],
}

SPARSE_SNAPSHOT = {
    'start': FULL_SNAPSHOT['start'], 'end': FULL_SNAPSHOT['end'],
    'days': [_day(0), _day(1, sleep_minutes=415), _day(2), _day(3), _day(4, steps=6020), _day(5), _day(6)],
    'previous_days': [_day(i) for i in range(7)],
}

PULSE_REPORT = {
    'title': 'Four sessions, steadier nights, and Thursday\u2019s long study block',
    'summary': 'You trained four times and slept close to **seven and a half hours** on the nights you '
               'recorded. Learning came in one long block on Thursday rather than a little each day.',
    'strengths': [
        {'title': 'Training stayed on rhythm', 'body': 'Four sessions spaced across the week, with 75 sets in total.'},
        {'title': 'Sleep held steady', 'body': 'Six of seven nights were recorded, most of them past seven hours.'},
    ],
    'opportunities': [
        {'title': 'Spread the study time', 'body': 'Two of your four study days carried most of the minutes. '
                                                   'Shorter, regular sessions are easier to keep.'},
    ],
    'next_steps': [
        {'title': 'Plan two short study blocks', 'body': 'Thirty minutes on Tuesday and Thursday.', 'workspace': 'learning'},
        {'title': 'Note water on training days', 'body': 'Thursday and Saturday have no water recorded.', 'workspace': 'lifestyle'},
    ],
    'coverage_note': 'Based on 7 of 7 days with at least one record. Thursday has no sleep entry.',
}

TEMPLATE_REPORT = {
    'title': 'Your week, from the record',
    'summary': 'This edition was printed from your records without the assistant. It lists what was '
               'logged and what was missing.',
    'strengths': [{'title': 'Sleep on the record', 'body': 'Six nights recorded, averaging 7 h 50 min.'}],
    'opportunities': [{'title': 'Nutrition is thin', 'body': 'Protein was recorded on five of seven days.'}],
    'next_steps': [{'title': 'Log one meal a day', 'body': 'Even one meal makes the averages meaningful.',
                    'workspace': 'nutrition'}],
    'coverage_note': 'Printed from 7 recorded days.',
}

SPARSE_REPORT = {
    'title': 'A quiet week on the record',
    'summary': 'Only two entries this week: one night of sleep and one step count.',
    'strengths': [], 'opportunities': [{'title': 'Very little to go on', 'body': 'Two observations is not enough for a trend.'}],
    'next_steps': [{'title': "Record last night's sleep", 'body': 'One entry a day is plenty.', 'workspace': 'lifestyle'}],
    'coverage_note': 'Based on 2 of 7 days with any record.',
}


def _letter(report, source, snapshot, edition):
    return {'week_label': email_letter.week_label(WEEK_END), 'week_of': email_letter.week_of(WEEK_END),
            'letter_url': f'{APP}/feed?edition={WEEK_END.isoformat()}',
            'letter': email_letter.letter_context(report, source, snapshot),
            'week_range': email_letter.week_range(WEEK_END), 'edition': edition}


NEWS_BODY = '''The weekly letter now arrives as a proper newspaper, and the emails around your account read more clearly.

## New
- **The Weekly Letter in full**: switch it on in Settings and the whole edition, with your week in numbers, comes by email.
- Email links open the exact edition they mention.

## Improvements
- Security emails show what changed, when and how, in a short table.

## Fixes
- Pulse notes no longer pile up after a few days.'''


def _samples():
    when = 'Monday 21 December 2026 at 09:14 (America/New_York)'
    yield Sample('request_received', 'request_received', 'Request received',
                 'Someone submits the request-access form on the sign-in page.',
                 {'login_url': f'{APP}/login'})
    yield Sample('admin_new_request', 'admin_new_request', 'New request (to an admin)',
                 'A request arrives; each admin with an address on file is told.',
                 {'username': 'admin', 'name': 'Jordan Rivera', 'email': 'jordan@example.com',
                  'note': 'I coach a small running group and want to track training load.',
                  'requested_at': when, 'admin_url': 'https://admin.example.com/#/access'})
    yield Sample('invitation', 'invitation', 'Invitation',
                 'An admin approves a request or sends an invitation.',
                 {'name': 'Jordan', 'invite_code': 'NL-7K3F-Q9MX-2PWD',
                  'signup_url': f'{APP}/login?invite=NL-7K3F-Q9MX-2PWD&email=jordan%40example.com#register',
                  'login_url': f'{APP}/login'})
    yield Sample('request_declined', 'request_declined', 'Request declined',
                 'An admin declines a request and chooses to tell them.', {})
    yield Sample('confirm_email', 'confirm_email', 'Confirm your email',
                 'Sign-up, a changed address, or Resend in Settings.',
                 {'confirm_url': f'{APP}/email/confirm?t=sample-token', 'expires_in': '24 hours'})
    yield Sample('welcome', 'welcome', 'Welcome', 'The address is confirmed for the first time.',
                 {'help_url': f'{APP}/help'})
    yield Sample('password_reset', 'password_reset', 'Password reset',
                 'Forgot password on the sign-in page, for an account with a confirmed address.',
                 {'reset_url': f'{APP}/reset-password?t=sample-token', 'expires_in': '30 minutes',
                  'requested_at': when})
    for how, label in (('from Settings', 'in Settings'), ('with a reset link', 'by reset link'),
                       ('by an administrator', 'by an administrator')):
        yield Sample(f'password_changed_{how.split()[-1].lower()}', 'password_changed',
                     f'Password changed {label}', 'The password is changed.',
                     {'changed_at': when, 'how': how, 'forgot_url': f'{APP}/login?forgot=1'})
    yield Sample('email_changed', 'email_changed', 'Email address changed',
                 'The address is changed in Settings; sent to the old confirmed address.',
                 {'new_address': 'm\u2022\u2022\u2022@example.org', 'changed_at': when,
                  'forgot_url': f'{APP}/login?forgot=1'})
    connected = {'connected_at': 'Monday, December 21 at 9:14 AM (EST)', 'apps_url': f'{APP}/settings?zone=apps'}
    yield Sample('app_connected_claude', 'app_connected', 'Claude connected (read and write)',
                 'A new MCP grant (not a token refresh).',
                 {**connected, 'app_name': 'Claude', 'app_brand': 'claude', 'can_write': True})
    yield Sample('app_connected_chatgpt', 'app_connected', 'ChatGPT connected (read only)',
                 'A new MCP grant (not a token refresh).',
                 {**connected, 'app_name': 'ChatGPT', 'app_brand': 'chatgpt', 'can_write': False})
    yield Sample('app_connected_unknown', 'app_connected', 'Unknown app connected',
                 'A new MCP grant from an app on a host that is not Claude or ChatGPT.',
                 {**connected, 'app_name': 'Claude (tools.example.net)', 'app_brand': None, 'can_write': True})
    yield Sample('deletion_scheduled', 'deletion_scheduled', 'Deletion scheduled',
                 'The person deletes their account in Settings.',
                 {'purge_date': 'January 20, 2027', 'recovery_days': 30, 'login_url': f'{APP}/login'})
    yield Sample('deletion_reminder', 'deletion_reminder', 'Deletion reminder',
                 'Seven days before the purge date.',
                 {'purge_date': 'January 20, 2027', 'login_url': f'{APP}/login'})
    yield Sample('account_restored', 'account_restored', 'Account restored (by the person)',
                 'Restore my account after signing in.', {'by_admin': False})
    yield Sample('account_restored_admin', 'account_restored', 'Account restored (by an admin)',
                 'An admin restores the account.', {'by_admin': True})
    yield Sample('weekly_notice', 'weekly_letter', 'Weekly letter: notice (default)',
                 'Sunday 8 AM local, preference "notice".',
                 {'week_label': email_letter.week_label(WEEK_END), 'week_of': email_letter.week_of(WEEK_END),
                  'letter_url': f'{APP}/feed?edition={WEEK_END.isoformat()}', 'letter': None})
    yield Sample('weekly_full', 'weekly_letter', 'Weekly letter: full, by Pulse',
                 'Sunday 8 AM local, preference "full".', _letter(PULSE_REPORT, 'assistant', FULL_SNAPSHOT, 12))
    yield Sample('weekly_template', 'weekly_letter', 'Weekly letter: full, printed from the template',
                 'Sunday 8 AM local, preference "full", Pulse not available.',
                 _letter(TEMPLATE_REPORT, 'template', FULL_SNAPSHOT, 3))
    yield Sample('weekly_sparse', 'weekly_letter', 'Weekly letter: full, sparse week',
                 'Sunday 8 AM local, preference "full", two observations.',
                 _letter(SPARSE_REPORT, 'assistant', SPARSE_SNAPSHOT, 1))
    news = email_admin.news_context('What\u2019s new in Neural Log', NEWS_BODY)
    yield Sample('news', 'news', 'Product news', 'An admin sends product news from the admin center.', news)
    yield Sample('news_test', 'news_test', 'Product news: test send',
                 'An admin presses Send a test.', email_admin.news_context('[Test] What\u2019s new in Neural Log', NEWS_BODY,
                                                                         heading='What\u2019s new in Neural Log'))


def samples():
    out = []
    for sample in _samples():
        context = {**base_context(sample.kind), **sample.context}
        out.append(Sample(sample.id, sample.kind, sample.title, sample.trigger, context))
    return out


def render(sample, preview=False, asset_base=''):
    return mailer.render(sample.kind, sample.context, preview=preview, asset_base=asset_base)
