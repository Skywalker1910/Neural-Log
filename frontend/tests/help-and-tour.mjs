import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The first-run walkthrough and the Help page.
 *
 * The tour starts by itself on Home once onboarding is over, spotlights real
 * elements at desktop width and falls back to the bottom bar on a phone, sends
 * Pulse a message only when Send is pressed, and always lets go: Skip step,
 * Skip tour and Escape. /api/tutorial is a small in-memory fake of the server.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/help-and-tour')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const today = new Date().toLocaleDateString('en-CA')
const targets = { calories: 2200, protein_g: 120, sources: {} }
const summary = { level: 3, total_xp: 420, xp_into_level: 20, xp_for_next_level: 100, current_streak: 4, streak_multiplier_pct: 0, badges: [] }

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}

async function setup({ onboarded = true, tutorial = {}, ...options } = {}) {
  const state = {
    version: 1, last_step: null, completed_at: null, skipped_at: null, pulse_completed_at: null, should_start: true, ...tutorial,
  }
  const events = []
  const chats = []
  const context = await browser.newContext({ reducedMotion: 'reduce', ...options })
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
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: stream([{ type: 'done', reply: 'Nice start to the day.', queued: [], budget: {} }]) })
    }

    let body
    if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false, leaderboard_opt_out: false }
    else if (path === '/api/gamification/summary') body = summary
    else if (path === '/api/home') body = { ...summary, date: today, days_logged: 12, daily_score: null, discipline_score: null, latest_score: null, longest_streak: 9, today: { logged: false, completion_pct: 0, items_total: 10, items_completed: 0 }, attributes: [], trend: [] }
    else if (path === '/api/onboarding') body = { completed: onboarded, completed_at: onboarded ? '2026-09-01' : null, dismissed: false, should_prompt: !onboarded, step: 0, steps: [{ key: 'body', title: 'Body', blurb: '', fields: [] }], survey: [], answers: {}, baselines: { missing: [], bmi: null, bmr: null, tdee: null, age: null }, targets }
    else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
    else if (path === '/api/assistant/conversation') body = { messages: [] }
    else if (path === '/api/assistant/thread') body = { messages: [], next: null }
    else if (path.startsWith('/api/days/')) body = { date: today, logged: false, items: [], scores: null }
    else if (path === '/api/checklist-items') body = { success: true, items: [] }
    if (body === undefined) await json({ error: 'No fixture.' }, 503)
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return { page, context, events, chats, state }
}

const dialog = page => page.getByRole('dialog').filter({ hasText: /Step \d+ of \d+/ })
const title = page => dialog(page).getByRole('heading').innerText()
const fitsWidth = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

async function cardInViewport(page) {
  const box = await dialog(page).boundingBox()
  const size = page.viewportSize()
  assert.ok(box, 'the tour card is on screen')
  assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.width <= size.width + 1 && box.y + box.height <= size.height + 1,
    `the tour card fits the viewport: ${JSON.stringify(box)} in ${JSON.stringify(size)}`)
}

async function spotlightOn(page, selector) {
  const spot = await page.locator('.tour-spotlight').boundingBox()
  const target = await page.locator(selector).first().boundingBox()
  assert.ok(spot && target, `spotlight and ${selector} are both on screen`)
  assert.ok(spot.x <= target.x && spot.y <= target.y
    && spot.x + spot.width >= target.x + target.width && spot.y + spot.height >= target.y + target.height,
    `the spotlight surrounds ${selector}`)
}

async function next(page, expected) {
  await dialog(page).getByRole('button', { name: /^(Next|Finish)$/ }).click()
  if (expected) await dialog(page).getByRole('heading', { name: expected }).waitFor()
}

try {
  // --- Desktop: the whole tour, start to finish ------------------------------
  {
    const { page, context, events, chats, state } = await setup({ viewport: { width: 1280, height: 800 } })
    await page.goto(baseURL + '/')
    await dialog(page).getByRole('heading', { name: 'Welcome to Neural Log' }).waitFor()
    assert.equal(await page.locator('.tour-spotlight').count(), 0, 'the welcome step is a centred card')
    assert.ok(await dialog(page).getByRole('button', { name: 'Skip tour' }).isVisible())
    assert.ok(await dialog(page).getByRole('button', { name: 'Skip step' }).isVisible())
    assert.equal(await dialog(page).getByRole('link', { name: 'Privacy' }).getAttribute('href'), '/privacy')
    await page.screenshot({ path: `${artifacts}/desktop-welcome.png` })

    await next(page, 'Home: your day at a glance')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="home-today"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-home.png` })

    await next(page, 'The daily check-in')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="home-checkin"]')

    await next(page, 'Your workspaces')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="nav-main"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-workspaces.png` })

    await next(page, 'Meet Pulse')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="pulse-launcher"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-pulse.png` })

    // The Pulse mini-tutorial sends nothing until Send is pressed.
    await next(page, 'Try it: log breakfast with Pulse')
    const box = dialog(page).getByRole('textbox', { name: 'Message to Pulse' })
    assert.equal(await box.inputValue(), 'I had oats and a coffee for breakfast')
    await page.waitForTimeout(400)
    assert.deepEqual(chats, [], 'nothing is sent to Pulse before Send')
    await page.screenshot({ path: `${artifacts}/desktop-pulse-try.png` })
    await dialog(page).getByRole('button', { name: 'Send to Pulse' }).click()
    await page.getByText('Nice start to the day.').waitFor()
    assert.deepEqual(chats, ['I had oats and a coffee for breakfast'])
    assert.ok(events.includes('pulse_complete'))
    await page.getByRole('button', { name: 'Resume tour' }).waitFor()
    await page.screenshot({ path: `${artifacts}/desktop-paused.png` })

    // Closing Pulse picks the tour up again, on the next step's page.
    await page.getByRole('button', { name: 'Close Pulse' }).click()
    await dialog(page).getByRole('heading', { name: 'History and the 7-day lock' }).waitFor()
    await page.waitForURL('**/today')
    await page.waitForTimeout(200)
    await spotlightOn(page, '[data-tour="today-history"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-history.png` })

    // Back works across pages too.
    await dialog(page).getByRole('button', { name: 'Back' }).click()
    await dialog(page).getByRole('heading', { name: 'Try it: log breakfast with Pulse' }).waitFor()
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await dialog(page).getByRole('heading', { name: 'History and the 7-day lock' }).waitFor()

    await next(page, 'Achievements and XP')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="nav-achievements"]')
    await next(page, 'Settings: connected apps and your data')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="nav-settings"]')
    await next(page, 'Help is always here')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="nav-help"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/desktop-help-step.png` })
    await next(page, 'You are all set')
    await page.screenshot({ path: `${artifacts}/desktop-done.png` })
    await next(page)
    await dialog(page).waitFor({ state: 'detached' })
    assert.equal(events.at(-1), 'complete')
    assert.ok(state.completed_at)
    assert.ok(events.includes('step:welcome') && events.includes('step:done'))

    // Finished: going Home again starts nothing.
    await page.goto(baseURL + '/')
    await page.locator('[data-tour="home-today"]').waitFor()
    await page.waitForTimeout(600)
    assert.equal(await dialog(page).count(), 0, 'a finished tour does not start again')

    // --- Help, and Replay the tour from it, then Escape ----------------------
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

    // A "Try it" link deep-links into the app.
    await page.getByRole('button', { name: 'Where is everything I logged?' }).click()
    await page.getByRole('link', { name: 'Open History' }).click()
    await page.waitForURL('**/history/checkins')
    await page.goBack()
    await page.waitForURL('**/help')

    // Example messages send only when their own button is pressed.
    await page.getByRole('button', { name: 'Example messages to try' }).click()
    const before = chats.length
    await page.getByRole('button', { name: 'Send to Pulse: Make me a study plan.' }).waitFor()
    assert.equal(chats.length, before)
    assert.equal(await page.getByRole('link', { name: 'Privacy policy' }).getAttribute('href'), '/privacy')

    await page.getByRole('button', { name: 'Replay the tour' }).first().click()
    await dialog(page).getByRole('heading', { name: 'Welcome to Neural Log' }).waitFor()
    assert.ok(events.includes('restart'))
    await page.keyboard.press('Escape')
    await dialog(page).waitFor({ state: 'detached' })
    assert.equal(events.at(-1), 'skip')
    assert.equal(await page.locator('[data-testid="tour"]').count(), 0, 'nothing of the tour is left on screen')
    await context.close()
  }

  // --- Phone: steps fall back to what is on screen ---------------------------
  {
    const { page, context, events } = await setup({ viewport: { width: 402, height: 874 }, isMobile: true, hasTouch: true })
    await page.goto(baseURL + '/')
    await dialog(page).getByRole('heading', { name: 'Welcome to Neural Log' }).waitFor()
    await cardInViewport(page)
    assert.ok(await fitsWidth(page))
    await page.screenshot({ path: `${artifacts}/phone-welcome.png` })
    await next(page, 'Home: your day at a glance')
    await page.waitForTimeout(150)
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-home.png` })
    await next(page, 'The daily check-in')
    await next(page, 'Your workspaces')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="bottom-nav"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-workspaces.png` })
    await next(page, 'Meet Pulse')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="pulse-launcher"]')
    await next(page, 'Try it: log breakfast with Pulse')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-pulse-try.png` })
    await dialog(page).getByRole('button', { name: 'Skip step' }).click()
    await dialog(page).getByRole('heading', { name: 'History and the 7-day lock' }).waitFor()
    await page.waitForTimeout(200)
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-history.png` })
    await next(page, 'Achievements and XP')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="topbar-level"]')
    await cardInViewport(page)
    await next(page, 'Settings: connected apps and your data')
    await page.waitForTimeout(150)
    await spotlightOn(page, '[data-tour="nav-more"]')
    await cardInViewport(page)
    await page.screenshot({ path: `${artifacts}/phone-settings.png` })
    await dialog(page).getByRole('button', { name: 'Skip tour' }).click()
    await dialog(page).waitFor({ state: 'detached' })
    assert.equal(events.at(-1), 'skip')
    assert.ok(!events.includes('pulse_complete'), 'skipping the Pulse step records nothing for it')

    // Help at phone width, reached from More.
    await page.getByRole('button', { name: 'More' }).click()
    await page.getByRole('link', { name: 'Help' }).click()
    await page.getByRole('heading', { name: 'Help', exact: true }).waitFor()
    await page.waitForTimeout(400)
    assert.ok(await fitsWidth(page), 'Help fits a 402px phone')
    await page.screenshot({ path: `${artifacts}/help-phone.png`, fullPage: true })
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
