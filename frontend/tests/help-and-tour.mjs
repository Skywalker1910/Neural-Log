import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The first-run walkthrough and the Help page.
 *
 * The tour starts by itself on Home once onboarding is over. Plain steps
 * spotlight real elements; practice steps wait for the app itself to report a
 * real action (a day saved, Pulse logging something, a page opened, a Settings
 * zone saved) and then say how to undo it. Before every step the tour tidies
 * up: Pulse, Settings zones and the phone's More sheet are closed, so nothing
 * covers the next target. Skip step, Skip tour and Escape always let go.
 * Every API is an in-memory fake.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/help-and-tour')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const today = new Date().toLocaleDateString('en-CA')
const targets = { calories: 2200, protein_g: 120, sources: {} }
const summary = { level: 3, total_xp: 420, xp_into_level: 20, xp_for_next_level: 100, current_streak: 4, streak_multiplier_pct: 0, badges: [] }
const appliedMeal = {
  id: 7, type: 'meal', summary: `Breakfast on ${today}: Oats 80 g, Coffee`, date: today, status: 'applied', undoable: true,
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}

async function setup({ onboarded = true, tutorial = {}, ...options } = {}) {
  const state = {
    version: 1, last_step: null, completed_at: null, skipped_at: null, pulse_completed_at: null, should_start: true, ...tutorial,
  }
  const events = []
  const chats = []
  const dayPuts = []
  const zonePuts = []
  const undos = []
  let zone = { time_zone: 'America/New_York', chosen: false, default: 'America/New_York', today }
  const context = await browser.newContext({ reducedMotion: 'reduce', timezoneId: 'Europe/London', ...options })
  await context.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const method = request.method()
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

    if (path === '/api/tutorial') {
      if (method === 'PUT') {
        const body = JSON.parse(request.postData() || '{}')
        events.push(body.step ? `${body.event}:${body.step}` : body.event)
        const now = '2026-12-20 10:00:00'
        if (body.event === 'step') state.last_step = body.step
        if (body.event === 'complete') Object.assign(state, { completed_at: now, last_step: 'done' })
        if (body.event === 'skip') state.skipped_at = now
        if (body.event === 'pulse_complete') state.pulse_completed_at = now
        if (body.event === 'restart') Object.assign(state, { last_step: null, skipped_at: null })
        state.should_start = !state.completed_at && !state.skipped_at
        return json({ ...state, newly_earned: [] })
      }
      return json(state)
    }
    if (path === '/api/assistant/chat') {
      chats.push(JSON.parse(request.postData() || '{}').message)
      return route.fulfill({
        status: 200, contentType: 'text/event-stream', body: stream([
          { type: 'done', reply: 'Logged your breakfast.', queued: [{ type: 'meal', summary: appliedMeal.summary }], budget: {} },
          { type: 'applied', id: 3, actions: [appliedMeal], applied: ['Logged 1 item(s)'], failed: null },
        ]),
      })
    }
    if (path === '/api/assistant/actions/7/undo') {
      undos.push(7)
      return json({ success: true, action: { ...appliedMeal, status: 'undone', undoable: false } })
    }
    if (path === `/api/days/${today}` && method === 'PUT') {
      dayPuts.push(JSON.parse(request.postData() || '{}'))
      return json({ date: today, completion_pct: 100, newly_earned_badges: [] })
    }
    if (path === '/api/account/time-zone') {
      if (method === 'PUT') {
        const body = JSON.parse(request.postData() || '{}')
        zonePuts.push(body.time_zone)
        zone = { ...zone, time_zone: body.time_zone, chosen: true }
      }
      return json(zone)
    }

    let body
    if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false, leaderboard_opt_out: false }
    else if (path === '/api/gamification/summary') body = summary
    else if (path === '/api/home') body = { ...summary, date: today, days_logged: 12, daily_score: null, discipline_score: null, latest_score: null, longest_streak: 9, today: { logged: false, completion_pct: 0, items_total: 2, items_completed: 0 }, attributes: [], trend: [] }
    else if (path === '/api/onboarding') body = { completed: onboarded, completed_at: onboarded ? '2026-09-01' : null, dismissed: false, should_prompt: !onboarded, step: 0, steps: [{ key: 'body', title: 'Body', blurb: '', fields: [] }], survey: [], answers: {}, baselines: { missing: [], bmi: null, bmr: null, tdee: null, age: null }, targets }
    else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
    else if (path === '/api/assistant/conversation') body = { messages: [] }
    else if (path === '/api/assistant/thread') body = { messages: [], next: null }
    else if (path.startsWith('/api/days/')) body = { date: today, logged: false, items: [], scores: null }
    else if (path === '/api/checklist-items') body = { success: true, items: [
      { id: 'water', name: 'Drank enough water', type: 'yes-no', icon: 'droplet', weight: 1 },
      { id: 'move', name: 'Moved for 30 minutes', type: 'yes-no', icon: 'activity', weight: 1 },
    ] }
    else if (path.startsWith('/api/history/')) body = { kind: 'checkins', items: [], total: 0, page: 1, per_page: 20, editable_from: today, lock_days: 7 }
    if (body === undefined) await json({ error: 'No fixture.' }, 503)
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return { page, context, events, chats, dayPuts, zonePuts, undos, state }
}

const dialog = page => page.getByRole('dialog').filter({ hasText: /Step \d+ of \d+/ })
const heading = (page, name) => dialog(page).getByRole('heading', { name })
const phase = page => page.locator('[data-testid="tour"]').getAttribute('data-phase')
const fitsWidth = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)
const pulsePanel = page => page.locator('aside[aria-label="Pulse"]')

async function cardInViewport(page) {
  const box = await dialog(page).boundingBox()
  const size = page.viewportSize()
  assert.ok(box, 'the tour card is on screen')
  assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= size.width + 1 && box.y + box.height <= size.height + 1,
    `the tour card fits the viewport: ${JSON.stringify(box)} in ${JSON.stringify(size)}`)
}

/** The spotlight (or a practice step's ring) surrounds the element. */
async function spotlightOn(page, selector, kind = '.tour-spotlight') {
  const spot = await page.locator(kind).boundingBox()
  const target = await page.locator(selector).first().boundingBox()
  assert.ok(spot && target, `${kind} and ${selector} are both on screen`)
  assert.ok(spot.x <= target.x && spot.y <= target.y
    && spot.x + spot.width >= target.x + target.width && spot.y + spot.height >= target.y + target.height,
    `${kind} surrounds ${selector}`)
}
const ringOn = (page, selector) => spotlightOn(page, selector, '.tour-ring')

/**
 * Nothing of the app covers the element: with the tour itself set aside, the
 * topmost thing at the element's centre is the element (or inside it).
 */
async function uncovered(page, selector) {
  const ok = await page.evaluate((sel) => {
    const element = document.querySelector(sel)
    const tour = document.querySelector('.tour-root')
    if (!element) return false
    const box = element.getBoundingClientRect()
    if (tour) tour.style.visibility = 'hidden'
    const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)
    if (tour) tour.style.visibility = ''
    return Boolean(hit && (element === hit || element.contains(hit)))
  }, selector)
  assert.ok(ok, `${selector} is not covered by anything left open`)
}

/** The card does not sit on top of the element. */
async function cardClear(page, selector) {
  const card = await dialog(page).boundingBox()
  const other = await page.locator(selector).first().boundingBox()
  assert.ok(card && other)
  const overlap = card.x < other.x + other.width && other.x < card.x + card.width
    && card.y < other.y + other.height && other.y < card.y + card.height
  assert.ok(!overlap, `the tour card leaves ${selector} uncovered: ${JSON.stringify(card)} vs ${JSON.stringify(other)}`)
}

async function next(page, expected) {
  await dialog(page).getByRole('button', { name: /^(Next|Finish)$/ }).click()
  if (expected) await heading(page, expected).waitFor()
}

async function settle(page) {
  await page.waitForTimeout(250)
}

try {
  // --- Desktop: the whole tour, doing every practice step for real ----------
  {
    const { page, context, events, chats, dayPuts, zonePuts, undos, state } = await setup({ viewport: { width: 1280, height: 800 } })
    await page.goto(baseURL + '/')
    await heading(page, 'Welcome to Neural Log').waitFor()
    assert.equal(await page.locator('.tour-spotlight').count(), 0, 'the welcome step is a centred card')
    await dialog(page).getByText('Anything you try here is saved to your real log; every step shows how to undo it').waitFor()
    assert.ok(await dialog(page).getByRole('button', { name: 'Skip tour' }).isVisible())
    assert.ok(await dialog(page).getByRole('button', { name: 'Skip step' }).isVisible())
    assert.equal(await dialog(page).getByRole('link', { name: 'Privacy' }).getAttribute('href'), '/privacy')
    await page.screenshot({ path: `${artifacts}/desktop-01-welcome.png` })

    await next(page, 'Home: your day at a glance')
    await settle(page)
    await spotlightOn(page, '[data-tour="home-today"]')
    await cardInViewport(page)

    // Practice 1: the check-in, saved with Today's own button.
    await next(page, 'Try it: check in for today')
    await page.waitForURL('**/today')
    await settle(page)
    await ringOn(page, '[data-tour="today-checkin"]')
    assert.equal(await phase(page), 'waiting')
    assert.equal(await dialog(page).getByRole('button', { name: /^(Next|Finish)$/ }).count(), 0,
      'a practice step has no Next until it is done')
    assert.ok(await dialog(page).getByRole('button', { name: 'Skip step' }).isVisible())
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-03-checkin-waiting.png` })
    await page.getByRole('button', { name: 'Yes', exact: true }).click()
    await page.getByRole('heading', { name: 'Moved for 30 minutes' }).waitFor()
    await page.getByRole('button', { name: 'Yes', exact: true }).click()
    assert.equal(dayPuts.length, 0, 'answering is not saving')
    await page.getByRole('button', { name: 'Save day' }).click()
    await heading(page, "Nice, that's logged").waitFor()
    assert.equal(dayPuts.length, 1)
    assert.equal(await phase(page), 'done')
    await dialog(page).getByText('press Update day').waitFor()
    await settle(page)
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-04-checkin-done.png` })

    await next(page, 'Your workspaces')
    await settle(page)
    await spotlightOn(page, '[data-tour="nav-main"]')
    await next(page, 'Meet Pulse')
    await settle(page)
    await spotlightOn(page, '[data-tour="pulse-launcher"]')

    // Practice 2: Pulse. The tour types the message in; Pulse's Send sends it.
    await next(page, 'Try it: log something with Pulse')
    assert.equal(await dialog(page).getByRole('textbox', { name: 'Message to Pulse' }).inputValue(), 'I had oats and a coffee for breakfast')
    await page.screenshot({ path: `${artifacts}/desktop-06-pulse-compose.png` })
    await dialog(page).getByRole('button', { name: 'Open in Pulse' }).click()
    await pulsePanel(page).waitFor()
    const composer = page.getByRole('textbox', { name: 'Message Pulse' })
    assert.equal(await composer.inputValue(), 'I had oats and a coffee for breakfast')
    await page.waitForTimeout(400)
    assert.deepEqual(chats, [], 'nothing is sent until Pulse\'s own Send is pressed')
    assert.equal(await phase(page), 'waiting')
    await settle(page)
    await ringOn(page, '[data-tour="pulse-panel"]')
    await cardClear(page, '[data-tour="pulse-panel"]')
    await page.screenshot({ path: `${artifacts}/desktop-07-pulse-waiting.png` })
    await page.getByRole('button', { name: 'Send', exact: true }).click()
    await heading(page, "Nice, that's logged").waitFor()
    assert.deepEqual(chats, ['I had oats and a coffee for breakfast'])
    assert.ok(events.includes('pulse_complete'), 'pulse_complete is recorded when Pulse logs it')
    assert.ok(await pulsePanel(page).getByRole('button', { name: 'Undo' }).isVisible(), 'Pulse shows Undo')
    await dialog(page).getByText('Press Undo next to the entry').waitFor()
    await page.screenshot({ path: `${artifacts}/desktop-08-pulse-done.png` })
    // Undo is the app's own, and works with the tour up.
    await pulsePanel(page).getByRole('button', { name: 'Undo' }).click()
    await pulsePanel(page).getByText('Undone').waitFor()
    assert.deepEqual(undos, [7])

    // Next: the tour closes Pulse itself, and History is not covered.
    await next(page, 'Try it: open your History')
    await page.waitForURL('**/today')
    await pulsePanel(page).waitFor({ state: 'detached' })
    await settle(page)
    await ringOn(page, '[data-tour="today-history"]')
    await uncovered(page, '[data-tour="today-history"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-09-history-waiting.png` })

    // Skip step on a practice step: Back to Pulse, skip it, nothing recorded twice.
    await dialog(page).getByRole('button', { name: 'Back' }).click()
    await heading(page, 'Try it: log something with Pulse').waitFor()
    assert.equal(await phase(page), 'compose')
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await heading(page, 'Try it: open your History').waitFor()
    assert.equal(events.filter((event) => event === 'pulse_complete').length, 1)

    // Practice 3: open History, by its own link.
    await page.locator('[data-tour="today-history"] a').click()
    await page.waitForURL('**/history/**')
    await heading(page, 'This is everything you logged').waitFor()
    await page.screenshot({ path: `${artifacts}/desktop-10-history-done.png` })

    // Practice 4: Achievements, from the sidebar.
    await next(page, 'Try it: see your achievements')
    await settle(page)
    await ringOn(page, '[data-tour="nav-achievements"]')
    await page.locator('[data-tour="nav-achievements"]').click()
    await page.waitForURL('**/achievements')
    await heading(page, 'Your badges live here').waitFor()

    // Practice 5: the time zone. The step opens the zone itself.
    await next(page, 'Try it: check your time zone')
    await page.waitForURL('**/settings?zone=account')
    const zoneDialog = page.getByRole('dialog', { name: 'Account and security settings' })
    await zoneDialog.waitFor()
    await settle(page)
    await ringOn(page, '[data-tour="settings-time-zone"]')
    await cardClear(page, '[data-tour="settings-time-zone"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-11-timezone-waiting.png` })
    await zoneDialog.getByRole('button', { name: /Switch to it|Use this device/ }).first().click()
    await zoneDialog.getByRole('button', { name: 'Save and close' }).click()
    await heading(page, 'Your clock is set').waitFor()
    assert.deepEqual(zonePuts, ['Europe/London'])
    await zoneDialog.waitFor({ state: 'detached' })
    await page.screenshot({ path: `${artifacts}/desktop-12-timezone-done.png` })

    await next(page, 'Settings: connected apps and your data')
    await settle(page)
    assert.equal(await page.getByRole('dialog', { name: /settings$/ }).count(), 0, 'no zone is left open')
    await spotlightOn(page, '[data-tour="settings-apps"]')
    await page.screenshot({ path: `${artifacts}/desktop-13-settings.png` })

    // Back into the time zone step reopens the zone, and Next closes it again.
    await dialog(page).getByRole('button', { name: 'Back' }).click()
    await heading(page, 'Try it: check your time zone').waitFor()
    await zoneDialog.waitFor()
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await heading(page, 'Settings: connected apps and your data').waitFor()
    await zoneDialog.waitFor({ state: 'detached' })
    assert.ok(!page.url().includes('zone='))

    await next(page, 'Help is always here')
    await settle(page)
    await spotlightOn(page, '[data-tour="nav-help"]')
    await next(page, 'You are all set')
    await page.screenshot({ path: `${artifacts}/desktop-15-done.png` })
    await next(page)
    await dialog(page).waitFor({ state: 'detached' })
    assert.equal(events.at(-1), 'complete')
    assert.ok(state.completed_at && state.pulse_completed_at)
    assert.ok(events.includes('step:welcome') && events.includes('step:done'))

    // Finished: going Home again starts nothing.
    await page.goto(baseURL + '/')
    await page.locator('[data-tour="home-today"]').waitFor()
    await page.waitForTimeout(600)
    assert.equal(await dialog(page).count(), 0, 'a finished tour does not start again')

    // --- Help, and Replay the tour from it ------------------------------------
    await page.getByRole('link', { name: 'Help' }).first().click()
    await page.waitForURL('**/help')
    await page.getByRole('heading', { name: 'Help', exact: true }).waitFor()
    assert.ok(await fitsWidth(page))
    await page.waitForTimeout(400)
    await page.screenshot({ path: `${artifacts}/help-desktop.png`, fullPage: true })

    const question = page.getByRole('button', { name: 'Can I use Neural Log from Claude or ChatGPT?' })
    assert.equal(await question.getAttribute('aria-expanded'), 'false')
    await question.click()
    assert.equal(await question.getAttribute('aria-expanded'), 'true')
    await page.getByText('Copy the connector address from Settings', { exact: false }).waitFor()

    await page.getByRole('searchbox', { name: 'Search help' }).fill('lock')
    await page.getByRole('button', { name: "Why can't I edit an old day?" }).waitFor()
    assert.equal(await page.getByRole('button', { name: "Why can't I edit an old day?" }).getAttribute('aria-expanded'), 'true')
    assert.equal(await page.getByRole('button', { name: 'What is Neural Log?' }).count(), 0)
    await page.getByRole('searchbox', { name: 'Search help' }).fill('zzzz-nothing')
    await page.getByText('No answers match').waitFor()
    await page.getByRole('button', { name: 'Clear search' }).click()

    await page.getByRole('button', { name: 'Where is everything I logged?' }).click()
    await page.getByRole('link', { name: 'Open History' }).click()
    await page.waitForURL('**/history/checkins')
    await page.goBack()
    await page.waitForURL('**/help')

    await page.getByRole('button', { name: 'Example messages to try' }).click()
    const before = chats.length
    await page.getByRole('button', { name: 'Send to Pulse: Make me a study plan.' }).waitFor()
    assert.equal(chats.length, before)
    assert.equal(await page.getByRole('link', { name: 'Privacy policy' }).getAttribute('href'), '/privacy')

    // Replay, walk into the Pulse practice with Pulse open, then Escape:
    // the tour ends and takes the panel with it.
    await page.getByRole('button', { name: 'Replay the tour' }).first().click()
    await heading(page, 'Welcome to Neural Log').waitFor()
    assert.ok(events.includes('restart'))
    for (let step = 0; step < 5; step++) {
      await dialog(page).getByRole('button', { name: /^(Next|Skip step)$/ }).last().click()
    }
    await heading(page, 'Try it: log something with Pulse').waitFor()
    await dialog(page).getByRole('button', { name: 'Open in Pulse' }).click()
    await pulsePanel(page).waitFor()
    await page.keyboard.press('Escape')
    await dialog(page).waitFor({ state: 'detached' })
    await pulsePanel(page).waitFor({ state: 'detached' })
    assert.equal(events.at(-1), 'skip')
    assert.equal(await page.locator('[data-testid="tour"]').count(), 0, 'nothing of the tour is left on screen')
    await context.close()
  }

  // --- Phone: bottom bar targets, docked practice cards, tidy-up -------------
  {
    const { page, context, events, chats, zonePuts } = await setup({ viewport: { width: 402, height: 874 }, isMobile: true, hasTouch: true })
    await page.goto(baseURL + '/')
    await heading(page, 'Welcome to Neural Log').waitFor()
    await cardInViewport(page)
    assert.ok(await fitsWidth(page))
    await page.screenshot({ path: `${artifacts}/phone-01-welcome.png` })
    await next(page, 'Home: your day at a glance')
    await settle(page)
    await cardInViewport(page)

    // Skip step on the check-in practice: nothing saved, on to the next.
    await next(page, 'Try it: check in for today')
    await page.waitForURL('**/today')
    await settle(page)
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-03-checkin-waiting.png` })
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await heading(page, 'Your workspaces').waitFor()
    await settle(page)
    await spotlightOn(page, '[data-tour="bottom-nav"]')
    await cardInViewport(page)
    await next(page, 'Meet Pulse')
    await settle(page)
    await spotlightOn(page, '[data-tour="pulse-launcher"]')

    await next(page, 'Try it: log something with Pulse')
    await settle(page)
    await page.screenshot({ path: `${artifacts}/phone-06-pulse-compose.png` })
    await cardInViewport(page)
    await dialog(page).getByRole('button', { name: 'I drank 500 ml of water' }).click()
    await dialog(page).getByRole('button', { name: 'Open in Pulse' }).click()
    await pulsePanel(page).waitFor()
    await settle(page)
    await cardInViewport(page)
    await cardClear(page, 'button[aria-label="Send"]')
    await cardClear(page, 'textarea[aria-label="Message Pulse"]')
    await page.screenshot({ path: `${artifacts}/phone-07-pulse-waiting.png` })
    await page.getByRole('button', { name: 'Send', exact: true }).click()
    await heading(page, "Nice, that's logged").waitFor()
    assert.deepEqual(chats, ['I drank 500 ml of water'])
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-08-pulse-done.png` })

    // The Pulse panel is full screen on a phone: Next must close it.
    await next(page, 'Try it: open your History')
    await pulsePanel(page).waitFor({ state: 'detached' })
    await settle(page)
    await ringOn(page, '[data-tour="today-history"]')
    await uncovered(page, '[data-tour="today-history"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-09-history-waiting.png` })

    // The page stays usable on a practice step: open the More sheet, then
    // Skip step - the tour puts the sheet away.
    await page.locator('[data-tour="nav-more"]').click()
    await page.getByRole('dialog', { name: 'All sections' }).waitFor()
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await heading(page, 'Try it: see your achievements').waitFor()
    await page.getByRole('dialog', { name: 'All sections' }).waitFor({ state: 'detached' })
    await settle(page)
    await ringOn(page, '[data-tour="topbar-level"]')
    await uncovered(page, '[data-tour="topbar-level"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-10-achievements-waiting.png` })
    await page.locator('[data-tour="topbar-level"]').click()
    await page.waitForURL('**/achievements')
    await heading(page, 'Your badges live here').waitFor()
    await cardInViewport(page)

    await next(page, 'Try it: check your time zone')
    const zoneDialog = page.getByRole('dialog', { name: 'Account and security settings' })
    await zoneDialog.waitFor()
    await settle(page)
    await cardInViewport(page)
    await cardClear(page, 'footer button:has-text("Done")')
    await page.screenshot({ path: `${artifacts}/phone-11-timezone-waiting.png` })
    // The card folds to one line while working, and unfolds again.
    await dialog(page).getByRole('button', { name: 'Hide the instructions' }).click()
    const folded = page.locator('.tour-card')
    await folded.getByRole('button', { name: 'Show the instructions' }).waitFor()
    await settle(page)
    const foldedBox = await folded.boundingBox()
    assert.ok(foldedBox.height < 80, `a folded card is one line: ${foldedBox.height}`)
    const zoneCard = await page.locator('[data-tour="settings-time-zone"]').boundingBox()
    assert.ok(foldedBox.y >= zoneCard.y + zoneCard.height || foldedBox.y + foldedBox.height <= zoneCard.y,
      'folded, the card clears the whole time zone card')
    await page.screenshot({ path: `${artifacts}/phone-11b-timezone-folded.png` })
    await folded.getByRole('button', { name: 'Show the instructions' }).click()
    await heading(page, 'Try it: check your time zone').waitFor()
    // Already right: Done confirms it, with nothing to save.
    await zoneDialog.getByRole('button', { name: 'Done' }).click()
    await heading(page, 'Your clock is set').waitFor()
    assert.deepEqual(zonePuts, [], 'Done saves nothing')
    await page.screenshot({ path: `${artifacts}/phone-12-timezone-done.png` })

    // Next closes it; Back reopens it; Escape ends the tour and closes it too.
    await next(page, 'Settings: connected apps and your data')
    await zoneDialog.waitFor({ state: 'detached' })
    await settle(page)
    await spotlightOn(page, '[data-tour="settings-apps"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-13-settings.png` })
    await dialog(page).getByRole('button', { name: 'Back' }).click()
    await heading(page, 'Try it: check your time zone').waitFor()
    await zoneDialog.waitFor()
    await page.keyboard.press('Escape')
    await dialog(page).waitFor({ state: 'detached' })
    await zoneDialog.waitFor({ state: 'detached' })
    assert.ok(!page.url().includes('zone='), 'the tour closed the zone it opened')
    assert.equal(events.at(-1), 'skip')
    assert.ok(events.includes('pulse_complete'))

    // Help at phone width, reached from More.
    await page.getByRole('button', { name: 'More' }).click()
    await page.getByRole('link', { name: 'Help' }).click()
    await page.getByRole('heading', { name: 'Help', exact: true }).waitFor()
    await page.waitForTimeout(400)
    assert.ok(await fitsWidth(page), 'Help fits a 402px phone')
    await page.screenshot({ path: `${artifacts}/help-phone.png`, fullPage: true })

    // Replay from Help, and the plain steps that point at More.
    await page.getByRole('button', { name: 'Replay the tour' }).first().click()
    await heading(page, 'Welcome to Neural Log').waitFor()
    for (let step = 0; step < 10; step++) {
      await dialog(page).getByRole('button', { name: /^(Next|Skip step)$/ }).last().click()
      await page.waitForTimeout(60)
    }
    await heading(page, 'Help is always here').waitFor()
    await settle(page)
    await spotlightOn(page, '[data-tour="nav-more"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-14-help-step.png` })
    await dialog(page).getByRole('button', { name: 'Skip tour' }).click()
    await dialog(page).waitFor({ state: 'detached' })
    await context.close()
  }

  // --- Never during onboarding, never when the server says no ----------------
  {
    const { page, context } = await setup({ onboarded: false, viewport: { width: 1280, height: 800 } })
    await page.goto(baseURL + '/')
    await page.getByText('Finish setting up').waitFor()
    await page.waitForTimeout(800)
    assert.equal(await dialog(page).count(), 0, 'the tour waits until onboarding is over')
    await context.close()
  }
  {
    const { page, context } = await setup({ tutorial: { skipped_at: '2026-12-19 10:00:00', should_start: false }, viewport: { width: 1280, height: 800 } })
    await page.goto(baseURL + '/')
    await page.locator('[data-tour="home-today"]').waitFor()
    await page.waitForTimeout(800)
    assert.equal(await dialog(page).count(), 0, 'a skipped tour does not start again')
    await context.close()
  }
  {
    // A suite with no /api/tutorial fixture (it answers 503) sees no tour.
    const { page, context } = await setup({ viewport: { width: 1280, height: 800 } })
    await context.route('**/api/tutorial', route => route.fulfill({ status: 503, contentType: 'application/json', body: '{}' }))
    await page.goto(baseURL + '/')
    await page.locator('[data-tour="home-today"]').waitFor()
    await page.waitForTimeout(800)
    assert.equal(await dialog(page).count(), 0)
    await context.close()
  }

  assert.deepEqual(errors, [])
  console.log('help-and-tour: ok')
} finally {
  await browser.close()
}
