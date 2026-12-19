import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Settings → Connected apps: the connector address and its Copy button, the
 * apps connected with what each may do, undoing a change an app made, and
 * disconnecting behind a confirmation. At phone width, with no sideways scroll.
 *
 * /api/connections is a small in-memory fake that behaves like mcp_auth.py, so
 * this checks what the section does with it, not the OAuth server (that is
 * tests/test_mcp.py).
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/connected-apps')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const requests = []

const now = new Date().toISOString().slice(0, 19).replace('T', ' ')
let connections = [
  { id: 7, app: 'Claude', can_write: true, connected_at: now, last_used_at: now },
  { id: 8, app: 'ChatGPT', can_write: false, connected_at: '2026-12-01 10:00:00', last_used_at: null },
]
let changes = [
  { id: 41, type: 'meal', summary: '2026-12-18: breakfast, Rolled oats 60 g', via: 'Claude', status: 'applied', undoable: true, created_at: now },
]

const context = await browser.newContext({
  viewport: { width: 402, height: 874 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce',
  permissions: ['clipboard-read', 'clipboard-write'],
})
await context.route('**/api/**', async route => {
  const request = route.request()
  const path = new URL(request.url()).pathname
  const method = request.method()
  const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

  if (path === '/api/connections' && method === 'GET') {
    return json({ mcp_url: 'https://neurallog.example/mcp', connections, recent_changes: changes })
  }
  if (path.startsWith('/api/connections/') && method === 'DELETE') {
    requests.push(`${method} ${path}`)
    const id = Number(path.split('/')[3])
    connections = connections.filter(item => item.id !== id)
    return json({ success: true })
  }
  if (path === '/api/assistant/actions/41/undo' && method === 'POST') {
    requests.push(`${method} ${path}`)
    changes = changes.map(item => ({ ...item, status: 'undone', undoable: false }))
    return json({ action: changes[0] })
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
  await page.goto(baseURL + '/settings')
  const list = page.getByRole('list', { name: 'Connected apps' })
  await list.waitFor()

  // The address to paste, and Copy puts it on the clipboard.
  assert.equal(await page.getByTestId('mcp-url').innerText(), 'https://neurallog.example/mcp')
  await page.getByRole('button', { name: 'Copy the connector address' }).click()
  await page.getByRole('button', { name: 'Copy the connector address' }).getByText('Copied').waitFor()
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'https://neurallog.example/mcp')

  // Each app with what it may do.
  const rows = await list.getByRole('listitem').allInnerTexts()
  assert.equal(rows.length, 2)
  assert.match(rows[0], /Claude[\s\S]*Reads and logs/)
  assert.match(rows[1], /ChatGPT[\s\S]*Reads only[\s\S]*last used not yet/)
  assert.ok(await fitsPhone())
  await list.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/connected.png` })

  // A change from an app, undone from here.
  const recent = page.getByRole('list', { name: 'Recent changes from apps' })
  assert.match(await recent.innerText(), /Rolled oats 60 g[\s\S]*via Claude/)
  await page.getByRole('button', { name: 'Undo 2026-12-18: breakfast, Rolled oats 60 g' }).click()
  await recent.locator('.line-through').waitFor()
  assert.equal(await page.getByRole('button', { name: /^Undo / }).count(), 0)

  // Disconnecting asks first; Cancel leaves it, Disconnect removes it.
  await page.getByRole('button', { name: 'Disconnect ChatGPT' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByText('Disconnect ChatGPT?').waitFor()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  assert.equal(await list.getByRole('listitem').count(), 2)

  await page.getByRole('button', { name: 'Disconnect ChatGPT' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect' }).click()
  await page.waitForFunction(() => document.querySelectorAll('[aria-label="Connected apps"] li').length === 1)
  assert.deepEqual(requests, ['POST /api/assistant/actions/41/undo', 'DELETE /api/connections/8'])
  assert.ok(await fitsPhone())

  assert.deepEqual(errors, [])
  console.log('Connected apps: address and copy, scopes, undo, disconnect with confirmation and phone width checks passed.')
} finally {
  await browser.close()
}
