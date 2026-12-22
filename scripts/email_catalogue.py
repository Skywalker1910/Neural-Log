"""Build the email catalogue: every email Neural Log sends, rendered from the
production templates with synthetic data, in one local page.

    python scripts/email_catalogue.py            # writes .tmp/email-catalogue/
    python scripts/email_catalogue.py --eml      # and an .eml per sample, via the file backend

Open .tmp/email-catalogue/index.html in a browser. It is a folder of static
files on your own disk: nothing is served, nothing is sent, and .tmp/ is not
committed. The samples are email_samples.py; the templates are the real ones,
rendered by mailer.render, so the catalogue cannot drift from what is sent.

The page lists each sample with its subject, sender, trigger and template
files, shows the HTML at desktop and phone widths (600, 430, 375 and 320 px),
and the plain-text version beside it. Images load from a copy of static/email/.
"""
import argparse
import html
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import email_samples  # noqa: E402
import mailer  # noqa: E402

OUT = ROOT / '.tmp' / 'email-catalogue'

PAGE = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Neural Log emails</title>
<style>
  :root { color-scheme: dark; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { margin: 0; background: #0b0b0c; color: #f5f5f7; display: grid; grid-template-columns: 300px 1fr; height: 100vh; }
  aside { border-right: 1px solid #2a2a2c; overflow: auto; padding: 16px; }
  h1 { font-size: 16px; margin: 0 0 4px; } .sub { color: #a1a1a6; font-size: 12px; margin: 0 0 12px; }
  .filters { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  button { font: inherit; font-size: 12px; color: #f5f5f7; background: #1d1d1f; border: 1px solid #353537; border-radius: 8px; padding: 5px 9px; cursor: pointer; }
  button[aria-pressed="true"] { background: #e5484d; border-color: #e5484d; }
  ul { list-style: none; margin: 0; padding: 0; } li a { display: block; padding: 8px 10px; border-radius: 8px; color: #f5f5f7; text-decoration: none; font-size: 13px; }
  li a span { display: block; color: #8e8e93; font-size: 11px; } li a[aria-current="true"] { background: #252527; }
  main { overflow: auto; padding: 20px 24px; }
  dl { display: grid; grid-template-columns: 110px 1fr; gap: 4px 12px; font-size: 13px; margin: 0 0 16px; } dt { color: #a1a1a6; } dd { margin: 0; word-break: break-word; }
  .bar { display: flex; gap: 6px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
  .panes { display: flex; gap: 20px; align-items: flex-start; flex-wrap: wrap; }
  iframe { border: 1px solid #353537; border-radius: 10px; background: #000; height: 1400px; }
  pre { white-space: pre-wrap; font-size: 12px; line-height: 1.5; background: #1d1d1f; border: 1px solid #353537; border-radius: 10px; padding: 14px; max-width: 520px; margin: 0; }
</style></head><body>
<aside>
  <h1>Neural Log emails</h1><p class="sub">__COUNT__ samples of __KINDS__ kinds, rendered from the production templates with synthetic data.</p>
  <div class="filters" id="filters"></div><ul id="list"></ul>
</aside>
<main><dl id="meta"></dl>
  <div class="bar" id="widths"></div>
  <div class="panes"><iframe id="frame" title="Rendered HTML email"></iframe><pre id="text" aria-label="Plain-text version"></pre></div>
</main>
<script>
const SAMPLES = __DATA__;
const CATEGORIES = { all: 'All', hello: 'Getting in', security: 'Security', update: 'Account', letter: 'Weekly letter', news: 'News' };
const WIDTHS = [600, 430, 375, 320];
let category = 'all', current = SAMPLES[0].id, width = 600;
const $ = (id) => document.getElementById(id);
function render() {
  $('filters').replaceChildren(...Object.entries(CATEGORIES).map(([key, label]) => {
    const b = document.createElement('button'); b.textContent = label; b.setAttribute('aria-pressed', key === category);
    b.onclick = () => { category = key; render(); }; return b; }));
  const shown = SAMPLES.filter((s) => category === 'all' || s.category === category);
  $('list').replaceChildren(...shown.map((s) => { const li = document.createElement('li'); const a = document.createElement('a');
    a.href = '#' + s.id; a.textContent = s.title; const k = document.createElement('span'); k.textContent = s.kind; a.append(k);
    a.setAttribute('aria-current', s.id === current); a.onclick = (e) => { e.preventDefault(); current = s.id; render(); }; li.append(a); return li; }));
  const s = SAMPLES.find((x) => x.id === current);
  $('meta').replaceChildren(...[['Kind', s.kind], ['Subject', s.subject], ['From', s.from], ['Trigger', s.trigger], ['Templates', s.templates.join(', ')], ['Size', s.size]]
    .flatMap(([k, v]) => { const dt = document.createElement('dt'); dt.textContent = k; const dd = document.createElement('dd'); dd.textContent = v; return [dt, dd]; }));
  $('widths').replaceChildren(...WIDTHS.map((w) => { const b = document.createElement('button'); b.textContent = w === 600 ? 'Desktop 600' : 'Phone ' + w;
    b.setAttribute('aria-pressed', w === width); b.onclick = () => { width = w; render(); }; return b; }));
  if ($('frame').dataset.src !== s.file) { $('frame').src = s.file; $('frame').dataset.src = s.file; }
  $('frame').style.width = width + 'px';
  $('text').textContent = s.text;
}
const fromHash = SAMPLES.find((s) => '#' + s.id === location.hash); if (fromHash) current = fromHash.id;
render();
</script></body></html>'''


def build(out=OUT, eml=False):
    if out.exists():
        shutil.rmtree(out)
    (out / 'emails').mkdir(parents=True)
    shutil.copytree(mailer.EMAIL_ASSET_DIR, out / 'static' / 'email')
    data = []
    for sample in email_samples.samples():
        subject, body, text = email_samples.render(sample, preview=True, asset_base='..')
        (out / 'emails' / f'{sample.id}.html').write_text(body, encoding='utf-8')
        size = len(email_samples.render(sample)[1].encode('utf-8'))
        data.append({'id': sample.id, 'kind': sample.kind, 'title': sample.title, 'category': sample.category,
                     'subject': subject, 'from': mailer.sender_address(sample.category), 'trigger': sample.trigger,
                     'templates': list(sample.templates), 'file': f'emails/{sample.id}.html', 'text': text,
                     'size': f'{size / 1024:.1f} KB of HTML (Gmail clips at about 102 KB)'})
    page = (PAGE.replace('__DATA__', json.dumps(data).replace('</', '<\\/'))
            .replace('__COUNT__', str(len(data)))
            .replace('__KINDS__', str(len({item['kind'] for item in data}))))
    (out / 'index.html').write_text(page, encoding='utf-8')
    if eml:
        write_eml(out / 'eml')
    return len(data)


def write_eml(folder):
    """One .eml per sample, built and written exactly as the file backend does."""
    os.environ['NEURAL_LOG_EMAIL_DIR'] = str(folder)
    for sample in email_samples.samples():
        subject, body, text = email_samples.render(sample)
        row = {'sender': mailer.KINDS[sample.kind].sender, 'to_address': 'reader@example.com', 'subject': subject,
               'html_body': body, 'text_body': text, 'headers_json': json.dumps(
                   {'List-Unsubscribe': f'<{sample.context["unsubscribe_url"]}>'} if sample.context.get('unsubscribe_url') else {})}
        mailer._send_file(mailer.build_message(row))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--eml', action='store_true', help='also write .eml files via the file backend')
    args = parser.parse_args()
    count = build(args.out, args.eml)
    print(f'{count} emails in {html.escape(str(args.out))}{os.sep}index.html')
