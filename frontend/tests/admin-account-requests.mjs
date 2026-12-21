import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Admin → Account requests.
 *
 * The pending list (name, email, note, date), Approve behind a confirmation,
 * Decline with "Send a polite note" on and off, the decided list behind its
 * toggle, and "Invite by email" - including the case where the address cannot
 * be emailed and the code is shown instead. At phone width with no sideways
 * scroll, and once at desktop width.
 *
 * /api/admin/account-requests and friends are an in-memory fake that behaves
 * like account_requests.py, so this checks what the section does with it; the
 * server itself is tests/test_account_requests.py.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/admin-account-requests')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const requests = []

let rows = []
let nextId = 10
const reset = () => {
  rows = [
    { id: 1, name: 'Dana Scully', email: 'dana@example.com', note: 'Friend of Alice.\nWants to track sleep.', status: 'pending',
      created_at: '2026-12-20 09:00:00', decided_at: null, decided_by: null, invite_code: null, invite_used_by: null,
      invite_revoked: false, has_account: false },
    { id: 2, name: 'Fox Mulder', email: 'fox@example.com', note: null, status: 'pending',
      created_at: '2026-12-19 09:00:00', decided_at: null, decided_by: null, invite_code: null, invite_used_by: null,
      invite_revoked: false, has_account: false },
    { id: 3, name: 'Walter Skinner', email: 'walter@example.com', note: 'Spam?', status: 'pending',
      created_at: '2026-12-18 09:00:00', decided_at: null, decided_by: null, invite_code: null, invite_used_by: null,
      invite_revoked: false, has_account: false },
    { id: 4, name: 'Monica Reyes', email: 'monica@example.com', note: null, status: 'approved',
      created_at: '2026-11-02 09:00:00', decided_at: '2026-11-03 09:00:00', decided_by: 'alice', invite_code: 'old',
      invite_used_by: 'monica', invite_revoked: false, has_account: true },
  ]
}
reset()

const OVERVIEW = {
  accounts: { total: 3, synthetic: 0, active: 3, admins: 1, active_this_week: 2 },
  logging: { activities: 10, days: 5 },
  features: { workouts: 1, meals: 2, learning_sessions: 3, goals: 4, habits: 5 },
  registration_mode: 'invite', database_integrity: 'ok', version: '2.6.0', commit: 'unknown',
  backup: { known: false, reason: 'no status file' },
}

const invite = (row, emailed = true) => ({
  success: true, code: `code-${row.id}`, emailed, signup_url: `https://x.test/login?invite=code-${row.id}#register`,
  message: emailed ? 'Invitation sent.' : 'Approved, but the invitation could not be emailed to that address. Share the code yourself.',
})

async function newPage(viewport, mobile) {
  const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, reducedMotion: 'reduce' })
  // The preview proxies /admin to Flask, as the dev server does; here the SPA's
  // own index.html answers it, as Flask's index() would in production.
  await context.route(url => new URL(url).pathname === '/admin', async route => {
    const response = await route.fetch({ url: baseURL + '/' })
    await route.fulfill({ response })
  })
  await context.route('**/api/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

    if (path === '/api/admin/account-requests' && method === 'GET') {
      const all = url.searchParams.get('status') === 'all'
      const shown = rows.filter(row => all || row.status === 'pending')
      return json({ requests: shown, pending: rows.filter(row => row.status === 'pending').length, retention_days: 90 })
    }
    let match = path.match(/^\/api\/admin\/account-requests\/(\d+)\/(approve|decline)$/)
    if (match && method === 'POST') {
      const body = request.postDataJSON() ?? {}
      requests.push(`${match[2]} ${match[1]}${match[2] === 'decline' ? ` notify=${body.notify}` : ''}`)
      const row = rows.find(item => item.id === Number(match[1]))
      if (match[2] === 'approve') {
        Object.assign(row, { status: 'approved', decided_by: 'alice', decided_at: '2026-12-21 10:00:00', invite_code: `code-${row.id}` })
        return json(invite(row))
      }
      Object.assign(row, { status: 'declined', decided_by: 'alice', decided_at: '2026-12-21 10:00:00' })
      return json({ success: true, emailed: body.notify === true })
    }
    if (path === '/api/admin/invitations' && method === 'POST') {
      const body = request.postDataJSON()
      requests.push(`invite ${body.email}`)
      if (!body.email.includes('@')) return json({ success: false, message: 'Enter an email address like name@example.com.' }, 400)
      const row = { id: nextId++, name: body.name, email: body.email, note: null, status: 'approved', created_at: '2026-12-21 10:00:00',
        decided_at: '2026-12-21 10:00:00', decided_by: 'alice', invite_code: 'x', invite_used_by: null, invite_revoked: false, has_account: false }
      rows.push(row)
      return json(invite(row, body.email !== 'bounced@example.com'))
    }

    let body
    if (path === '/api/current-user') body = { id: 1, username: 'alice', is_admin: true, leaderboard_opt_out: false }
    else if (path === '/api/admin/stats') body = OVERVIEW
    else if (path === '/api/admin/users' || path === '/api/admin/invite-codes' || path === '/api/admin/account-deletions') body = []
    if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return page
}

const fitsPhone = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)
const list = page => page.getByRole('list', { name: 'Account requests' })
const item = (page, name) => list(page).getByRole('listitem', { name, exact: true })

try {
  const page = await newPage({ width: 402, height: 874 }, true)
  await page.goto(baseURL + '/admin')

  // 1. Pending requests, newest first, with name, email, note and date.
  await item(page, 'Dana Scully').waitFor()
  assert.equal(await list(page).getByRole('listitem').count(), 3)
  const dana = await item(page, 'Dana Scully').innerText()
  assert.match(dana, /dana@example\.com[\s\S]*Friend of Alice\.\s+Wants to track sleep\.[\s\S]*Asked Dec 20, 2026/)
  await page.getByText('3 waiting').waitFor()
  assert.equal(await item(page, 'Monica Reyes').count(), 0, 'decided ones are hidden at first')
  assert.ok(await fitsPhone(page))
  await item(page, 'Dana Scully').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/pending.png` })

  // 2. Approve asks first; Cancel leaves it alone.
  await page.getByRole('button', { name: 'Approve Dana Scully' }).click()
  let dialog = page.getByRole('dialog', { name: 'Invite Dana Scully?' })
  await dialog.getByText('dana@example.com gets a single-use invite code').waitFor()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await dialog.waitFor({ state: 'detached' })
  assert.deepEqual(requests, [])

  await page.getByRole('button', { name: 'Approve Dana Scully' }).click()
  await page.getByRole('dialog', { name: 'Invite Dana Scully?' }).getByRole('button', { name: 'Send invitation' }).click()
  await page.getByText('Invitation sent to dana@example.com.').waitFor()
  await item(page, 'Dana Scully').waitFor({ state: 'detached' })
  await page.getByText('2 waiting').waitFor()

  // 3. Decline with the polite note (on by default), then without it.
  await page.getByRole('button', { name: 'Decline Fox Mulder' }).click()
  dialog = page.getByRole('dialog', { name: 'Decline Fox Mulder?' })
  assert.ok(await dialog.getByRole('checkbox', { name: /Send a polite note/ }).isChecked())
  assert.ok(await fitsPhone(page))
  await page.screenshot({ path: `${artifacts}/decline.png` })
  await dialog.getByRole('button', { name: 'Decline' }).click()
  await page.getByText('Declined, and a short note is on its way to fox@example.com.').waitFor()

  await page.getByRole('button', { name: 'Decline Walter Skinner' }).click()
  dialog = page.getByRole('dialog', { name: 'Decline Walter Skinner?' })
  await dialog.getByRole('checkbox', { name: /Send a polite note/ }).uncheck()
  await dialog.getByRole('button', { name: 'Decline' }).click()
  await page.getByText("Declined Walter Skinner's request.").waitFor()
  await page.getByText('No requests waiting.').waitFor()
  assert.deepEqual(requests, ['approve 1', 'decline 2 notify=true', 'decline 3 notify=false'])

  // 4. The decided ones, behind the toggle, each with what became of it.
  await page.getByRole('checkbox', { name: 'Show decided requests' }).check()
  await item(page, 'Monica Reyes').waitFor()
  assert.match(await item(page, 'Monica Reyes').innerText(), /Signed up as monica/)
  assert.match(await item(page, 'Dana Scully').innerText(), /Invited by alice, not used yet/)
  assert.match(await item(page, 'Fox Mulder').innerText(), /Declined by alice/)
  assert.equal(await page.getByRole('button', { name: /^Approve / }).count(), 0)
  assert.ok(await fitsPhone(page))

  // 5. Invite by email: a bad address keeps the dialog open with the reason.
  await page.getByRole('button', { name: 'Invite by email' }).click()
  dialog = page.getByRole('dialog', { name: 'Invite by email' })
  const send = dialog.getByRole('button', { name: 'Send invitation' })
  assert.ok(await send.isDisabled())
  await dialog.getByLabel('Name').fill('John Doggett')
  await dialog.getByLabel('Email').fill('john')
  await send.click()
  await dialog.getByText('Enter an email address like name@example.com.').waitFor()
  await dialog.getByLabel('Email').fill('john@example.com')
  assert.ok(await fitsPhone(page))
  await page.screenshot({ path: `${artifacts}/invite.png` })
  await send.click()
  await dialog.waitFor({ state: 'detached' })
  await page.getByText('Invitation sent to john@example.com.').waitFor()
  await item(page, 'John Doggett').waitFor()

  // An address that cannot be emailed: the code is shown to share by hand.
  await page.getByRole('button', { name: 'Invite by email' }).click()
  dialog = page.getByRole('dialog', { name: 'Invite by email' })
  await dialog.getByLabel('Name').fill('Bounce Person')
  await dialog.getByLabel('Email').fill('bounced@example.com')
  await dialog.getByLabel('Email').press('Enter')
  await page.getByText(/could not be emailed[\s\S]*Code: code-11/).waitFor()
  assert.deepEqual(requests.slice(3), ['invite john', 'invite john@example.com', 'invite bounced@example.com'])
  await page.context().close()

  // 6. Desktop: the card sits above Invite codes.
  reset()
  const desk = await newPage({ width: 1280, height: 900 }, false)
  await desk.goto(baseURL + '/admin')
  await item(desk, 'Dana Scully').waitFor()
  const card = await list(desk).boundingBox()
  const codes = await desk.getByText('Invite codes', { exact: true }).boundingBox()
  assert.ok(card.y < codes.y, 'Account requests comes before Invite codes')
  const [approveBox, nameBox] = await Promise.all([
    desk.getByRole('button', { name: 'Approve Dana Scully' }).boundingBox(),
    item(desk, 'Dana Scully').getByText('Dana Scully', { exact: true }).boundingBox(),
  ])
  assert.ok(Math.abs(approveBox.y - nameBox.y) < 24 && approveBox.x > nameBox.x, 'actions sit beside the request')
  await list(desk).scrollIntoViewIfNeeded()
  await desk.screenshot({ path: `${artifacts}/desktop.png` })
  await desk.context().close()

  assert.deepEqual(errors, [])
  console.log('Admin account requests: pending list with notes and dates, approve behind a confirmation, decline with and without the note, the decided toggle, invite by email (bad address, sent, not emailable), phone and desktop checks passed.')
} finally {
  await browser.close()
}
