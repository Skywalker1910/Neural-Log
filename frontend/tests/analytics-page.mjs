import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Analytics in quadrants: every number in one list on the left, adherence then
 * attributes on the right, the line chart across the bottom. Picking a number
 * charts it. At phone width it is one column with no sideways scroll, and a
 * tap brings the chart into view.
 *
 * /api/analytics is a fixed fake, so this checks the page, not the maths.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/analytics')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const days = Array.from({ length: 30 }, (_, index) => {
  const date = new Date(Date.UTC(2026, 10, 19 + index))
  return date.toISOString().slice(0, 10)
})
const metric = (key, label, unit, accent, value, delta, aggregate = 'avg') => ({
  key, label, unit, accent, aggregate, domain: key === 'daily_score' ? [0, 100] : null,
  value, previous: value, delta: 0, delta_pct: delta, observed_days: 25, previous_observed_days: 25, days: 30,
  series: days.map((date, index) => ({ date, value: index % 7 === 3 ? null : value + (index % 5) })),
})
const analytics = {
  period: '30',
  range: { start: days[0], end: days.at(-1), days: 30, label: 'Last 30 days' },
  previous: { start: '2026-10-20', end: '2026-11-18', days: 30 },
  metrics: [
    metric('daily_score', 'Daily score', '', 'brand', 79.9, 6.1),
    metric('discipline', 'Discipline', '', 'discipline', 75, -0.1),
    metric('xp', 'XP earned', ' XP', 'goals', 4194, 9.4, 'sum'),
    metric('working_sets', 'Working sets', '', 'fitness', 153, null, 'sum'),
    metric('sleep_minutes', 'Sleep', '', 'lifestyle', 483, -1.2),
    metric('protein', 'Protein', ' g', 'recovery', 128, -2.3),
  ],
  calendar: days.map((date, index) => ({ date, logged: index % 6 !== 0, completion_pct: 70, items_completed: 7, items_total: 10, daily_score: 80 })),
  attributes: ['Discipline', 'Knowledge', 'Strength', 'Stamina', 'Agility', 'Recovery'].map((attribute, index) => ({
    attribute, score: 60 + index * 4, previous: 58 + index * 3, delta: index - 2, status: 'ok', sample_days: 25,
  })),
  days_logged: 25,
}

const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' })
await context.route('**/api/**', async route => {
  const path = new URL(route.request().url()).pathname
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false, leaderboard_opt_out: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  else if (path === '/api/analytics') body = analytics
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

try {
  // Desktop: numbers left, adherence then attributes right, the chart below both.
  await page.goto(`${baseURL}/analytics`)
  const numbers = page.getByRole('list', { name: 'Your numbers' })
  await numbers.waitFor()
  assert.equal(await numbers.getByRole('listitem').count(), 6, 'one row per metric')
  assert.match(await numbers.getByRole('button', { name: /Working sets/ }).innerText(), /no comparison/,
    'no previous data is not shown as no change')

  const box = async name => page.getByRole('heading', { name, exact: true }).boundingBox()
  const [list, adherence, attributes, chart] = await Promise.all([
    numbers.boundingBox(), box('Adherence'), box('Attributes'), box('Daily score')])
  assert.ok(list.x < adherence.x, 'numbers on the left, adherence on the right')
  assert.ok(Math.abs(attributes.x - adherence.x) < 2 && attributes.y > adherence.y, 'attributes under adherence')
  assert.ok(chart.y > list.y + list.height && chart.y > attributes.y, 'the line chart runs across the bottom')
  await page.screenshot({ path: `${artifacts}/analytics-desktop.png`, fullPage: true })

  // Picking a number charts it.
  const sleep = numbers.getByRole('button', { name: /Sleep/ })
  await sleep.click()
  assert.equal(await sleep.getAttribute('aria-pressed'), 'true')
  await page.getByRole('heading', { name: 'Sleep', exact: true }).waitFor()
  assert.equal(await page.getByRole('combobox', { name: 'Metric to chart' }).inputValue(), 'sleep_minutes')

  // Phone: one column, no sideways scroll, a tap scrolls to the chart.
  await page.setViewportSize({ width: 402, height: 874 })
  await page.goto(`${baseURL}/analytics`)
  await numbers.waitFor()
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  assert.ok(wide <= 1, `no horizontal scroll at 402 px (${wide}px over)`)
  await page.screenshot({ path: `${artifacts}/analytics-phone.png`, fullPage: true })
  await numbers.getByRole('button', { name: /Protein/ }).click()
  const heading = page.getByRole('heading', { name: 'Protein', exact: true })
  await heading.waitFor()
  await page.waitForFunction(() => {
    const title = [...document.querySelectorAll('h2, h3')].find(node => node.textContent === 'Protein')
    const top = title?.getBoundingClientRect().top ?? -1
    return top >= 0 && top < window.innerHeight
  }, null, { timeout: 5000 })

  assert.deepEqual(errors, [])
  console.log('Analytics: numbers list left, adherence then attributes right, chart across the bottom; a picked number is charted; one column at 402 px with no side scroll and a tap brings the chart into view.')
} finally {
  await browser.close()
}
