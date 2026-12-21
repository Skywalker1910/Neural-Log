"""email_markdown: the only Markdown that reaches an email's HTML, and none of the HTML."""
import pytest

import email_markdown as md


def html(text):
    return str(md.to_html(text))


def test_paragraphs_line_breaks_and_bold():
    out = html('First **bold** line\nsecond line\n\nNew paragraph')
    assert out.count('<p ') == 2
    assert '<strong>bold</strong>' in out
    assert 'First <strong>bold</strong> line<br>\nsecond line' in out


def test_bullet_lists():
    out = html('Changes:\n- one\n* two\n\u2022 **three**\nafter')
    assert out.count('<ul ') == 1 and out.count('<li ') == 3
    assert '<li style="margin:0 0 6px 0;"><strong>three</strong></li>' in out
    assert out.index('Changes:') < out.index('<ul') < out.index('after')


def test_links_labelled_and_bare():
    out = html('See [the notes](https://example.com/a?b=1&c=2) or https://example.com/x.')
    assert '<a href="https://example.com/a?b=1&amp;c=2" style=' in out
    assert '>the notes</a>' in out
    # Trailing punctuation stays outside the link.
    assert '<a href="https://example.com/x" style=' in out and '</a>.' in out


@pytest.mark.parametrize('attack', [
    '<script>alert(1)</script>',
    '<img src=x onerror=alert(1)>',
    '<a href="javascript:alert(1)">x</a>',
    '"><svg onload=alert(1)>',
    '<style>body{display:none}</style>',
    '<!-- comment --><iframe src="https://evil.example"></iframe>',
])
def test_raw_html_is_always_text(attack):
    out = html(attack)
    assert '<script' not in out and '<img' not in out and '<svg' not in out
    assert '<iframe' not in out and '<style' not in out and '<!--' not in out
    assert '&lt;' in out


@pytest.mark.parametrize('link', [
    '[click](javascript:alert(1))',
    '[click](JavaScript:alert(1))',
    '[click](data:text/html,<script>alert(1)</script>)',
    '[mail](mailto:a@b.co)',
    'javascript:alert(document.cookie)',
    '[x](vbscript:msgbox(1))',
])
def test_only_http_links_become_links(link):
    out = html(link)
    assert '<a ' not in out
    assert 'href' not in out


def test_an_address_cannot_leave_its_attribute():
    out = html('[ok](https://e.com/"onmouseover=alert(1))')
    assert 'href="https://e.com/"' in out
    assert '"onmouseover' not in out and '&#34;onmouseover' in out
    out = html("https://e.com/'onmouseover=alert(1)")
    assert "href=\"https://e.com/\"" in out and "&#39;onmouseover" in out


def test_label_markup_is_escaped():
    out = html('[<b>x</b>](https://example.com)')
    assert '>&lt;b&gt;x&lt;/b&gt;</a>' in out


def test_bold_markers_without_text_are_left_alone():
    assert '<strong>' not in html('** **')
    assert html('**a**b**c**').count('<strong>') == 2


def test_empty_and_text():
    assert html('') == ''
    assert html('\n\n  \n') == ''
    assert md.to_text('a\r\nb\r\n') == 'a\nb'
