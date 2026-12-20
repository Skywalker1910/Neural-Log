import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Settings → Connected apps.
 *
 * Nothing connected: a card each for Claude and ChatGPT with its mark and a
 * Connect button that opens a step-by-step guide (a dialog named "Connect
 * Claude"), stepped through with Next, Back and the step numbers, with the
 * address copied from inside it. Then, connected: the green badge, what each
 * may do, a local program under Other connections, undoing a change an app
 * made, and disconnecting behind a confirmation. At phone width, with no
 * sideways scroll, and once at desktop width.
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
const CONNECTED = [
  { id: 7, app: 'Claude', can_write: true, connected_at: now, last_used_at: now },
  { id: 8, app: 'ChatGPT', can_write: false, connected_at: '2026-12-01 10:00:00', last_used_at: null },
  { id: 9, app: 'Desk script', can_write: false, connected_at: '2026-12-02 10:00:00', last_used_at: null },
  { id: 10, app: 'Claude', can_write: false, connected_at: '2026-12-03 10:00:00', last_used_at: null },
]
let connections = []
const PREFS = {
  enabled: true, brief_enabled: true, wrapup_enabled: false, streak_enabled: true, lunch_enabled: true,
  study_enabled: true, goal_enabled: true, task_enabled: true, brief_time: '07:30', wrapup_time: '21:00',
  quiet_start: '22:00', quiet_end: '07:00', time_zone: 'America/New_York', push_enabled: false,
}
let changes = []

async function newPage(viewport, mobile) {
  const context = await browser.newContext({
    viewport, isMobile: mobile, hasTouch: mobile, reducedMotion: 'reduce',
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
    // Enough for the rest of Settings to draw, for the desktop screenshot.
    else if (path === '/api/profile') body = { profile: { calorie_target: 2200, weight_unit: 'kg' }, targets: { sources: { calories: 'set', protein: 'estimated' } } }
    else if (path === '/api/onboarding') body = { completed: false, step: 3, steps: ['a', 'b', 'c', 'd', 'e'] }
    else if (path === '/api/pulse/preferences') body = { preferences: PREFS, push: { available: false, public_key: null, devices: 0 }, daily_cap: 3 }
    if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
    else await json(body)
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  return page
}

const fitsPhone = page => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)
const apps = page => page.getByRole('list', { name: 'Apps', exact: true })
const card = (page, app) => apps(page).getByRole('listitem', { name: app, exact: true })

try {
  const page = await newPage({ width: 402, height: 874 }, true)
  // Straight to the zone by its address, as Help links to it.
  await page.goto(baseURL + '/settings?zone=apps')
  await page.getByRole('dialog', { name: 'Apps and integrations settings' }).waitFor()

  // 1. Nothing connected: both cards, each with its mark and Connect.
  await card(page, 'Claude').getByText('Not connected').waitFor()
  for (const app of ['Claude', 'ChatGPT']) {
    const tile = card(page, app)
    assert.equal(await tile.getAttribute('data-state'), 'not-connected')
    assert.equal(await tile.locator('svg path').first().count(), 1, `${app} has its mark`)
    assert.ok(await tile.getByRole('button', { name: `Connect ${app}`, exact: true }).isVisible())
  }
  assert.equal(await page.getByRole('list', { name: 'Other connections' }).count(), 0)
  assert.equal(await page.getByTestId('mcp-url').innerText(), 'https://neurallog.example/mcp')
  assert.ok(await fitsPhone(page))
  await card(page, 'Claude').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/not-connected.png` })

  // 2. The Claude guide: a dialog named for the app, one step open at a time.
  await page.getByRole('button', { name: 'Connect Claude', exact: true }).click()
  const guide = page.getByRole('dialog', { name: 'Connect Claude', exact: true })
  await guide.waitFor()
  await guide.getByText('Step 1 of 5').waitFor()
  await guide.getByText('Free plan allows one custom connector').waitFor()
  assert.match(await guide.innerText(), /Settings, then Connectors/)
  assert.ok(await guide.getByRole('button', { name: 'Back' }).isDisabled())
  assert.equal(await guide.locator('[aria-current="step"]').count(), 1)

  await guide.getByRole('button', { name: 'Next' }).click()
  await guide.getByText('Step 2 of 5').waitFor()
  assert.equal(await guide.getByTestId('guide-mcp-url').innerText(), 'https://neurallog.example/mcp')
  await guide.getByRole('button', { name: 'Copy the connector address' }).click()
  await guide.getByRole('button', { name: 'Copy the connector address' }).getByText('Copied').waitFor()
  assert.equal(await page.evaluate(() => navigator.clipboard.readText()), 'https://neurallog.example/mcp')
  assert.ok(await fitsPhone(page))
  await page.screenshot({ path: `${artifacts}/guide-claude.png` })

  // Back, then jump straight to a step by its number.
  await guide.getByRole('button', { name: 'Back' }).click()
  await guide.getByText('Step 1 of 5').waitFor()
  await guide.getByRole('button', { name: /^Step 4:/ }).click()
  await guide.getByText('Step 4 of 5').waitFor()
  await guide.getByText('Untick logging first', { exact: false }).waitFor()
  await guide.getByRole('button', { name: 'Next' }).click()
  await guide.getByText('Step 5 of 5').waitFor()
  assert.match(await guide.getByRole('list', { name: 'Prompts to try' }).innerText(), /What did I log yesterday\?/)
  assert.equal(await guide.getByRole('button', { name: 'Next' }).count(), 0)
  await guide.getByRole('button', { name: 'Done' }).click()
  await guide.waitFor({ state: 'detached' })

  // 3. The ChatGPT guide starts at step one and is honest about who can add it.
  await page.getByRole('button', { name: 'Connect ChatGPT', exact: true }).click()
  const gpt = page.getByRole('dialog', { name: 'Connect ChatGPT', exact: true })
  await gpt.getByText('Step 1 of 4').waitFor()
  assert.match(await gpt.innerText(), /Individual Plus and Pro accounts cannot add one/)
  await gpt.getByRole('button', { name: 'Next' }).click()
  assert.match(await gpt.innerText(), /OAuth/)
  await gpt.getByTestId('guide-mcp-url').waitFor()
  await page.keyboard.press('Escape')
  await gpt.waitFor({ state: 'detached' })

  // 4. Connected (as if finished in the other window): badge, scope, times.
  connections = CONNECTED.map(item => ({ ...item }))
  changes = [
    { id: 41, type: 'meal', summary: '2026-12-18: breakfast, Rolled oats 60 g', via: 'Claude', status: 'applied', undoable: true, created_at: now },
  ]
  await page.reload()
  await card(page, 'Claude').getByText('Connected', { exact: true }).waitFor()
  assert.equal(await card(page, 'Claude').getAttribute('data-state'), 'connected')
  assert.match(await card(page, 'Claude').innerText(), /Reads and logs[\s\S]*Connected just now/)
  assert.match(await card(page, 'ChatGPT').innerText(), /Reads only[\s\S]*last used not yet/)
  assert.equal(await page.getByRole('button', { name: 'Connect Claude', exact: true }).count(), 0)
  // A second sign-in from the same app gets its own Disconnect.
  assert.equal(await card(page, 'Claude').getByRole('list', { name: 'Claude connections' }).getByRole('listitem').count(), 2)
  assert.ok(await card(page, 'Claude').getByRole('button', { name: 'Disconnect Claude (2)' }).isVisible())
  const other = page.getByRole('list', { name: 'Other connections' })
  assert.match(await other.innerText(), /Desk script[\s\S]*Reads only/)
  assert.ok(await fitsPhone(page))
  await card(page, 'Claude').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${artifacts}/connected.png` })

  // The guide is still there once connected.
  await card(page, 'Claude').getByRole('button', { name: 'How to connect Claude' }).click()
  await page.getByRole('dialog', { name: 'Connect Claude', exact: true }).getByRole('button', { name: 'Close dialog' }).click()

  // 5. A change from an app, undone from here.
  const recent = page.getByRole('list', { name: 'Recent changes from apps' })
  assert.match(await recent.innerText(), /Rolled oats 60 g[\s\S]*via Claude/)
  await page.getByRole('button', { name: 'Undo 2026-12-18: breakfast, Rolled oats 60 g' }).click()
  await recent.locator('.line-through').waitFor()
  assert.equal(await page.getByRole('button', { name: /^Undo / }).count(), 0)

  // 6. Disconnecting asks first; Cancel leaves it, Disconnect removes it.
  await page.getByRole('button', { name: 'Disconnect ChatGPT' }).click()
  // The confirmation is the innermost dialog, inside the zone's own.
  const dialog = page.getByRole('dialog').last()
  await dialog.getByText('Disconnect ChatGPT?').waitFor()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  assert.equal(await card(page, 'ChatGPT').getAttribute('data-state'), 'connected')

  await page.getByRole('button', { name: 'Disconnect ChatGPT' }).click()
  await page.getByRole('dialog').last().getByRole('button', { name: 'Disconnect' }).click()
  await card(page, 'ChatGPT').getByRole('button', { name: 'Connect ChatGPT', exact: true }).waitFor()
  assert.equal(await card(page, 'ChatGPT').getAttribute('data-state'), 'not-connected')

  await page.getByRole('button', { name: 'Disconnect Desk script' }).click()
  await page.getByRole('dialog').last().getByRole('button', { name: 'Disconnect' }).click()
  await other.waitFor({ state: 'detached' })
  assert.deepEqual(requests, [
    'POST /api/assistant/actions/41/undo', 'DELETE /api/connections/8', 'DELETE /api/connections/9',
  ])
  assert.ok(await fitsPhone(page))
  await page.context().close()

  // 7. Desktop: Settings is six equal tiles, three to a row; the Apps tile
  // says where each app stands; opening it shows the cards side by side.
  const desk = await newPage({ width: 1280, height: 900 }, false)
  await desk.goto(baseURL + '/settings')
  const appsTile = desk.getByRole('button', { name: 'Apps and integrations: open settings' })
  await appsTile.getByText('Reads and logs').waitFor()
  // ChatGPT was disconnected above.
  assert.match(await appsTile.innerText(), /Claude\s+Reads and logs[\s\S]*ChatGPT\s+Not connected[\s\S]*1 from apps/)
  const tiles = desk.locator('[data-zone]')
  assert.equal(await tiles.count(), 6)
  const boxes = await Promise.all([0, 1, 2, 3, 4, 5].map(i => tiles.nth(i).boundingBox()))
  assert.ok(boxes.every(b => Math.abs(b.width - boxes[0].width) < 2 && Math.abs(b.height - boxes[0].height) < 2), 'tiles are the same size')
  assert.ok(Math.abs(boxes[0].y - boxes[2].y) < 2 && boxes[3].y > boxes[0].y + boxes[0].height, 'three tiles to a row')
  assert.ok(await desk.getByRole('link', { name: /Finish setting up/ }).isVisible())
  await desk.screenshot({ path: `${artifacts}/desktop.png`, fullPage: true })

  await appsTile.click()
  const appsZone = desk.getByRole('dialog', { name: 'Apps and integrations settings' })
  await card(desk, 'Claude').getByText('Connected', { exact: true }).waitFor()
  const [a, b] = await Promise.all(['Claude', 'ChatGPT'].map(app => card(desk, app).boundingBox()))
  assert.ok(Math.abs(a.y - b.y) < 2 && b.x > a.x, 'the two app cards sit side by side')
  await appsZone.getByText('Connecting, disconnecting and Undo happen straight away.').waitFor()
  await desk.screenshot({ path: `${artifacts}/desktop-apps-zone.png` })
  await appsZone.getByRole('button', { name: 'Done' }).click()
  await appsZone.waitFor({ state: 'detached' })
  assert.ok(!desk.url().includes('zone='))

  // Your data holds the spreadsheet export.
  await desk.getByRole('button', { name: 'Your data: open settings' }).click()
  await desk.getByRole('dialog', { name: 'Your data settings' }).getByRole('link', { name: /Export everything to Excel/ }).waitFor()

  assert.deepEqual(errors, [])
  console.log('Connected apps: the zone by address, not-connected cards with marks, Claude and ChatGPT guides (next, back, jump, copy, done, escape), connected state, other connections, undo, disconnect with confirmation, phone, and six equal Settings tiles on desktop checks passed.')
} finally {
  await browser.close()
}
