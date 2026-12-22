// The weekly letter email links to one edition: /feed?edition=<week_end>.
// It opens that edition when the paper has it, and says so (showing the
// latest) when it does not.
import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui')
mkdirSync(artifacts, { recursive: true })
for (let attempt = 0; attempt < 50; attempt++) {
  if (await fetch(baseURL).then((response) => response.ok).catch(() => false)) break
  if (attempt === 49) throw new Error('Start the Vite preview before running browser tests.')
  await new Promise((done) => setTimeout(done, 200))
}

const week = (end) => Array.from({ length: 7 }, (_, index) => {
  const date = new Date(`${end}T12:00:00Z`); date.setUTCDate(date.getUTCDate() - 6 + index)
  return { date: date.toISOString().slice(0, 10), calories: 2000, protein_g: 100, sessions: index % 2, sets: index % 2 ? 12 : 0, volume: 900, sleep_minutes: 450, water_ml: 2000, steps: 6000, mood: 4, study_minutes: 20 }
})
const post = (id, end, title) => ({
  id, week_end: end, generated_at: `${end} 13:00:00`, source: 'assistant',
  snapshot: { start: week(end)[0].date, end, days: week(end), previous_days: [] },
  report: { title, summary: `The week ending ${end}.`, strengths: [{ title: 'Steady', body: 'Recorded most days.' }], opportunities: [], next_steps: [], coverage_note: 'Recorded data only.' },
})
const posts = [post(1, '2026-09-13', 'The older edition headline'), post(2, '2026-09-20', 'The latest edition headline')]

async function onScreen(page, name) {
  return page.getByRole('heading', { name }).evaluateAll((nodes) => nodes.some((node) => {
    const box = node.getBoundingClientRect()
    const hidden = node.closest('[aria-hidden="true"], [inert]')
    return !hidden && box.width > 0 && box.left >= 0 && box.right <= innerWidth && box.bottom > 0 && box.top < innerHeight
  }))
}

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
async function open(path, viewport) {
  const context = await browser.newContext({ viewport })
  await context.route('**/api/**', async (route) => {
    const url = new URL(route.request().url()).pathname
    let body = {}
    if (url === '/api/current-user') body = { id: 1, username: 'Reader', is_admin: false }
    else if (url === '/api/gamification/summary') body = { level: 1, xp_for_next_level: 100, xp_into_level: 5, current_streak: 1 }
    else if (url === '/api/assistant/state') body = { configured: false }
    else if (url === '/api/feed/posts') body = { posts, configured: true, has_data: true, latest_week_end: '2026-09-20' }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  })
  const page = await context.newPage()
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto(`${baseURL}${path}`)
  return { page, context }
}

for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
  const older = await open('/feed?edition=2026-09-13', viewport)
  await older.page.getByRole('heading', { name: 'The older edition headline' }).first().waitFor()
  assert.equal(await older.page.getByTestId('edition-missing').count(), 0)
  // The book keeps neighbouring pages rendered off to the side; what counts is what is on screen.
  assert.equal(await onScreen(older.page, 'The older edition headline'), true, 'the linked edition is open')
  assert.equal(await onScreen(older.page, 'The latest edition headline'), false, 'not the latest')
  await older.page.screenshot({ path: `${artifacts}/feed-edition-link-${viewport.width}.png` })
  await older.context.close()

  const missing = await open('/feed?edition=2025-01-05', viewport)
  await missing.page.getByTestId('edition-missing').waitFor()
  assert.match(await missing.page.getByTestId('edition-missing').innerText(), /January 5, 2025.*latest/s)
  await missing.page.getByRole('heading', { name: 'The latest edition headline' }).first().waitFor()
  await missing.page.getByRole('button', { name: 'Dismiss' }).click()
  await missing.page.getByTestId('edition-missing').waitFor({ state: 'detached' })
  assert.equal(new URL(missing.page.url()).search, '')
  await missing.context.close()

  const plain = await open('/feed', viewport)
  await plain.page.getByRole('heading', { name: 'The latest edition headline' }).first().waitFor()
  assert.equal(await plain.page.getByTestId('edition-missing').count(), 0)
  await plain.context.close()
}
await browser.close()
assert.deepEqual(errors, [])
console.log('feed edition links: linked edition opens, a missing one falls back to the latest, at desktop and phone widths')
