import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Settings → Account and security: the Email card and "Emails you get".
 *
 * Unconfirmed first: a "Finish setting up" item that opens the zone, the tile
 * saying so, Waiting for confirmation with Resend (and the server's one-a-minute
 * refusal shown as it said it), Change address with a wrong and then a right
 * password, the two form fields lined up. Then the preferences: choosing Full
 * letter and switching news off sends nothing until Save and close, which
 * sends one PUT. Confirmed: the banner item goes and the card says Confirmed.
 * At phone width with no sideways scroll, and at desktop width.
 *
 * The /api/email and /api/account/email endpoints are a small in-memory fake
 * that behaves like account_email.py; the server itself is tested in
 * tests/test_account_email.py.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/email-settings')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const requests = []

let state = { email: 'tester@example.com', confirmed: false, weekly_letter: 'notice', product_news: true }
let resends = 0

async function newPage(viewport, mobile) {
  const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, reducedMotion: 'reduce' })
  await context.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const method = request.method()
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    const sent = () => JSON.parse(request.postData() || '{}')

    if (path === '/api/email/preferences' && method === 'GET') return json(state)
    if (path === '/api/email/preferences' && method === 'PUT') {
      const body = sent()
      requests.push(`PUT ${path} ${JSON.stringify(body)}`)
      state = { ...state, ...body }
      return json({ success: true, weekly_letter: state.weekly_letter, product_news: state.product_news })
    }
    if (path === '/api/account/email/resend') {
      requests.push(`POST ${path}`)
      resends += 1
      if (resends > 1) return json({ success: false, error: 'rate_limited', message: 'We just sent a link. You can ask for another in a minute.' }, 429)
      return json({ success: true, message: `We sent a new link to ${state.email}.` })
    }
    if (path === '/api/account/email') {
      const body = sent()
      requests.push(`POST ${path} ${body.email}`)
      if (body.password !== 'right-password') return json({ success: false, message: 'That password is not right.' }, 400)
      state = { ...state, email: body.email.toLowerCase(), confirmed: false }
      return json({ success: true, email: state.email, confirmed: false, message: `We sent a confirmation link to ${state.email}.` })
    }

    let body
    if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false, leaderboard_opt_out: false }
    else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
    else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
    else if (path === '/api/assistant/conversation') body = { messages: [] }
    else if (path === '/api/assistant/thread') body = { messages: [], next: null }
    else if (path === '/api/account/time-zone') body = { time_zone: 'America/New_York', chosen: true, default: 'America/New_York', today: '2026-12-21' }
    else if (path === '/api/profile') body = { profile: { calorie_target: 2200, weight_unit: 'kg' }, targets: { sources: { calories: 'set' } } }
    else if (path === '/api/onboarding') body = { completed: true, step: 5, steps: ['a', 'b', 'c', 'd', 'e'] }
    else if (path === '/api/connections') body = { mcp_url: 'https://x.test/mcp', connections: [], recent_changes: [] }
    if (body === undefined) await json({ error: 'No fixture.' }, 503)
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return page
}

const fitsPhone = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

try {
  // 1. Unconfirmed, at phone width: the banner item and the tile.
  const page = await newPage({ width: 402, height: 874 }, true)
  await page.goto(baseURL + '/settings')
  const setup = page.getByRole('button', { name: /Finish setting up: confirm your email address/ })
  await setup.waitFor()
  const accountTile = page.getByRole('button', { name: 'Account and security: open settings' })
  assert.match(await accountTile.innerText(), /Email\s+Waiting for confirmation/)
  assert.ok(await fitsPhone(page))
  await page.screenshot({ path: `${artifacts}/phone-settings.png` })

  // The item opens the zone with the Email card.
  await setup.click()
  const zone = page.getByRole('dialog', { name: 'Account and security settings' })
  await zone.waitFor()
  const card = zone.getByTestId('email-card')
  assert.equal(await card.getByTestId('email-address').innerText(), 'tester@example.com')
  assert.equal((await card.getByTestId('email-status').innerText()).trim(), 'Waiting for confirmation')

  // 2. Resend: once, then the server's limit, said as the server said it.
  await card.getByRole('button', { name: 'Resend the link' }).click()
  await card.getByRole('status').getByText('We sent a new link to tester@example.com.').waitFor()
  await card.getByRole('button', { name: 'Resend the link' }).click()
  await card.getByText('We just sent a link. You can ask for another in a minute.').waitFor()
  assert.ok(await fitsPhone(page))
  await card.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/phone-waiting.png` })

  // 3. Change address: needs the password; a wrong one is refused.
  await card.getByRole('button', { name: 'Change address' }).click()
  const form = card.getByRole('form', { name: 'Change email address' })
  await form.getByLabel('New email address').fill('New@Example.com')
  await form.getByLabel('Your password').fill('wrong')
  await form.getByRole('button', { name: 'Send confirmation link' }).click()
  await card.getByText('That password is not right.').waitFor()
  // Stacked on a phone: the two boxes share a left edge and width.
  const [phoneA, phoneB] = await Promise.all([form.getByLabel('New email address').boundingBox(), form.getByLabel('Your password').boundingBox()])
  assert.ok(Math.abs(phoneA.x - phoneB.x) < 1 && Math.abs(phoneA.width - phoneB.width) < 1, 'stacked fields line up')
  await form.getByLabel('Your password').fill('right-password')
  await form.getByRole('button', { name: 'Send confirmation link' }).click()
  await card.getByText(/We sent a confirmation link to new@example.com/).waitFor()
  assert.equal(await card.getByTestId('email-address').innerText(), 'new@example.com')
  assert.equal(await card.getByRole('form', { name: 'Change email address' }).count(), 0)

  // 4. Preferences are a draft: nothing is sent until Save and close.
  const prefs = zone.getByTestId('email-preferences')
  const letter = prefs.getByRole('radiogroup', { name: 'Weekly letter by email' })
  assert.equal(await letter.getByRole('radio', { name: /^Link only/ }).getAttribute('aria-checked'), 'true')
  await prefs.getByText(/puts your health and\s+habit notes in your inbox/).waitFor()
  await prefs.getByText('Account and security emails always come', { exact: false }).waitFor()
  await letter.getByRole('radio', { name: /^Full letter/ }).click()
  await prefs.getByRole('checkbox', { name: /Product news/ }).uncheck()
  await zone.getByText('Unsaved changes in 1 section.').waitFor()
  assert.equal(requests.filter(r => r.startsWith('PUT')).length, 0)
  await prefs.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/phone-preferences.png` })
  await zone.getByRole('button', { name: 'Save and close' }).click()
  await zone.waitFor({ state: 'detached' })
  assert.deepEqual(requests.filter(r => r.startsWith('PUT')),
    ['PUT /api/email/preferences {"weekly_letter":"full","product_news":false}'])
  assert.ok(await fitsPhone(page))
  await page.context().close()

  // 5. Confirmed, at desktop width: no banner item, Confirmed, fields side by side.
  state = { ...state, confirmed: true }
  const desk = await newPage({ width: 1280, height: 900 }, false)
  await desk.goto(baseURL + '/settings')
  const deskTile = desk.getByRole('button', { name: 'Account and security: open settings' })
  await deskTile.getByText('Confirmed').waitFor()
  assert.equal(await desk.getByTestId('finish-setup').count(), 0)
  await deskTile.click()
  const deskZone = desk.getByRole('dialog', { name: 'Account and security settings' })
  const deskCard = deskZone.getByTestId('email-card')
  assert.equal((await deskCard.getByTestId('email-status').innerText()).trim(), 'Confirmed')
  assert.equal(await deskCard.getByRole('button', { name: 'Resend the link' }).count(), 0)
  const full = deskZone.getByTestId('email-preferences').getByRole('radio', { name: /^Full letter/ })
  assert.equal(await full.getAttribute('aria-checked'), 'true')
  assert.equal(await deskZone.getByRole('checkbox', { name: /Product news/ }).isChecked(), false)
  await deskCard.getByRole('button', { name: 'Change address' }).click()
  const deskForm = deskCard.getByRole('form', { name: 'Change email address' })
  await deskForm.getByText('The old one gets a note that it changed', { exact: false }).waitFor()
  const [a, b] = await Promise.all([deskForm.getByLabel('New email address').boundingBox(), deskForm.getByLabel('Your password').boundingBox()])
  assert.ok(Math.abs(a.y - b.y) < 1 && Math.abs(a.height - b.height) < 1 && b.x > a.x, 'side-by-side fields line up')
  await desk.screenshot({ path: `${artifacts}/desktop-account-zone.png` })
  await deskCard.getByRole('button', { name: 'Cancel' }).click()
  await deskZone.getByRole('button', { name: 'Done' }).click()
  await deskZone.waitFor({ state: 'detached' })

  // 6. Help has an Email area.
  await desk.goto(baseURL + '/help')
  await desk.getByRole('button', { name: 'What email does Neural Log send?' }).click()
  await desk.getByText('Amazon SES', { exact: false }).waitFor()
  await desk.getByRole('button', { name: 'I forgot my password.' }).click()
  await desk.getByText('Press Forgot password? on the sign-in page', { exact: false }).waitFor()

  assert.deepEqual(errors, [])
  console.log('Email settings: finish-setup item, tile summary, waiting and Resend with its limit, change address (wrong and right password, aligned fields), preferences as a zone draft saved once, confirmed state on desktop, and Help checks passed.')
} finally {
  await browser.close()
}
