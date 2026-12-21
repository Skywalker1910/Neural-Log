import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Admin → Email.
 *
 * The status strip says what the backend means in plain words ("off": queued,
 * not sent), with the outbox counts and recent messages. The composer previews
 * the draft in a sandboxed iframe (a script in the preview never runs), sends a
 * test to the admin, and sends to everyone only through a dialog naming a
 * freshly counted number of people; when the number moved, the server's
 * refusal is shown. Past updates list their counts; the do-not-send list adds
 * and removes. At phone width with no sideways scroll, and at desktop width.
 *
 * /api/admin/email/* is a small in-memory fake that behaves like
 * email_admin.py; the server itself is tested in tests/test_email_admin.py.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/email-console')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const requests = []

const now = new Date().toISOString().slice(0, 19).replace('T', ' ')
let recipients = 3
let campaigns = []
let suppressions = [{ address: 'bounced@example.com', reason: 'bounce', created_at: '2026-12-01 10:00:00' }]
const recent = [
  { id: 2, kind: 'weekly_letter', sender: 'letter', to_address: 'ann@example.com', subject: 'Your week in Neural Log: Dec 14 to 20', status: 'queued', attempts: 0, last_error: null, created_at: now, sent_at: null },
  { id: 1, kind: 'app_connected', sender: 'security', to_address: 'ben@example.com', subject: 'Claude can now use your Neural Log', status: 'failed', attempts: 6, last_error: 'timed out', created_at: now, sent_at: null },
]

const OVERVIEW = {
  accounts: { total: 6, synthetic: 0, active: 6, admins: 1, active_this_week: 2 },
  logging: { activities: 40, days: 12 },
  features: { workouts: 1, meals: 2, learning_sessions: 3, goals: 1, habits: 0 },
  registration_mode: 'invite', database_integrity: 'ok', version: '2.6.0', commit: 'unknown',
  backup: { known: false, reason: 'No status yet.' },
}

const escape = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

// The preview server proxies /admin to Flask, which serves the SPA's shell
// there behind admin_required; the test serves that shell itself.
const shell = await (await fetch(baseURL + '/')).text()

async function newPage(viewport, mobile) {
  const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, reducedMotion: 'reduce' })
  await context.route(url => url.pathname === '/admin', route => route.fulfill({ status: 200, contentType: 'text/html', body: shell }))
  await context.route('**/api/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    const payload = () => JSON.parse(request.postData() || '{}')

    if (path.startsWith('/api/admin/email/')) {
      if (method !== 'GET') requests.push(`${method} ${path}${url.search}`)
      if (path === '/api/admin/email/outbox') {
        return json({
          backend: 'off', domain: 'neurallog.adityamore.dev', counts: { queued: 1, failed: 1 }, recent,
          senders: { hello: 'Neural Log <hello@neurallog.adityamore.dev>', news: 'Neural Log News <news@neurallog.adityamore.dev>' },
        })
      }
      if (path === '/api/admin/email/news/recipients') return json({ count: recipients })
      if (path === '/api/admin/email/news/preview') {
        const draft = payload()
        // A script in the email must not run in the admin page.
        return json({
          subject: draft.subject, from: 'Neural Log News <news@neurallog.adityamore.dev>', text: draft.body,
          html: `<!DOCTYPE html><html><body style="background:#000;color:#f5f5f7"><h1>${escape(draft.subject)}</h1><p>${escape(draft.body)}</p><script>parent.document.title = 'pwned'</script></body></html>`,
        })
      }
      if (path === '/api/admin/email/news/test') return json({ success: true, id: 9, to: 'boss@example.com' })
      if (path === '/api/admin/email/news/send') {
        const draft = payload()
        if (draft.confirm_count !== recipients) {
          return json({ success: false, count: recipients, message: `The number of recipients is now ${recipients}, not ${draft.confirm_count}. Check it and confirm again.` }, 409)
        }
        campaigns = [{ id: campaigns.length + 1, subject: draft.subject, body: draft.body, created_at: now, sent_at: now, recipients, created_by: 'boss', counts: { queued: recipients - 1, sent: 1, failed: 0, suppressed: 0 } }, ...campaigns]
        return json({ success: true, campaign_id: campaigns[0].id, queued: recipients })
      }
      if (path === '/api/admin/email/campaigns') return json({ campaigns })
      if (path === '/api/admin/email/suppressions' && method === 'GET') return json({ suppressions })
      if (path === '/api/admin/email/suppressions' && method === 'POST') {
        const address = payload().address.trim().toLowerCase()
        if (!address.includes('@')) return json({ success: false, message: 'That does not look like an email address.' }, 400)
        suppressions = [{ address, reason: 'admin', created_at: now }, ...suppressions]
        return json({ success: true, address })
      }
      if (path === '/api/admin/email/suppressions' && method === 'DELETE') {
        suppressions = suppressions.filter(row => row.address !== url.searchParams.get('address'))
        return json({ success: true })
      }
    }

    let body
    if (path === '/api/current-user') body = { id: 1, user_id: 1, username: 'boss', is_admin: true, leaderboard_opt_out: false }
    else if (path === '/api/admin/stats') body = OVERVIEW
    else if (path === '/api/admin/users') body = []
    else if (path === '/api/admin/invite-codes') body = []
    else if (path === '/api/admin/account-deletions') body = []
    if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return page
}

const fitsPhone = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

try {
  const page = await newPage({ width: 402, height: 874 }, true)
  await page.goto(baseURL + '/admin')
  const console_ = page.getByTestId('email-console')
  await console_.waitFor()
  const title = await page.title()

  // 1. The status strip: "off" explained, counts, recent messages.
  const backend = page.getByTestId('email-backend')
  await backend.getByText('Off', { exact: true }).waitFor()
  assert.match(await backend.innerText(), /queued, not sent\. Set the SMTP settings to send it/)
  const outbox = page.getByRole('definition').filter({ hasText: /^\d+$/ })
  assert.ok(await outbox.count() >= 4)
  assert.match(await console_.innerText(), /Sent from neurallog\.adityamore\.dev/)
  const recentTable = page.getByRole('table', { name: 'Recent email, newest first' })
  assert.match(await recentTable.innerText(), /ann@example\.com[\s\S]*queued[\s\S]*ben@example\.com[\s\S]*failed/)
  assert.ok(await fitsPhone(page), 'status card fits a phone')

  // 2. The composer: nothing to send until both parts are written.
  const send = page.getByRole('button', { name: /^Send to \d+ (person|people)$/ })
  const test = page.getByRole('button', { name: 'Send test to me' })
  assert.ok(await send.isDisabled() && await test.isDisabled())
  await page.getByText('Write a subject and an update to see the email.').waitFor()
  await page.getByLabel('Subject').fill('Neural Log 2.6: email arrives')
  await page.getByLabel('Update').fill('Hello **everyone**.\n\n- The Sunday letter by email\n<b>not bold</b>')
  assert.equal(await send.innerText(), 'Send to 3 people')

  // The preview: the real email in a sandboxed frame, whose script never runs.
  const frame = page.getByTitle('Email preview')
  await frame.waitFor()
  assert.equal(await frame.getAttribute('sandbox'), '')
  await page.frameLocator('iframe[title="Email preview"]').getByRole('heading', { name: 'Neural Log 2.6: email arrives' }).waitFor()
  assert.match(await page.frameLocator('iframe[title="Email preview"]').locator('body').innerText(), /<b>not bold<\/b>/)
  assert.equal(await page.title(), title, 'the preview cannot reach the admin page')
  await page.getByText('From Neural Log News <news@neurallog.adityamore.dev>.').waitFor()
  assert.ok(await fitsPhone(page), 'composer fits a phone')
  await frame.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/composer.png` })

  // 3. A test goes to the admin.
  await test.click()
  await page.getByRole('status').getByText('Test queued for boss@example.com.').waitFor()

  // 4. Send asks first, with a fresh count; Cancel sends nothing.
  recipients = 4
  await send.click()
  let dialog = page.getByRole('dialog', { name: 'Send to 4 people?' })
  await dialog.waitFor()
  assert.match(await dialog.innerText(), /“Neural Log 2\.6: email arrives” goes to 4 people/)
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await dialog.waitFor({ state: 'detached' })
  assert.ok(!requests.some(line => line.startsWith('POST /api/admin/email/news/send')))

  // The number moves while the dialog is open: the server refuses, and says so.
  await send.click()
  dialog = page.getByRole('dialog', { name: 'Send to 4 people?' })
  await dialog.waitFor()
  recipients = 5
  await dialog.getByRole('button', { name: 'Send to 4 people' }).click()
  await page.getByRole('status').getByText('The number of recipients is now 5, not 4. Check it and confirm again.').waitFor()
  assert.equal(campaigns.length, 0)

  // Confirmed against the fresh number: queued, the draft is cleared, and it is listed.
  await send.click()
  dialog = page.getByRole('dialog', { name: 'Send to 5 people?' })
  await dialog.getByRole('button', { name: 'Send to 5 people' }).click()
  await page.getByRole('status').getByText('Queued for 5 people.').waitFor()
  assert.equal(await page.getByLabel('Subject').inputValue(), '')
  const past = page.getByRole('table', { name: 'Product news sent, newest first' })
  await past.getByText('Neural Log 2.6: email arrives').waitFor()
  assert.match(await past.innerText(), /Neural Log 2\.6: email arrives\s+5/)

  // 5. The do-not-send list: a bad address is refused, a good one added, then removed.
  const blocked = page.getByRole('table', { name: 'Blocked addresses' })
  assert.match(await blocked.innerText(), /bounced@example\.com[\s\S]*bounce/)
  await page.getByLabel('Block an address').fill('Spam@Example.com')
  await page.getByRole('button', { name: 'Block', exact: true }).click()
  await blocked.getByText('spam@example.com').waitFor()
  await page.getByRole('button', { name: 'Unblock spam@example.com' }).click()
  await blocked.getByText('spam@example.com').waitFor({ state: 'detached' })
  assert.ok(await fitsPhone(page), 'the whole console fits a phone')

  // Previews aside (one per pause in typing), exactly these writes reached the server.
  assert.ok(requests.includes('POST /api/admin/email/news/preview'))
  assert.deepEqual(requests.filter(line => !line.includes('/preview')), [
    'POST /api/admin/email/news/test',
    'POST /api/admin/email/news/send',
    'POST /api/admin/email/news/send',
    'POST /api/admin/email/suppressions',
    'DELETE /api/admin/email/suppressions?address=spam%40example.com',
  ])
  await page.context().close()

  // 6. Desktop: the draft and its preview side by side.
  const desk = await newPage({ width: 1440, height: 1000 }, false)
  await desk.goto(baseURL + '/admin')
  await desk.getByTestId('email-console').waitFor()
  await desk.getByLabel('Subject').fill('Side by side')
  await desk.getByLabel('Update').fill('A short update.')
  const deskFrame = desk.getByTitle('Email preview')
  await deskFrame.waitFor()
  const [editor, preview] = await Promise.all([desk.getByLabel('Update').boundingBox(), deskFrame.boundingBox()])
  assert.ok(preview.x > editor.x + editor.width - 1 && Math.abs(preview.y - editor.y) < 120, 'editor and preview side by side')
  await desk.getByTestId('email-console').scrollIntoViewIfNeeded()
  await desk.screenshot({ path: `${artifacts}/desktop.png`, fullPage: true })

  assert.deepEqual(errors, [])
  console.log('Email console: backend explained, outbox counts and recent mail, sandboxed preview (script blocked), test to me, send with a fresh count (cancel, refused when it moved, sent), past updates, the do-not-send list, phone and desktop checks passed.')
} finally {
  await browser.close()
}
