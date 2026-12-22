"""The email redesign: every template, its images, and what each one may say.

Renders the production templates from email_samples.py (the catalogue's
samples) and from hostile or awkward contexts. Nothing is sent.
"""
import json
import re
from pathlib import Path

import pytest

import email_letter
import email_markdown
import email_samples
import mailer
import mcp_auth

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = email_samples.samples()
GMAIL_CLIP_BYTES = 102 * 1024


def _render(kind, **context):
    return mailer.render(kind, {**email_samples.base_context(kind), **context})


def _sample(sample_id):
    return next(sample for sample in SAMPLES if sample.id == sample_id)


def _message(subject, html, text, sender='hello'):
    return mailer.build_message({'sender': sender, 'to_address': 'reader@example.com', 'subject': subject,
                                 'html_body': html, 'text_body': text, 'headers_json': '{}'})


def _images(msg):
    return [part for part in msg.walk() if part.get_content_maintype() == 'image']


# --- every kind, every variant ---------------------------------------------------------

def test_the_samples_cover_every_registered_kind():
    assert {sample.kind for sample in SAMPLES} == set(mailer.KINDS)
    assert len({sample.id for sample in SAMPLES}) == len(SAMPLES)


@pytest.mark.parametrize('sample', SAMPLES, ids=lambda sample: sample.id)
def test_every_sample_renders_compact_and_without_risky_markup(sample):
    subject, html, text = email_samples.render(sample)
    assert subject and html.startswith('<!DOCTYPE html>') and text.strip()
    assert len(html.encode('utf-8')) < GMAIL_CLIP_BYTES / 3     # well clear of Gmail's clip
    assert '<script' not in html.lower() and 'data:image' not in html
    # Images come only from the message's own allowlisted parts.
    sources = re.findall(r'<img[^>]+src="([^"]+)"', html)
    assert sources and all(re.fullmatch(r'cid:[a-z0-9-]+@neurallog', src) for src in sources)
    assert all(re.search(r'alt="[^"]*"', tag) for tag in re.findall(r'<img[^>]*>', html))
    assert 'display:grid' not in html and 'display:flex' not in html


@pytest.mark.parametrize('sample', SAMPLES, ids=lambda sample: sample.id)
def test_html_and_text_say_the_same_things(sample):
    _, html, text = email_samples.render(sample)
    # A link is in both forms or in neither, and the action links always are.
    for key, value in sample.context.items():
        if key.endswith('_url') and value:
            assert (value in text) == (value.replace('&', '&amp;') in html), key
    for key in ('confirm_url', 'reset_url', 'signup_url', 'admin_url', 'apps_url', 'letter_url', 'login_url'):
        if key in sample.context and sample.kind not in ('request_received',):
            assert sample.context[key] in text, key
    for key in ('invite_code', 'expires_in', 'purge_date', 'requested_at', 'changed_at', 'connected_at'):
        if sample.context.get(key):
            assert sample.context[key] in text and str(sample.context[key]) in html, key


# --- images ----------------------------------------------------------------------------

def test_the_asset_list_matches_the_generator_and_the_files():
    script = (ROOT / 'frontend' / 'scripts' / 'email-assets.mjs').read_text(encoding='utf-8')
    generated = {f'icon-{name}-{colour}' for name, colour in re.findall(r"\['([a-z0-9-]+)', '([a-z]+)'\]", script)}
    generated |= set(re.findall(r"'(brand-[a-z]+)': \[", script))
    assert generated | {'logo'} == set(mailer.EMAIL_ASSETS)
    for name in mailer.EMAIL_ASSETS:
        data = mailer.asset_path(name).read_bytes()
        assert data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) < 12_000, name


def test_only_referenced_allowlisted_images_are_attached_once_each():
    subject, html, text = email_samples.render(_sample('welcome'))
    msg = _message(subject, html, text)
    ids = [part['Content-ID'] for part in _images(msg)]
    assert len(ids) == len(set(ids))                                # deduplicated
    assert ids == [f'<{name}@neurallog>' for name in mailer.assets_in(html)]
    assert '<logo@neurallog>' in ids and '<icon-dumbbell-fitness@neurallog>' in ids
    assert html.count('cid:icon-sparkles-brand@neurallog') >= 2     # used twice, sent once


def test_unknown_content_ids_are_never_attached():
    html = ('<img src="cid:logo@neurallog"><img src="cid:passwords@neurallog">'
            '<img src="cid:..-..-mailer@neurallog"><img src="https://tracker.example/p.gif">')
    msg = _message('x', html, 'x')
    assert [part['Content-ID'] for part in _images(msg)] == ['<logo@neurallog>']


def test_mail_queued_before_the_redesign_still_gets_its_logo():
    old = '<html><body><img src="cid:logo@neurallog" alt="Neural Log">Hello</body></html>'
    [image] = _images(_message('x', old, 'Hello'))
    assert image['Content-ID'] == '<logo@neurallog>' and image.get_content() == mailer.LOGO_PATH.read_bytes()


def test_templates_cannot_name_an_image_outside_the_list():
    with pytest.raises(ValueError):
        mailer.asset('../../secrets')
    assert mailer.asset('logo') == 'cid:logo@neurallog'


def test_a_preview_loads_the_same_images_from_static_files():
    sample = _sample('app_connected_claude')
    _, cid_html, _ = email_samples.render(sample)
    _, preview, _ = email_samples.render(sample, preview=True, asset_base='https://admin.example')
    assert 'cid:' not in preview and 'https://admin.example/static/email/brand-claude.png' in preview
    assert re.sub(r'https://admin\.example/static/email/([a-z0-9-]+)\.png', r'cid:\1@neurallog', preview) == cid_html
    # And rendering a preview does not leak into the next real render.
    assert email_samples.render(sample)[1] == cid_html


# --- connected apps --------------------------------------------------------------------

@pytest.mark.parametrize('redirect, brand', [
    ('https://claude.ai/api/mcp/auth_callback', 'claude'),
    ('https://chatgpt.com/connector_platform_oauth_redirect', 'chatgpt'),
    ('https://evil.example/claude.ai/callback', None),
    ('https://claude.ai.evil.example/callback', None),
    ('http://127.0.0.1:8080/callback', None),
    ('javascript:alert(1)', None),
])
def test_brand_comes_from_the_verified_redirect_host(redirect, brand):
    assert mcp_auth.app_brand(redirect) == brand


def test_an_app_named_claude_from_elsewhere_gets_the_plug_not_the_mark():
    _, html, _ = _render('app_connected', app_name='Claude (tools.example.net)', app_brand=None, can_write=False,
                         connected_at='today', apps_url='https://x/apps')
    assert 'brand-claude' not in html and 'icon-plug-muted' in html


def test_chatgpt_is_named_in_text_with_no_logo():
    _, html, _ = email_samples.render(_sample('app_connected_chatgpt'))
    assert 'brand-openai' not in html and '>ChatGPT</span>' in html


def test_permissions_follow_the_granted_scope():
    _, write_html, write_text = email_samples.render(_sample('app_connected_claude'))
    _, read_html, read_text = email_samples.render(_sample('app_connected_chatgpt'))
    assert 'Read and write' in write_text and 'Log and edit for you' in write_html
    assert 'Read only' in read_text and 'Log and edit for you' not in read_html
    assert 'It can read, but not write.' in read_html
    for text in (write_text, read_text):
        assert 'nla_' not in text and 'nlr_' not in text and 'token' not in text.lower()


# --- what each email holds -------------------------------------------------------------

def test_links_that_expire_say_when():
    for sample_id, words in (('confirm_email', '24 hours'), ('password_reset', '30 minutes')):
        _, html, text = email_samples.render(_sample(sample_id))
        assert 'Link expires in' in html and words in html and words in text
        assert 'works once' in text


def test_optional_details_are_left_out_not_shown_blank():
    _, html, text = _render('admin_new_request', username='admin', name='Dana', email='dana@example.com',
                            note='', admin_url='https://admin.example/#/access')
    assert 'Requested' not in html and 'Their note' not in html
    _, html, _ = _render('invitation', name='Dana', invite_code='ABC', signup_url='https://x/s', login_url='https://x/l')
    assert 'Use it by' not in html


def test_every_password_change_method_reads_plainly():
    for how, label in (('from Settings', 'In Settings'), ('with a reset link', 'Password reset link'),
                       ('by an administrator', 'By an administrator')):
        _, html, text = _render('password_changed', changed_at='now', how=how, forgot_url='https://x/f')
        assert label in html and label in text


HOSTILE = '<script>alert(1)</script><img src=x onerror=alert(2)>"\'&'


def test_untrusted_values_are_escaped_everywhere():
    contexts = {
        'admin_new_request': dict(username='admin', name=HOSTILE, email='a@example.com', note=HOSTILE,
                                  admin_url='https://admin.example'),
        'invitation': dict(name=HOSTILE, invite_code=HOSTILE, signup_url='https://x/s', login_url='https://x/l'),
        'app_connected': dict(app_name=HOSTILE, app_brand=None, can_write=True, connected_at=HOSTILE,
                              apps_url='https://x/a'),
        'welcome': dict(username=HOSTILE, help_url='https://x/h'),
    }
    for kind, context in contexts.items():
        _, html, _ = _render(kind, **context)
        assert '<script>' not in html and 'onerror=alert' not in html.replace('onerror=alert(2)&gt;', ''), kind
        assert '&lt;script&gt;' in html, kind


def test_long_names_addresses_and_codes_are_kept_whole():
    code = 'NL-' + 'X7Q9' * 12
    name = 'Maximiliana-Alexandrina ' * 4
    address = ('averyveryverylongmailbox.name.' * 3) + '@example.com'
    _, html, text = _render('invitation', name=name, invite_code=code, signup_url='https://x/s', login_url='https://x/l')
    assert f'>{code}</p>' in html and code in text               # exactly as issued: no spaces added
    assert 'word-break:break-all' in html                          # it wraps on a phone
    _, html, _ = _render('admin_new_request', username='admin', name=name, email=address, note='', admin_url='https://a')
    assert address in html and 'word-break:break-word' in html


# --- the weekly letter -----------------------------------------------------------------

def test_the_notice_says_nothing_about_the_week():
    subject, html, text = email_samples.render(_sample('weekly_notice'))
    full_subject, full_html, _ = email_samples.render(_sample('weekly_full'))
    report = email_samples.PULSE_REPORT
    for body in (html, text):
        assert report['title'] not in body and 'Workouts' not in body and 'Sleep' not in body
    assert subject == full_subject == 'Your week in Neural Log: Dec 14 to 20'
    # Even the full letter keeps its preheader to the date.
    preheader = re.search(r'mso-hide:all;color:#000000;">([^&]*)', full_html).group(1)
    assert preheader == 'Your edition for the week of December 14 is ready to read.'


def test_the_full_letter_is_the_stored_report_as_written():
    _, html, text = email_samples.render(_sample('weekly_full'))
    report = email_samples.PULSE_REPORT
    assert report['title'].replace('\u2019', '&#8217;') in html or report['title'] in html
    for item in report['strengths'] + report['opportunities'] + report['next_steps']:
        assert item['title'] in text
    assert 'By Pulse, your AI assistant' in html and 'Vol. I \u00b7 No. 12' in html
    assert 'Private edition' in html and 'December 14 \u2013 20, 2026' in html
    _, template_html, _ = email_samples.render(_sample('weekly_template'))
    assert 'printed from your records, no AI' in template_html and 'By Pulse' not in template_html


def test_the_week_in_numbers_counts_and_averages_honestly():
    rows, compare = email_letter.metrics(email_samples.FULL_SNAPSHOT)
    figures = {row['label']: row for row in rows}
    assert compare is True
    assert figures['Workouts']['value'] == '4' and figures['Workouts']['previous'] == '3'
    assert figures['Training sets']['value'] == '75'
    assert figures['Learning time']['value'] == '4 h 15 min'
    # Sleep: six recorded nights, Thursday's missing night is not a zero.
    assert figures['Sleep, average night']['value'] == '7 h 34 min'
    assert figures['Sleep, average night']['note'] == '6 of 7 nights recorded'
    assert figures['Water, daily average']['value'] == '2.1 L' and figures['Water, daily average']['previous'] == '\u2014'
    assert figures['Days with records']['value'] == '7 of 7'


def test_a_sparse_week_shows_only_what_was_recorded():
    rows, compare = email_letter.metrics(email_samples.SPARSE_SNAPSHOT)
    assert compare is False
    assert [row['label'] for row in rows] == ['Sleep, average night', 'Steps, daily average', 'Days with records']
    assert email_letter.chart(email_samples.SPARSE_SNAPSHOT) is None
    _, html, _ = email_samples.render(_sample('weekly_sparse'))
    assert 'Last week' not in html and 'Workouts' not in html


def test_missing_or_malformed_snapshots_do_not_break_the_letter():
    for snapshot in (None, {}, {'days': 'nope'}, {'days': [None, 3, {'date': 'bad', 'steps': 'many'}]}):
        assert email_letter.metrics(snapshot) == ([], False)
        assert email_letter.chart(snapshot) is None
        context = email_letter.letter_context(email_samples.PULSE_REPORT, 'assistant', snapshot)
        _, html, _ = _render('weekly_letter', week_label='Dec 14 to 20', week_of='December 14',
                             letter_url='https://x/feed?edition=2026-12-20', letter=context,
                             week_range='December 14 \u2013 20, 2026', edition=None)
        assert 'Your week in numbers' not in html and 'No. ' not in html


def test_the_chart_marks_missing_days_and_scales_to_the_week():
    chart = email_letter.chart(email_samples.FULL_SNAPSHOT)
    assert chart['caption'] == 'Sleep each night, hours'
    thursday = chart['bars'][3]
    assert thursday['day'] == 'Thu' and thursday['height'] == 0 and thursday['value'] == '\u2014'
    assert max(bar['height'] for bar in chart['bars']) == email_letter.CHART_HEIGHT


def test_model_text_in_the_letter_is_escaped():
    report = dict(email_samples.PULSE_REPORT, summary=HOSTILE, title=HOSTILE,
                  strengths=[{'title': HOSTILE, 'body': '[click](javascript:alert(1)) ' + HOSTILE}],
                  next_steps=[{'title': 'x', 'body': 'y', 'workspace': 'https://evil.example'}])
    context = email_letter.letter_context(report, 'assistant', email_samples.FULL_SNAPSHOT)
    assert context['next_steps'][0]['url'] is None             # only known workspaces link
    _, html, _ = _render('weekly_letter', week_label='w', week_of='w', letter_url='https://x/feed?edition=2026-12-20',
                         letter=context, week_range='w', edition=2)
    assert '<script>' not in html and 'href="javascript' not in html and 'evil.example' not in html


def test_letter_links_name_their_edition(monkeypatch):
    monkeypatch.setenv('PUBLIC_URL', 'https://neurallog.example')
    assert email_letter.letter_url('2026-12-20') == 'https://neurallog.example/feed?edition=2026-12-20'


@pytest.mark.parametrize('raw, kept', [
    ('/feed?edition=2026-12-20', True),
    ('/feed?edition=2026-12-20&next=//evil.example', False),
    ('/feed?edition=//evil.example', False),
    ('//evil.example/feed?edition=2026-12-20', False),
    ('/feed?edition=2026-12-20\n', False),
    ('/oauth/authorize?client_id=x', True),
])
def test_only_an_edition_link_survives_sign_in(app_module, raw, kept):
    assert (app_module.safe_next(raw) == raw) is kept


def test_a_signed_out_edition_link_comes_back_after_sign_in(client):
    response = client.get('/feed?edition=2026-12-20')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login?next=/feed?edition%3D2026-12-20')
    page = client.get('/login?next=/feed?edition%3D2026-12-20').get_data(as_text=True)
    assert 'data-next="/feed?edition=2026-12-20"' in page and 'read this edition' in page
    assert client.get('/feed?edition=evil').headers['Location'].endswith('/login')


# --- product news ----------------------------------------------------------------------

def test_news_without_sections_renders_as_it_always_did():
    body = 'Hello there.\n\n- one\n- two'
    [section] = email_markdown.sections(body)
    assert section['heading'] == '' and section['html'] == email_markdown.to_html(body)


def test_news_sections_get_headings_and_icons():
    parts = email_markdown.sections(email_samples.NEWS_BODY)
    assert [(part['heading'], part['icon']) for part in parts] == [
        ('', None), ('New', 'icon-sparkles-goals'), ('Improvements', 'icon-zap-goals'), ('Fixes', 'icon-bug-goals')]
    hostile = email_markdown.sections('## <img src=x onerror=alert(1)>\nbody')
    _, html, _ = _render('news', **{**_sample('news').context, 'sections': hostile})
    assert '<img src=x' not in html and '&lt;img src=x' in html


def test_the_admin_preview_is_the_email_that_is_sent(app_module):
    """The admin console's preview, the test send and the real send share the
    template, macros and Markdown; only image addresses differ."""
    import email_admin
    subject, body = 'What\u2019s new', email_samples.NEWS_BODY
    context = {**email_samples.base_context('news'), **email_admin.news_context(subject, body)}
    _, sent, sent_text = mailer.render('news', context)
    _, preview, preview_text = mailer.render('news', context, preview=True)
    assert preview_text == sent_text
    assert re.sub(r'/static/email/([a-z0-9-]+)\.png', r'cid:\1@neurallog', preview) == sent
    test_context = {**email_samples.base_context('news_test'), **email_admin.news_context(f'[Test] {subject}', body, heading=subject)}
    _, test_html, test_text = mailer.render('news_test', test_context)
    assert 'Test send' in test_html and 'TEST SEND' in test_text and 'Unsubscribe' not in test_html
    for part in email_markdown.sections(body):
        if part['heading']:
            assert part['heading'] in sent and part['heading'] in test_html


def test_news_preheader_drops_markdown_marks():
    import email_admin
    assert '#' not in email_admin.news_context('s', '## New\nThing')['preheader']


def test_catalogue_builds_every_sample(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('email_catalogue', ROOT / 'scripts' / 'email_catalogue.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.build(tmp_path / 'catalogue', eml=True) == len(SAMPLES)
    assert len(list((tmp_path / 'catalogue' / 'eml').glob('*.eml'))) == len(SAMPLES)
    page = (tmp_path / 'catalogue' / 'index.html').read_text(encoding='utf-8')
    data = json.loads(re.search(r'const SAMPLES = (\[.*?\]);\n', page, re.S).group(1).replace('<\\/', '</'))
    assert {item['kind'] for item in data} == set(mailer.KINDS)
    for item in data:
        html = (tmp_path / 'catalogue' / item['file']).read_text(encoding='utf-8')
        for src in re.findall(r'src="\.\./static/email/([a-z0-9-]+\.png)"', html):
            assert (tmp_path / 'catalogue' / 'static' / 'email' / src).exists()
