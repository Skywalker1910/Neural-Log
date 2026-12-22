"""A small, safe slice of Markdown for email: the letter's text and product news.

Two kinds of text end up inside an email's HTML that nobody here wrote by hand:
the weekly letter, which the model writes, and product news, which an admin
types into a box. Both are written in the same loose style - paragraphs, the
odd **bold**, a list of points, a link - and neither must be able to put
markup of its own into an email. A model that echoes a journal line containing
`<img onerror=...>`, or an admin who pastes from somewhere, should produce text
on the page, never a tag.

So this does the opposite of a Markdown library. Everything is escaped first,
and only these are given meaning:

- a blank line starts a new paragraph; a single line break is kept as `<br>`;
- lines starting with `- `, `* ` or `• ` form a bulleted list;
- `**bold**`;
- links: `[label](https://...)` and bare `http://` or `https://` addresses.
  Any other scheme (`javascript:`, `data:`, `mailto:`) is left as plain text,
  and an address can hold no quote, space or angle bracket, so it cannot
  leave its attribute.

Headings, images, tables, raw HTML and everything else stay as the characters
typed. The output carries inline styles, because email clients ignore style
sheets; they match the `p` macro in templates/email/_macros.html.

The plain-text half of an email gets the text as written (`to_text`), which
already reads well: that is what this style of Markdown was made for.
"""
import re

from markupsafe import Markup, escape

#: Inline styles, as in templates/email/_macros.html.
P_STYLE = 'margin:0 0 16px 0;font-size:16px;line-height:1.6;color:#f5f5f7;'
UL_STYLE = 'margin:0 0 16px 0;padding:0 0 0 22px;font-size:16px;line-height:1.6;color:#f5f5f7;'
LI_STYLE = 'margin:0 0 6px 0;'
A_STYLE = 'color:#f5f5f7;text-decoration:underline;text-decoration-color:#48484a;text-underline-offset:3px;'

#: The same pieces set for the weekly letter's paper (#f1ede3, ink #1b1915, Georgia).
_SERIF = "font-family:Georgia,'Times New Roman',Times,serif;"
TONES = {
    'dark': {'p': P_STYLE, 'ul': UL_STYLE, 'a': A_STYLE},
    'paper': {
        'p': 'margin:0 0 14px 0;' + _SERIF + 'font-size:16px;line-height:1.65;color:#1b1915;',
        'ul': 'margin:0 0 14px 0;padding:0 0 0 20px;' + _SERIF + 'font-size:16px;line-height:1.65;color:#1b1915;',
        'a': 'color:#1b1915;text-decoration:underline;text-underline-offset:3px;',
    },
}

_BULLET = re.compile(r'^\s*[-*\u2022]\s+(.*)$')
# What an address may hold: no space, quote, backtick, backslash or angle
# bracket, so it can never close the href it is put in.
_URL_CHARS = r'[^\s<>"\'`\\]+'
_LINK_URL_CHARS = r'[^\s<>"\'`\\)]+'   # and no ")", which ends a [label](address)
_INLINE = re.compile(
    r'\[(?P<label>[^\[\]\n]{1,300})\]\((?P<href>https?://' + _LINK_URL_CHARS + r')\)'
    r'|(?P<bare>https?://' + _URL_CHARS + r')'
    r'|\*\*(?P<bold>[^\s*](?:[^\n]*?[^\s*])??)\*\*',
    re.IGNORECASE,
)
_TRAILING = '.,;:!?)\'"'


def _link(href, label, style=A_STYLE):
    return Markup('<a href="{}" style="{}">{}</a>').format(href, Markup(style), label)


def inline(text, tone='dark'):
    """One line of text: escaped, with **bold** and http(s) links made real."""
    link_style = TONES[tone]['a']
    out = []
    position = 0
    for match in _INLINE.finditer(text):
        out.append(escape(text[position:match.start()]))
        if match.group('label') is not None:
            out.append(_link(match.group('href'), escape(match.group('label')), link_style))
        elif match.group('bare') is not None:
            url = match.group('bare')
            trail = ''
            while url and url[-1] in _TRAILING:
                trail = url[-1] + trail
                url = url[:-1]
            if re.match(r'^https?://[^/]', url, re.IGNORECASE):
                out.append(_link(url, escape(url), link_style))
            else:
                out.append(escape(url))
            out.append(escape(trail))
        else:
            out.append(Markup('<strong>{}</strong>').format(inline(match.group('bold'), tone)))
        position = match.end()
    out.append(escape(text[position:]))
    return Markup('').join(out)


def _blocks(text):
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    return [block for block in re.split(r'\n[ \t]*\n', text.strip()) if block.strip()]


def to_html(text, tone='dark'):
    """The text as email-safe HTML (a Markup string), in the 'dark' card's
    styles or on the letter's 'paper'."""
    styles = TONES[tone]
    parts = []
    for block in _blocks(text):
        lines = [line.rstrip() for line in block.split('\n')]
        run, items = [], []

        def flush_paragraph():
            if run:
                body = Markup('<br>\n').join(inline(line.strip(), tone) for line in run)
                parts.append(Markup('<p style="{}">{}</p>').format(Markup(styles['p']), body))
                run.clear()

        def flush_list():
            if items:
                body = Markup('').join(Markup('<li style="{}">{}</li>').format(Markup(LI_STYLE), inline(item, tone))
                                       for item in items)
                parts.append(Markup('<ul style="{}">{}</ul>').format(Markup(styles['ul']), body))
                items.clear()

        for line in lines:
            bullet = _BULLET.match(line)
            if bullet:
                flush_paragraph()
                items.append(bullet.group(1).strip())
            elif line.strip():
                flush_list()
                run.append(line)
        flush_paragraph()
        flush_list()
    return Markup('\n').join(parts)


def to_text(text):
    """The text for a plain-text email: as written, with tidy line endings."""
    return (text or '').replace('\r\n', '\n').replace('\r', '\n').strip()


# --- product news sections -------------------------------------------------------------
#
# Product news may be split into sections with a line starting `## `, e.g.
#
#     A short introduction.
#
#     ## New
#     - Your letter now has numbers.
#
#     ## Fixes
#     - Notes no longer pile up.
#
# Each section's heading is escaped text like everything else; if it names a
# known kind of change it gets that kind's icon (an EMAIL_ASSETS name). A body
# with no `## ` line is one untitled section - exactly what news looked like
# before sections existed, so earlier campaigns render as they always did.

_HEADING = re.compile(r'^##[ \t]+(\S.*?)[ \t#]*$')
SECTION_ICONS = (
    (('new', 'feature', 'highlight', 'introducing'), 'icon-sparkles-goals'),
    (('improve', 'better', 'faster', 'polish', 'change'), 'icon-zap-goals'),
    (('fix', 'bug', 'repair'), 'icon-bug-goals'),
)


def section_icon(heading):
    words = (heading or '').lower()
    for keys, name in SECTION_ICONS:
        if any(key in words for key in keys):
            return name
    return None


def sections(text):
    """[{heading, icon, html, text}] - the intro first, with heading ''."""
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    found, heading, lines = [], '', []

    def close():
        body = '\n'.join(lines).strip()
        if body or heading:
            found.append({'heading': heading, 'icon': section_icon(heading),
                          'html': to_html(body), 'text': to_text(body)})

    for line in text.split('\n'):
        match = _HEADING.match(line)
        if match:
            close()
            heading, lines = match.group(1).strip()[:80], []
        else:
            lines.append(line)
    close()
    return found
