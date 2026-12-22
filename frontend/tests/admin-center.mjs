import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

import { DEVICES, OVERVIEW, STATS, adminURL, expectedFetchError, signedInSession } from './admin-fixtures.mjs'

/**
 * The admin center, end to end against a fake admin API.
 *
 * Sign-in (a wrong code gets the one generic message; a rate limit says when
 * to retry), the zone grid with live summaries, every zone opened from its
 * tile, a reload that keeps your place, a dangerous action that asks for a
 * fresh code (a wrong one, then the right one, then the action goes through),
 * signing out when the server says the session ended, and the screen for a
 * device that is not enrolled. At desktop 1280 and phone 360 widths, with no
 * sideways scroll and no console errors.
 *
 * Serve dist-admin first:
 *   npx vite preview --config vite.admin.config.ts --port 4174
 */

const artifacts = resolve('../.pytest_cache/ui/admin-center')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const writes = []

const ZONES = [
  ['overview', 'Overview', 'Background jobs'],
  ['people', 'People', 'Accounts'],
  ['access', 'Access', 'Invite codes'],
  ['email', 'Email', 'Write an update'],
  ['pulse', 'Pulse', 'Pulse spend'],
  ['content', 'Content', 'Core survey'],
  ['security', 'Security', 'Audit log'],
  ['devices', 'Devices', 'Enrolled devices'],
  ['system', 'System', 'Migrations'],
]

const USERS = [
  { id: 1, username: 'ann', email: 'ann@example.com', is_active: true, leaderboard_opt_out: false, is_synthetic: false, email_confirmed: true, pending_deletion: false,
    created_at: '2026-01-02 10:00:00', activity_count: 200, logged_days: 90, last_logged_on: '2026-12-20', total_xp: 12400 },
  { id: 2, username: 'ben', email: null, is_active: true, leaderboard_opt_out: false, is_synthetic: false,
    created_at: '2026-03-02 10:00:00', activity_count: 12, logged_days: 5, last_logged_on: '2026-12-01', total_xp: 300 },
  { id: 3, username: 'synthetic-sam', email: null, is_active: true, leaderboard_opt_out: true, is_synthetic: true,
    created_at: '2026-03-02 10:00:00', activity_count: 50, logged_days: 30, last_logged_on: '2026-12-19', total_xp: 2000 },
  { id: 4, username: 'cora-with-a-very-long-username-indeed', email: 'cora@example.com', is_active: false, leaderboard_opt_out: false,
    is_synthetic: false, pending_deletion: true, created_at: '2026-05-02 10:00:00', activity_count: 3, logged_days: 1, last_logged_on: null, total_xp: 10 },
]

function newState() {
  return { signedIn: false, steppedUp: false, sessionEnded: false, device: true, rateLimited: false, users: structuredClone(USERS) }
}

async function newPage(state, width, mobile = false) {
  const context = await browser.newContext({ viewport: { width, height: 900 }, isMobile: mobile, hasTouch: mobile, reducedMotion: 'reduce' })
  await context.route('**/api/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    const method = request.method()
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    const payload = () => request.postDataJSON() ?? {}
    if (method !== 'GET') writes.push(`${method} ${path}`)

    if (!state.device) return json({ error: 'device_required', message: 'This device is not enrolled.' }, 403)

    if (path === '/api/admin/auth/login') {
      if (state.rateLimited) return json({ error: 'rate_limited', message: 'Too many attempts.', retry_after: 90 }, 429)
      const { username, password, code } = payload()
      if (username !== 'boss' || password !== 'correct horse' || code !== '123456') {
        return json({ error: 'invalid_credentials', message: 'That did not work.' }, 401)
      }
      state.signedIn = true
      return json(signedInSession())
    }
    if (path === '/api/admin/auth/session') return json(state.signedIn ? signedInSession() : { signed_in: false })
    if (!state.signedIn || state.sessionEnded) return json({ error: 'signed_out', message: 'Sign in again.' }, 401)
    if (path === '/api/admin/auth/logout') { state.signedIn = false; return json({ success: true }) }
    if (path === '/api/admin/auth/confirm') {
      if (payload().code !== '654321') return json({ error: 'invalid_code', message: 'That code did not work.' }, 400)
      state.steppedUp = true
      return json({ stepped_up_until: new Date(Date.now() + 5 * 60_000).toISOString() })
    }

    let match = path.match(/^\/api\/admin\/users\/(\d+)$/)
    if (match && method === 'DELETE') {
      if (!state.steppedUp) return json({ error: 'confirm_required', message: 'Confirm with a fresh code.' }, 428)
      state.users = state.users.filter(user => user.id !== Number(match[1]))
      return json({ success: true })
    }
    if (match && method === 'GET') {
      const user = state.users.find(row => row.id === Number(match[1]))
      if (!user) return json({ error: 'not_found', message: 'No such account.' }, 404)
      return json({
        user,
        email: { address: user.email, verified_at: user.email ? '2026-02-01 10:00:00' : null, preferences: user.email ? { weekly_letter: true, product_news: false } : null },
        deletion: null,
        connections: user.id === 1 ? [{ id: 5, client_name: 'Claude', created_at: '2026-12-01 10:00:00', last_used_at: '2026-12-20 10:00:00' }] : [],
        failed_sign_ins_24h: user.id === 1 ? 2 : 0,
        counts: { activities: user.activity_count, logged_days: user.logged_days, workouts: 3, meals: 7 },
      })
    }

    match = path.match(/^\/api\/admin\/survey\/core\/(\d+)$/)
    if (match && method === 'PUT') return json({ id: 'q-1', db_id: Number(match[1]), ...payload() })

    let body
    switch (path) {
      case '/api/admin/overview': body = { ...OVERVIEW, accounts: { ...OVERVIEW.accounts, total: state.users.length } }; break
      case '/api/admin/stats': body = STATS; break
      case '/api/admin/users': body = state.users; break
      case '/api/admin/account-deletions': body = [{ id: 4, username: 'cora-with-a-very-long-username-indeed', email: 'cora@example.com', created_at: '2026-05-02 10:00:00', deletion_requested_at: '2026-12-01 10:00:00', purge_after: '2026-12-31 10:00:00' }]; break
      case '/api/admin/registration': body = { mode: 'invite' }; break
      case '/api/admin/account-requests': body = { requests: [], pending: 0, retention_days: 90 }; break
      case '/api/admin/invite-codes': body = [{ id: 1, code: 'ABCD-EFGH-IJKL', label: 'For Dana', created_by: 'boss', used_by: null, created_at: '2026-12-01 10:00:00', used_at: null, revoked: 0 }]; break
      case '/api/admin/email/outbox': body = { backend: 'smtp', domain: 'neurallog.adityamore.dev', counts: { sent: 9, failed: 1, queued: 4 }, senders: { hello: 'Neural Log <hello@neurallog.adityamore.dev>' }, recent: [] }; break
      case '/api/admin/email/news/recipients': body = { count: 3 }; break
      case '/api/admin/email/campaigns': body = { campaigns: [] }; break
      case '/api/admin/email/suppressions': body = { suppressions: [] }; break
      case '/api/admin/ai-usage': body = {
        days: 30, estimated: true, configured: true, chat_model: 'gpt-5-mini', extraction_model: 'gpt-5-nano', monthly_budget_usd: 5,
        totals: { calls: 140, failures: 1, input_tokens: 230000, output_tokens: 41000, cached_input_tokens: 90000, estimated_cost_usd: 1.37 },
        by_feature: [{ feature: 'chat', calls: 120, estimated_cost_usd: 1.2 }], by_day: [],
      }; break
      case '/api/admin/ai-actions': body = { days: 30, total: 4, types: [{ type: 'log_meal', applied: 4, undone: 1, corrected: 0, corrected_by_hand: 0, people: 2, revision_rate: 0.25 }] }; break
      case '/api/admin/pulse-traces': body = { days: 30, estimated: true, summary: { turns: 0 }, page: 1, pages: 0, per_page: 20, total: 0, traces: [] }; break
      case '/api/admin/survey/core': body = { questions: [
        { id: 'q-1', db_id: 11, position: 1, name: 'Woke up before 7?', type: 'yes-no', icon: 'sun', weight: 2, is_core: true },
        { id: 'q-2', db_id: 12, position: 2, name: 'When did you go to bed?', type: 'time', icon: 'sleep', weight: 1, is_core: true, options: ['Before 10', '10-11', 'After 11'] },
      ] }; break
      case '/api/admin/security/audit': body = { entries: [
        { id: 31, admin: 'boss', action: 'user.suspend', target_type: 'user', target_id: 4, detail: { reason: 'spam' }, outcome: 'ok', ip: '203.0.113.9', created_at: '2026-12-21 09:00:00' },
        { id: 30, admin: 'boss', action: 'auth.login', target_type: null, target_id: null, detail: null, outcome: 'ok', ip: '203.0.113.9', created_at: '2026-12-21 08:59:00' },
      ], next_before: null }; break
      case '/api/admin/security/sign-ins': body = {
        app_failures: [{ username: 'ann', ip: '198.51.100.7', attempts: 3, last_at: '2026-12-21 07:00:00' }],
        locked: [{ ip: '198.51.100.8', retry_after: 600 }],
        admin_failures: [{ username: 'root', ip: '192.0.2.1', reason: 'device', created_at: '2026-12-20 23:00:00' }],
      }; break
      case '/api/admin/security/connections': body = { connections: [{ id: 5, username: 'ann', user_id: 1, client_name: 'Claude', created_at: '2026-12-01 10:00:00', last_used_at: '2026-12-20 10:00:00' }] }; break
      case '/api/admin/security/sessions': body = { sessions: [
        { id: 77, admin: 'boss', device_label: 'Studio desktop', fingerprint_tail: '9f3a', ip: '203.0.113.9', user_agent: 'Chrome', created_at: '2026-12-21 08:59:00', last_seen_at: '2026-12-21 09:10:00', expires_at: '2026-12-21 16:59:00', current: true },
      ] }; break
      case '/api/admin/devices': body = DEVICES; break
      case '/api/admin/system': body = {
        version: '2.7.0', commit: 'abcdef1', python: '3.13.1', sqlite: '3.47.0',
        database: { size_bytes: 5_242_880, wal_bytes: 65_536, integrity: 'ok' },
        migrations: { applied: 43, latest: '043_drop_is_admin', pending: [] },
        backup: { known: true, ok: true, offsite: true, age_hours: 6, stale: false },
        config: [{ name: 'NEURAL_LOG_ADMIN_KEY', set: true }, { name: 'OPENAI_API_KEY', set: false }],
        tables: [{ name: 'users', rows: 6 }, { name: 'daily_log', rows: 480 }],
      }; break
    }
    if (body === undefined) return json({ error: 'no_fixture', message: `No fixture for ${method} ${path}` }, 503)
    return json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(`pageerror: ${error.message}`))
  page.on('console', message => {
    if (message.type() === 'error' && !expectedFetchError(message.text())) errors.push(`console: ${message.text()} @ ${message.location().url}`)
  })
  return page
}

const fits = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

async function signIn(page, code = '123456') {
  await page.getByLabel('Username').fill('boss')
  await page.getByLabel('Password').fill('correct horse')
  await page.getByLabel('One-time code').fill(code)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

async function openEachZone(page, width) {
  for (const [id, title, marker] of ZONES) {
    await page.goto(`${adminURL}/#/`)
    await page.getByTestId('zone-grid').waitFor()
    await page.getByRole('link', { name: `${title}: open` }).click()
    await page.getByRole('heading', { level: 1, name: title }).waitFor()
    await page.getByRole('heading', { name: marker, exact: true }).first().waitFor()
    assert.equal(new URL(page.url()).hash, `#/${id}`)
    assert.ok(await fits(page), `${id} fits ${width}px`)
    await page.screenshot({ path: `${artifacts}/${id}-${width}.png`, fullPage: true })
  }
}

try {
  // 1. Desktop: sign-in, the generic error, then in.
  let state = newState()
  const desk = await newPage(state, 1280)
  await desk.goto(adminURL + '/')
  await desk.getByRole('heading', { name: 'Sign in' }).waitFor()
  // Branded: the Neural Log mark, loaded (not a broken image), above the form.
  const authLogo = desk.getByTestId('admin-brand').locator('img')
  assert.ok(await authLogo.evaluate(img => img.complete && img.naturalWidth > 0), 'the logo loads on sign-in')
  await desk.getByTestId('admin-brand').getByText('Neural Log', { exact: true }).waitFor()
  const code = desk.getByLabel('One-time code')
  assert.equal(await code.getAttribute('inputmode'), 'numeric')
  assert.equal(await code.getAttribute('autocomplete'), 'one-time-code')
  assert.ok(await desk.getByRole('button', { name: 'Sign in' }).isDisabled(), 'nothing to send yet')
  await signIn(desk, '000000')
  await desk.getByRole('alert').getByText('That did not work. Check your username, password and code, and try again.').waitFor()
  assert.equal(await code.inputValue(), '', 'a rejected code is cleared')
  await code.fill('123456')
  await desk.getByRole('button', { name: 'Sign in' }).click()

  // 2. The grid: eight zones with live summaries, the session bar.
  const grid = desk.getByTestId('zone-grid')
  await grid.waitFor()
  assert.equal(await grid.getByRole('link').count(), ZONES.length)
  await grid.getByText('v2.7.0 · abcdef1').waitFor()
  await grid.getByText('4 items').waitFor()
  await grid.getByText('$1.37 estimated').waitFor()
  const bar = desk.getByTestId('session-bar')
  assert.equal(await bar.getByTestId('session-admin').innerText(), 'boss')
  await bar.getByText('Studio desktop').waitFor()
  assert.ok(await bar.getByTestId('admin-brand').locator('img').evaluate(img => img.complete && img.naturalWidth > 0), 'the logo loads in the top bar')
  await bar.getByText('Admin', { exact: true }).waitFor()
  await grid.getByText('729 days left').waitFor()
  assert.match(await bar.getByTestId('session-idle').innerText(), /^1[3-6] min$/)
  assert.ok(await fits(desk))
  await desk.screenshot({ path: `${artifacts}/grid-1280.png`, fullPage: true })

  // 3. Every zone from its tile.
  await openEachZone(desk, 1280)

  // Overview's attention items link into their zones.
  await desk.goto(adminURL + '/#/overview')
  const attention = desk.getByRole('list', { name: 'Needs attention' })
  await attention.getByText('2 account requests waiting for a decision').click()
  await desk.getByRole('heading', { level: 1, name: 'Access' }).waitFor()

  // 4. A reload keeps your place.
  await desk.goto(adminURL + '/#/security')
  await desk.getByRole('heading', { name: 'Audit log' }).waitFor()
  await desk.reload()
  await desk.getByRole('heading', { name: 'Audit log' }).waitFor()
  await desk.getByText('user.suspend').waitFor()
  await desk.getByText('This session').waitFor()

  // 5. People: search, filter, a person, and a delete that asks for a fresh code.
  await desk.goto(adminURL + '/#/people')
  const table = desk.getByRole('table', { name: 'User accounts' })
  await table.getByText('ann', { exact: true }).waitFor()
  await desk.getByRole('searchbox', { name: 'Search accounts' }).fill('sam')
  assert.equal(await table.locator('tbody tr').count(), 1)
  await desk.getByRole('searchbox', { name: 'Search accounts' }).fill('')
  await desk.getByRole('button', { name: 'Pending deletion', exact: true }).click()
  assert.equal(await table.locator('tbody tr').count(), 1)
  await table.getByText('cora-with-a-very-long-username-indeed').waitFor()
  await desk.getByRole('button', { name: 'All', exact: true }).click()
  assert.equal(await desk.getByText(/Promote|Demote|Make admin/).count(), 0, 'no admin role control')

  await desk.getByRole('button', { name: 'Open ann' }).click()
  let person = desk.getByRole('dialog', { name: 'ann' })
  await person.getByTestId('person-detail').waitFor()
  await person.getByText('Confirmed Feb 1, 2026').waitFor()
  await person.getByText('Claude').waitFor()
  await person.getByRole('button', { name: 'Send reset email' }).waitFor()
  assert.equal(await person.getByRole('button', { name: 'Set a password' }).count(), 0, 'a confirmed address gets a reset email, not a typed password')
  assert.equal(new URL(desk.url()).hash, '#/people/1')
  await desk.keyboard.press('Escape')
  await person.waitFor({ state: 'detached' })

  await desk.getByRole('button', { name: 'Open ben' }).click()
  person = desk.getByRole('dialog', { name: 'ben' })
  await person.getByRole('button', { name: 'Set a password' }).waitFor()
  await person.getByRole('button', { name: 'Delete' }).click()
  const confirmDelete = desk.getByRole('dialog', { name: 'Delete ben?' })
  const deleteButton = confirmDelete.getByRole('button', { name: 'Delete account' })
  assert.ok(await deleteButton.isDisabled(), 'the username has to be typed')
  await confirmDelete.getByLabel('Type ben to confirm').fill('ben')
  await deleteButton.click()

  // The server wants a fresh code: the step-up dialog asks, a wrong code is refused.
  const stepUp = desk.getByRole('dialog', { name: 'Confirm it is you' })
  await stepUp.waitFor()
  const stepCode = stepUp.getByLabel('One-time code')
  assert.equal(await stepCode.getAttribute('autocomplete'), 'one-time-code')
  await stepCode.fill('000000')
  await stepUp.getByRole('button', { name: 'Confirm' }).click()
  await stepUp.getByText('That code did not work. Use the current one from your authenticator app.').waitFor()
  await stepCode.fill('654321')
  await stepUp.getByRole('button', { name: 'Confirm' }).click()
  await stepUp.waitFor({ state: 'detached' })
  await desk.getByText("ben's account was deleted.").waitFor()
  await table.getByText('ben', { exact: true }).waitFor({ state: 'detached' })
  assert.deepEqual(writes.filter(line => !line.includes('/auth/login')), [
    'DELETE /api/admin/users/2',
    'POST /api/admin/auth/confirm',
    'POST /api/admin/auth/confirm',
    'DELETE /api/admin/users/2',
  ])
  assert.ok(await fits(desk))

  // Content: an edit goes to the question's numeric row id.
  await desk.goto(adminURL + '/#/content')
  await desk.getByRole('button', { name: 'Edit Woke up before 7?' }).click()
  const editor = desk.getByRole('dialog', { name: 'Edit question' })
  await editor.getByLabel('Question').fill('Up before 7?')
  await editor.getByRole('button', { name: 'Save' }).click()
  await desk.getByText('“Up before 7?” is updated for everyone.').waitFor()
  assert.ok(writes.includes('PUT /api/admin/survey/core/11'))

  // 6. The server ends the session: the next request shows sign-in again.
  state.sessionEnded = true
  await desk.goto(adminURL + '/#/system')
  await desk.getByRole('heading', { name: 'Sign in' }).waitFor()
  await desk.getByText('Your session ended. Sign in again to carry on.').waitFor()
  assert.equal(await desk.getByTestId('session-bar').count(), 0)
  await desk.context().close()

  // 7. Sign out from the bar.
  state = newState()
  const again = await newPage(state, 1280)
  await again.goto(adminURL + '/')
  await signIn(again)
  await again.getByTestId('zone-grid').waitFor()
  await again.getByRole('button', { name: 'Sign out' }).click()
  await again.getByRole('heading', { name: 'Sign in' }).waitFor()
  assert.ok(writes.includes('POST /api/admin/auth/logout'))
  await again.context().close()

  // 8. A device that is not enrolled: a screen, no form.
  state = newState()
  state.device = false
  const stranger = await newPage(state, 1280)
  await stranger.goto(adminURL + '/')
  await stranger.getByRole('heading', { name: 'This device is not enrolled' }).waitFor()
  assert.equal(await stranger.getByRole('textbox').count(), 0)
  assert.equal(await stranger.locator('input').count(), 0)
  await stranger.screenshot({ path: `${artifacts}/device-required.png` })
  await stranger.context().close()

  // 9. Phone, 360 wide: the rate limit, then every zone.
  state = newState()
  state.rateLimited = true
  const phone = await newPage(state, 360, true)
  await phone.goto(adminURL + '/')
  await signIn(phone)
  await phone.getByRole('alert').getByText(/Too many attempts\. Try again in 2 min\./).waitFor()
  assert.ok(await phone.getByRole('button', { name: 'Sign in' }).isDisabled(), 'waits out the limit')
  assert.ok(await fits(phone))
  await phone.screenshot({ path: `${artifacts}/rate-limited-360.png` })
  state.rateLimited = false
  state.signedIn = true
  await phone.reload()
  await phone.getByTestId('zone-grid').waitFor()
  assert.ok(await fits(phone), 'grid fits 360px')
  await phone.screenshot({ path: `${artifacts}/grid-360.png`, fullPage: true })
  await openEachZone(phone, 360)
  await phone.goto(adminURL + '/#/people/1')
  await phone.getByRole('dialog', { name: 'ann' }).getByTestId('person-detail').waitFor()
  assert.ok(await fits(phone), 'a person fits 360px')
  await phone.context().close()

  assert.deepEqual(errors, [])
  console.log('Admin center: sign-in (generic error, rate limit), zone grid with summaries and session bar, every zone from its tile at 1280 and 360, attention links, reload keeps place, people search/filter/detail, delete with typed name and step-up (wrong code, then right, retried once), session ended, sign out, device not enrolled, no sideways scroll, no console errors.')
} finally {
  await browser.close()
}
