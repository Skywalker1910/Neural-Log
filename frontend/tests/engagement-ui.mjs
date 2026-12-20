import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/engagement')
mkdirSync(artifacts, { recursive: true })

const badges = [
  ['first-log', 'First Steps', 'consistency', 'bronze', true, 12, 1],
  ['week-streak', 'One Week Strong', 'consistency', 'bronze', false, 4, 7],
  ['century', 'Century Club', 'consistency', 'gold', false, 12, 100],
  ['first-workout', 'Rack Pulled', 'training', 'bronze', true, 9, 1],
  ['workouts-25', 'Regular', 'training', 'silver', false, 9, 25],
  ['first-meal', 'Weighed and Measured', 'nutrition', 'bronze', true, 12, 1],
  ['nights-30', 'Well Rested', 'lifestyle', 'silver', false, 15, 30],
  ['first-study', 'Opened the Book', 'learning', 'bronze', false, 0, 1],
  ['level-10', 'Double Digits', 'mastery', 'gold', false, 3, 10],
  ['pulse-meal', 'Told, Not Typed', 'pulse', 'bronze', true, 1, 1],
  ['pulse-changes-50', 'Fluent', 'pulse', 'silver', false, 12, 50],
  ['tour-complete', 'Shown Around', 'technology', 'bronze', false, 0, 1],
  ['connect-claude', 'Hello, Claude', 'technology', 'bronze', true, 1, 1],
  ['connect-both', 'Multi-platform', 'technology', 'silver', false, 1, 2],
].map(([code, name, category, tier, earned, current, threshold]) => ({ code, name, category, tier, earned, current, threshold, progress: Math.min(1, current / threshold), xp_reward: 25, description: `Reach ${threshold} recorded milestones in ${category}.` }))
const targets = { calories: 2200, protein_g: 120, carbs_g: 260, fat_g: 65, fibre_g: 30, water_ml: 2500, steps: 8000, sleep_minutes: 480, weekly_study_minutes: 120, sources: { calories: 'set', protein: 'set' } }
const summary = { level: 3, total_xp: 420, xp_into_level: 20, xp_for_next_level: 100, current_streak: 4, streak_multiplier_pct: 0, badges }
const onboarding = { completed: true, completed_at: '2026-09-01', should_prompt: false, step: 0, steps: [], survey: [], answers: { goal: 'maintain', activity_level: 'moderate' }, baselines: { missing: [], bmi: null, bmr: null, tdee: null, age: null }, targets }
const errors = []
// 55 awards, three a day, newest first: enough for several pages of the ledger.
const xpEntries = Array.from({ length: 55 }, (_, index) => ({
  id: 1000 - index, date: `2026-09-${String(23 - Math.floor(index / 3)).padStart(2, '0')}`, source: 'training',
  source_key: `k${index}`, reason: `Award ${index + 1}`, base_xp: 5, multiplier_pct: 0, xp: 5, capped_from: null, evidence: 'measured',
}))
const ledgerPages = []
function ledgerPage(params) {
  ledgerPages.push(params.toString())
  const limit = Number(params.get('limit') || 20)
  const [beforeDate, beforeId] = (params.get('before') || '').split('_')
  const rows = xpEntries.filter(entry => (!params.get('from') || entry.date >= params.get('from')) && (!params.get('to') || entry.date <= params.get('to'))
    && (!beforeDate || entry.date < beforeDate || (entry.date === beforeDate && entry.id < Number(beforeId))))
  const page = rows.slice(0, limit)
  return { entries: page, next: rows.length > limit ? `${page.at(-1).date}_${page.at(-1).id}` : null }
}
const unexpected = new Set()
const mutations = []
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })

async function setup({ username = 'Alex Morgan', empty = false, unavailable = false, ...options } = {}) {
  const context = await browser.newContext(options)
  await context.route('**/api/**', async route => {
    const request = route.request()
    if (request.method() !== 'GET') mutations.push(request.url())
    const path = new URL(request.url()).pathname
    let body
    let status = 200
    if (path === '/api/current-user') body = { user_id: 1, username, is_admin: false, selected_path: 'A balanced everyday', selected_path_id: null, leaderboard_opt_out: false }
    else if (path === '/api/gamification/summary') {
      body = empty ? { ...summary, current_streak: 0, badges: badges.map(badge => ({ ...badge, earned: false, current: 0, progress: 0 })) } : summary
      if (unavailable) { status = 503; body = { error: 'Temporarily unavailable' } }
    }
    else if (path === '/api/gamification/ledger') body = { entries: empty ? [] : xpEntries.slice(0, 10), by_source: [], evidence: { measured: 0, claimed: 0 } }
    else if (path === '/api/gamification/ledger/entries') body = ledgerPage(new URL(request.url()).searchParams)
    else if (path === '/api/home') body = { ...summary, date: '2026-09-23', days_logged: empty ? 0 : 12, daily_score: null, discipline_score: null, latest_score: null, longest_streak: empty ? 0 : 9, today: { logged: false, completion_pct: 0, items_total: 10, items_completed: 0 }, attributes: [], trend: [] }
    else if (path === '/api/onboarding') body = onboarding
    // The walkthrough, already finished: this suite is not about it (see help-and-tour.mjs).
    else if (path === '/api/tutorial') body = { version: 1, last_step: 'done', completed_at: '2026-09-01 10:00:00', skipped_at: null, pulse_completed_at: null, should_start: false }
    else if (path === '/api/attributes') body = { attributes: [] }
    else if (path === '/api/assistant/state') body = { configured: false }
    else if (path === '/api/journal/entries') body = { entries: [{ date: '2026-09-22', journal: 'A quiet, good day.' }] }
    else { unexpected.add(path); body = {} }
    await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return { page, context }
}

async function noOverflow(page) {
  const sizes = await page.evaluate(() => ({ width: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }))
  if (sizes.content > sizes.width) {
    console.log(await page.locator('body *').evaluateAll(elements => elements.filter(element => element.getBoundingClientRect().right > document.documentElement.clientWidth + 1).map(element => ({ tag: element.tagName, className: element.getAttribute('class'), width: element.getBoundingClientRect().width })).slice(-10)))
    await page.screenshot({ path: resolve(artifacts, 'overflow.png'), fullPage: true })
  }
  assert.ok(sizes.content <= sizes.width, `Horizontal overflow: ${JSON.stringify(sizes)}`)
}

try {
  const { page, context } = await setup({ viewport: { width: 1440, height: 1050 } })
  await page.goto(`${baseURL}/profile`)
  await page.getByRole('heading', { name: 'Alex Morgan', exact: true }).waitFor()
  await page.getByRole('link', { name: "Alex Morgan's profile" }).first().waitFor()
  assert.equal(await page.getByRole('link', { name: "Alex Morgan's profile" }).count(), 2)
  assert.equal(await page.locator('.profile-medal').count(), 3)
  await page.waitForTimeout(700)
  await noOverflow(page)
  await page.screenshot({ path: resolve(artifacts, 'profile-desktop.png'), fullPage: true })
  const card = page.locator('.profile-identity')
  const box = await card.boundingBox()
  await page.mouse.move(box.x + box.width * .8, box.y + box.height * .3)
  await page.waitForTimeout(300)
  assert.notEqual(await card.evaluate(element => getComputedStyle(element).getPropertyValue('--tilt-y')), '')
  await page.mouse.move(10, 10)
  assert.equal(await card.evaluate(element => element.style.getPropertyValue('--tilt-y')), '')
  await page.getByRole('link', { name: 'Explore your achievements' }).click()
  await page.getByRole('heading', { name: 'Little wins. Lasting reminders.' }).waitFor()
  await page.getByRole('article', { name: 'First Steps' }).waitFor()
  assert.equal(await page.locator('.achievement-card').count(), badges.length)
  const locked = page.getByRole('article', { name: 'Regular', exact: true })
  assert.equal(await locked.getByRole('progressbar').getAttribute('aria-valuenow'), '36')
  assert.equal(await locked.locator('.achievement-copy').evaluate(element => getComputedStyle(element).filter), 'none')
  assert.match(await locked.locator('.achievement-emblem').evaluate(element => getComputedStyle(element).filter), /blur/)
  await page.waitForTimeout(900)
  await page.screenshot({ path: resolve(artifacts, 'achievements-desktop.png'), fullPage: true })
  // Recent XP shows the latest ten; View more opens the ledger in a locked
  // window that reads further pages only as it is scrolled, and filters by date.
  const recent = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Recent XP' }) })
  assert.equal(await recent.getByText(/^Award \d+$/).count(), 10)
  assert.equal(ledgerPages.length, 0, 'the full ledger is not read until it is opened')
  await recent.getByRole('button', { name: 'View more', exact: true }).click()
  const ledger = page.getByRole('dialog', { name: 'XP ledger' })
  await ledger.getByText('Award 10', { exact: true }).waitFor()
  assert.equal(await page.evaluate(() => document.body.style.overflow), 'hidden')
  const shown = () => ledger.locator('[aria-label="XP entries"] > div').count()
  for (let step = 0; step < 6 && await shown() < 55; step++) {
    await ledger.locator('[aria-label="XP entries"] > div').last().scrollIntoViewIfNeeded()
    await page.waitForTimeout(400)
  }
  assert.equal(await shown(), 55)
  await ledger.getByText('That is the start of your ledger.').waitFor()
  assert.ok(ledgerPages.length >= 3 && ledgerPages.slice(1).every(query => query.includes('before=')), 'later pages carry the cursor')
  await ledger.getByLabel('From date').fill('2026-09-20')
  await ledger.getByLabel('To date').fill('2026-09-21')
  await ledger.getByText('That is everything in these dates.').waitFor()
  assert.deepEqual([...new Set(await ledger.locator('[aria-label="XP entries"] > div > span:first-child').allInnerTexts())], ['2026-09-21', '2026-09-20'])
  await ledger.getByRole('button', { name: 'Clear' }).click()
  await page.getByRole('button', { name: 'Close dialog' }).click()
  await ledger.waitFor({ state: 'hidden' })
  await page.getByRole('group', { name: 'Achievement category' }).getByRole('button', { name: 'Training', exact: true }).click()
  assert.equal(await page.locator('.achievement-card').count(), 2)
  await page.getByRole('combobox', { name: 'Achievement status' }).selectOption('earned')
  assert.equal(await page.locator('.achievement-card').count(), 1)
  await page.getByRole('article', { name: 'Rack Pulled' }).waitFor()
  await page.getByRole('group', { name: 'Achievement category' }).getByRole('button', { name: 'Learning', exact: true }).click()
  await page.getByText('No badges here yet.', { exact: false }).waitFor()
  await page.getByRole('combobox', { name: 'Achievement status' }).selectOption('locked')
  await page.getByRole('article', { name: 'Opened the Book' }).waitFor()
  // Pulse and Technology have their own chips, cards and a line saying what counts.
  await page.getByRole('combobox', { name: 'Achievement status' }).selectOption('all')
  await page.getByRole('group', { name: 'Achievement category' }).getByRole('button', { name: 'Technology', exact: true }).click()
  assert.equal(await page.locator('.achievement-card').count(), 3)
  await page.getByText('More technology badges arrive with new features.', { exact: false }).waitFor()
  await page.getByRole('article', { name: 'Hello, Claude' }).waitFor()
  await page.waitForTimeout(500)
  await page.screenshot({ path: resolve(artifacts, 'achievements-technology.png'), fullPage: true })
  await page.getByRole('group', { name: 'Achievement category' }).getByRole('button', { name: 'Pulse', exact: true }).click()
  assert.equal(await page.locator('.achievement-card').count(), 2)
  await page.getByRole('article', { name: 'Fluent' }).waitFor()
  await page.goto(baseURL)
  await page.getByRole('heading', { name: 'Daily score' }).waitFor()
  await page.waitForTimeout(700)
  await page.screenshot({ path: resolve(artifacts, 'home-desktop.png'), fullPage: true })
  assert.equal(await page.getByRole('link', { name: 'Start check-in', exact: true }).getAttribute('href'), '/today')
  // The day is an open title, not a card.
  assert.equal(await page.getByRole('region', { name: 'Today' }).evaluate(el => getComputedStyle(el).borderTopWidth), '0px')
  // Books fan out on Home: the first is revealed, pointing at another pulls it out,
  // and a covered book's visible slice is clickable.
  const fan = page.locator('.book-fan-item')
  assert.equal(await fan.count(), 4)
  assert.ok((await fan.nth(0).getAttribute('class')).includes('is-revealed'))
  const journalBefore = await fan.nth(2).boundingBox()
  await fan.nth(2).hover({ position: { x: 10, y: 60 } })
  await page.waitForFunction(() => document.querySelectorAll('.book-fan-item')[2].classList.contains('is-revealed'))
  await page.waitForTimeout(650)
  assert.ok((await fan.nth(2).boundingBox()).x < journalBefore.x - 40, 'the pointed-at book slides out to show its whole cover')
  await fan.nth(2).click()
  await page.getByRole('dialog', { name: 'Journal' }).waitFor()
  await page.getByRole('button', { name: 'Close book', exact: true }).click()
  await page.getByRole('dialog', { name: 'Journal' }).waitFor({ state: 'hidden' })
  await context.close()

  for (const width of [390, 320]) {
    const { page: mobile, context: mobileContext } = await setup({ viewport: { width, height: 844 }, isMobile: true, hasTouch: true, username: 'AlexandraMorganWithAnExtraLongName' })
    await mobile.goto(`${baseURL}/profile`)
    await mobile.getByRole('heading', { name: 'AlexandraMorganWithAnExtraLongName' }).waitFor()
    await noOverflow(mobile)
    await mobile.getByRole('button', { name: 'More', exact: true }).click()
    const profileLink = mobile.getByRole('dialog').getByRole('link', { name: "AlexandraMorganWithAnExtraLongName's profile" })
    await profileLink.click()
    await mobile.getByRole('dialog').waitFor({ state: 'hidden' })
    await mobile.waitForTimeout(900)
    await mobile.screenshot({ path: resolve(artifacts, `profile-${width}.png`), fullPage: true })
    await mobile.goto(`${baseURL}/achievements`)
    await mobile.getByRole('article', { name: 'First Steps' }).waitFor()
    await noOverflow(mobile)
    await mobile.getByRole('combobox', { name: 'Achievement status' }).selectOption('locked')
    assert.equal(await mobile.locator('.achievement-earned').count(), 0)
    await mobile.waitForTimeout(900)
    await mobile.screenshot({ path: resolve(artifacts, `achievements-${width}.png`), fullPage: true })
    await mobile.goto(baseURL)
    await mobile.getByRole('heading', { name: 'Daily score' }).waitFor()
    await noOverflow(mobile)
    await mobile.waitForTimeout(900)
    await mobile.screenshot({ path: resolve(artifacts, `home-${width}.png`), fullPage: true })
    await mobileContext.close()
  }

  const { page: reduced, context: reducedContext } = await setup({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce', empty: true })
  await reduced.goto(`${baseURL}/profile`)
  await reduced.getByText('Your collection starts with a first step.').waitFor()
  await reduced.locator('.profile-identity').hover()
  assert.equal(await reduced.locator('.profile-identity').evaluate(element => getComputedStyle(element).transform), 'none')
  assert.equal(await reduced.locator('.profile-spark').evaluate(element => getComputedStyle(element).animationName), 'none')
  await reduced.goto(baseURL)
  await reduced.getByText('No check-ins in the last two weeks').waitFor()
  await reduced.goto(`${baseURL}/profile`)
  await reduced.locator('.illustration-float').first().waitFor({ state: 'attached' })
  assert.equal(await reduced.locator('.illustration-float').evaluate(element => getComputedStyle(element).animationName), 'none')
  await reducedContext.close()

  const { page: unavailablePage, context: unavailableContext } = await setup({ unavailable: true })
  await unavailablePage.goto(`${baseURL}/profile`)
  await unavailablePage.getByText('Your collection is unavailable right now.', { exact: false }).waitFor()
  await unavailablePage.getByRole('heading', { name: 'Alex Morgan', exact: true }).waitFor()
  assert.equal(await unavailablePage.getByText('Your collection starts with a first step.').count(), 0)
  await unavailableContext.close()
  assert.deepEqual([...unexpected], [], 'Unexpected API requests need fixtures')
  assert.deepEqual(mutations, [], 'Visual browsing must not change account data')
  assert.deepEqual(errors, [], 'No browser runtime errors')
  console.log('Engagement UI passed: home book fan, profile identity, badge filters, locked progress, the paged XP ledger with its date filter, mobile navigation, long names, empty/error states, reduced motion, and read-only browsing.')
} finally {
  await browser.close()
}
