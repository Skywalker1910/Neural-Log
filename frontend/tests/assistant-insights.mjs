import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Pulse answering with numbers: chart cards under a reply, and the read-back
 * after saving.
 *
 * The stream is scripted, so this checks what the panel draws from a chart
 * spec and from a read-back warning, at phone width, not what a model says.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant-insights')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const day = '2026-12-17'

const sleepSummary = 'Sleep averaged 7.5 h across 2 of 3 days logged (Dec 15 to Dec 17 2026). 1 day had nothing logged and is left out, not counted as zero.'
const sleepChart = {
  id: 'chart-1', type: 'line', title: 'Sleep by day', metric: 'sleep_hours', unit: 'h', accent: 'recovery',
  domain: null, bucket: 'day', range: { from: '2026-12-15', to: day, days: 3 }, observed_days: 2, missing_days: 1,
  summary: sleepSummary,
  series: [{ key: 'sleep_hours', label: 'Sleep', points: [
    { x: '2026-12-15', label: 'Dec 15', value: 7 },
    { x: '2026-12-16', label: 'Dec 16', value: null },
    { x: '2026-12-17', label: 'Dec 17', value: 8 },
  ] }],
}
const compareSummary = 'Study time (total): 300 min (Dec 11 to Dec 17 2026, 4 of 7 days logged) against 180 min (Dec 4 to Dec 10 2026, 3 of 7 days logged). Unlogged days are left out, not counted as zero.'
const compareChart = {
  id: 'chart-2', type: 'bar', title: 'Study time: two periods', metric: 'study_minutes', unit: 'min', accent: 'learning',
  domain: null, bucket: null, range: { from: '2026-12-04', to: day, days: 14 }, observed_days: 7, missing_days: 7,
  summary: compareSummary,
  series: [{ key: 'study_minutes', label: 'Study time', points: [
    { x: '2026-12-04', label: 'Dec 4-10', value: 180 },
    { x: '2026-12-11', label: 'Dec 11-17', value: 300 },
  ] }],
}
const applied = {
  id: 9, type: 'meal', summary: `Breakfast on ${day}: Oats 80 g`, date: day, status: 'applied', undoable: true,
  target: { path: `/nutrition?date=${day}&highlight=food_entries:41`, label: 'Nutrition' },
  entities: [{ table: 'food_entries', id: 41 }],
  stored_summary: `Breakfast on ${day}: Rolled oats 40 g`,
  warning: 'What was stored differs from what was asked for - Oats grams: asked for 80, stored 40.',
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}

const turns = [
  stream([{ type: 'done', reply: 'Your sleep is steady, and you studied more this week.', queued: [], budget: {}, card: null,
            charts: [sleepChart, compareChart] }]),
  stream([
    { type: 'done', reply: 'Adding 80 g of oats.', queued: [{ type: 'meal', summary: applied.summary }], budget: {}, charts: [] },
    { type: 'applied', id: 3, actions: [applied], applied: ['Logged 1 item(s)'], failed: null, warnings: [applied.warning] },
  ]),
]

// A phone: the panel is full width here, which is where a chart would overflow.
const context = await browser.newContext({ viewport: { width: 402, height: 874 }, reducedMotion: 'reduce' })
await context.route('**/api/**', async route => {
  const path = new URL(route.request().url()).pathname
  if (path === '/api/assistant/chat') {
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: turns.shift() ?? stream([]) })
    return
  }
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

try {
  await page.goto(baseURL + '/settings')
  await page.getByRole('button', { name: 'Open Pulse' }).click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('how has my sleep been, and am I studying more?')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()

  // 1. The reply is a sentence; the charts carry the data.
  await panel.getByText('Your sleep is steady').waitFor()
  const sleep = panel.getByRole('figure', { name: 'Sleep by day' })
  await sleep.waitFor()
  await sleep.locator('svg.recharts-surface').first().waitFor()
  assert.ok(await sleep.getByText('2 of 3 days logged', { exact: true }).isVisible())
  assert.ok(await sleep.getByText(sleepSummary).isVisible())
  // A screen reader hears the range, the n and the gap instead of the picture.
  const label = await sleep.getByRole('img').getAttribute('aria-label')
  assert.match(label, /2 of 3 days logged/)
  assert.match(label, /1 of 3 days have nothing logged/)

  const study = panel.getByRole('figure', { name: 'Study time: two periods' })
  await study.locator('svg.recharts-surface').first().waitFor()
  assert.equal(await study.locator('.recharts-bar-rectangle').count(), 2)
  assert.equal(await study.getByText('days logged', { exact: false }).count(), 1) // the caption only
  // Two bars, two labels: neither period's label is thinned away.
  for (const tick of ['Dec 4-10', 'Dec 11-17']) assert.equal(await study.locator('svg text', { hasText: tick }).count(), 1)

  // Phone width: nothing spills sideways.
  const overflow = await panel.evaluate(element => {
    const scroller = element.querySelector('[aria-live="polite"]')
    return scroller.scrollWidth - scroller.clientWidth
  })
  assert.ok(overflow <= 0, `the panel scrolls sideways by ${overflow}px`)
  const box = await sleep.boundingBox()
  assert.ok(box.x + box.width <= 402, 'the chart card fits the screen')
  await page.screenshot({ path: `${artifacts}/charts-phone.png`, fullPage: false })

  // 2. Saved: the confirmation shows what was stored, and a mismatch is not hidden.
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('80 g oats for breakfast')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()
  const changes = panel.getByRole('region', { name: 'Changes made' })
  await changes.waitFor()
  assert.ok(await changes.getByText(applied.stored_summary).isVisible())
  assert.equal(await changes.getByText(applied.summary).count(), 0)
  const warning = changes.getByRole('alert')
  assert.match(await warning.innerText(), /asked for 80, stored 40/)
  await changes.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/readback-warning.png` })

  assert.deepEqual(errors, [])
  console.log('Pulse chart cards (line and bar, phone width, accessible summary) and read-back warning checks passed.')
} finally {
  await browser.close()
}
