import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * "What Pulse remembers": reached from Settings, suggestions kept and
 * dismissed, a memory edited, pinned and deleted, everything forgotten behind a
 * confirmation, and all of it at phone width with no sideways scroll.
 *
 * /api/memories is a small in-memory fake that behaves like the endpoints, so
 * this checks what the page does with them, not the server.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/memory')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const stamp = '2026-12-17 09:00:00'
let nextId = 10
let memories = [
  { id: 1, kind: 'fact', text: 'Vegetarian; eats eggs but not fish.', source: 'said', evidence: null, confidence: null, status: 'confirmed', pinned: false },
  { id: 2, kind: 'routine', text: 'Trains before work, around 6am, on most weekdays of the week.', source: 'manual', evidence: null, confidence: null, status: 'confirmed', pinned: false },
  { id: 3, kind: 'routine', text: 'Usually has Rolled oats for breakfast on weekdays.', source: 'inferred', evidence: 'Logged at breakfast on 5 of the last 7 weekdays: 2026-12-11, 2026-12-12, 2026-12-15, 2026-12-16, 2026-12-17.', confidence: 0.71, status: 'suggested', pinned: false },
  { id: 4, kind: 'dislike', text: 'Dislikes running on a treadmill.', source: 'inferred', evidence: '"I really hate the treadmill"', confidence: 0.6, status: 'suggested', pinned: false },
].map(item => ({ ...item, created_at: stamp, updated_at: stamp, last_used_at: null }))
const requests = []

const context = await browser.newContext({ viewport: { width: 402, height: 874 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' })
await context.route('**/api/**', async route => {
  const request = route.request()
  const url = new URL(request.url())
  const path = url.pathname
  const method = request.method()
  const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

  if (path.startsWith('/api/memories')) {
    const body = JSON.parse(request.postData() || '{}')
    requests.push(`${method} ${path}`)
    const id = Number(path.split('/')[3])
    if (path === '/api/memories' && method === 'GET') return json({ memories, kinds: [] })
    if (path === '/api/memories' && method === 'POST') {
      const item = { id: nextId++, kind: body.kind, text: body.text, source: 'manual', evidence: null, confidence: null, status: 'confirmed', pinned: false, created_at: stamp, updated_at: stamp, last_used_at: null }
      memories = [...memories, item]
      return json(item, 201)
    }
    if (path === '/api/memories/forget-all') {
      assert.equal(body.confirm, true)
      const forgotten = memories.length
      memories = []
      return json({ success: true, forgotten })
    }
    if (method === 'PUT') {
      memories = memories
        .map(item => (item.id === id ? { ...item, ...body } : item))
        .filter(item => item.status !== 'dismissed')
      return json(memories.find(item => item.id === id) ?? {})
    }
    if (method === 'DELETE') {
      memories = memories.filter(item => item.id !== id)
      return json({ success: true })
    }
  }

  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false, leaderboard_opt_out: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await json(body)
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))
const fitsPhone = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)

try {
  // Reached from Settings: the Pulse zone, then one line.
  await page.goto(baseURL + '/settings')
  await page.getByRole('button', { name: 'Pulse: open settings' }).click()
  await page.getByRole('dialog', { name: 'Pulse settings' }).getByRole('link', { name: 'What Pulse remembers' }).click()
  await page.waitForURL('**/settings/memory')
  await page.getByRole('heading', { name: 'What Pulse remembers' }).waitFor()

  // Suggestions first, with their evidence; grouped kinds below.
  await page.getByText('Suggested by Pulse').waitFor()
  assert.ok(await page.getByText('Logged at breakfast on 5 of the last 7 weekdays', { exact: false }).isVisible())
  assert.ok(await page.getByRole('heading', { name: 'About you' }).isVisible())
  assert.ok(await page.getByRole('heading', { name: 'Routines' }).isVisible())
  assert.ok(await fitsPhone(), 'memory page fits a 402px phone')
  await page.screenshot({ path: `${artifacts}/phone.png`, fullPage: true })

  await page.getByRole('button', { name: 'Keep: Usually has Rolled oats for breakfast on weekdays.' }).click()
  await page.getByRole('button', { name: 'Dismiss: Dislikes running on a treadmill.' }).click()
  await page.getByText('Suggested by Pulse').waitFor({ state: 'detached' })
  assert.ok(await page.getByText('Usually has Rolled oats for breakfast on weekdays.').isVisible())
  assert.equal(await page.getByText('Dislikes running on a treadmill.').count(), 0)

  // Pin, edit with the pencil, delete with the bin.
  await page.getByRole('button', { name: 'Pin: Vegetarian; eats eggs but not fish.' }).click()
  await page.getByText('Pinned').waitFor()

  await page.getByRole('button', { name: 'Edit: Trains before work, around 6am, on most weekdays of the week.' }).click()
  const dialog = page.getByRole('dialog', { name: 'Edit memory' })
  await dialog.waitFor()
  assert.ok(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth + 1))
  await dialog.getByRole('textbox', { name: 'Memory' }).fill('Trains before work.')
  await dialog.getByRole('button', { name: 'Save' }).click()
  await page.getByText('Trains before work.', { exact: true }).waitFor()

  await page.getByRole('button', { name: 'Delete: Trains before work.' }).click()
  await page.getByText('Trains before work.', { exact: true }).waitFor({ state: 'detached' })

  // Add one by hand.
  await page.getByRole('textbox', { name: 'Memory' }).fill('Allergic to peanuts.')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await page.getByText('Allergic to peanuts.').waitFor()
  assert.ok(await page.getByText('Added by you').first().isVisible())
  assert.ok(await fitsPhone())

  // Forget everything needs a confirmation, and Cancel keeps everything.
  await page.getByRole('button', { name: 'Forget everything' }).click()
  const confirm = page.getByRole('dialog', { name: 'Forget everything?' })
  await confirm.waitFor()
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  assert.ok(await page.getByText('Allergic to peanuts.').isVisible())
  assert.ok(!requests.includes('POST /api/memories/forget-all'))

  await page.getByRole('button', { name: 'Forget everything' }).click()
  await page.getByRole('dialog', { name: 'Forget everything?' }).getByRole('button', { name: 'Forget everything' }).click()
  await page.getByText('Nothing remembered yet').waitFor()
  assert.ok(requests.includes('POST /api/memories/forget-all'))
  assert.equal(await page.getByRole('button', { name: 'Forget everything' }).count(), 0)
  assert.ok(await fitsPhone())
  await page.screenshot({ path: `${artifacts}/empty.png`, fullPage: true })

  assert.deepEqual(errors, [])
  console.log('Memory page: settings link, suggestions, pin, edit, delete, add, forget everything and phone width checks passed.')
} finally {
  await browser.close()
}
