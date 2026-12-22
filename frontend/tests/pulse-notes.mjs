import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Pulse notes on a phone (402 px): the launcher's dot, the inbox at the top of
 * the panel (read on open, an action that starts a chat, dismiss), a tapped
 * push notification opening Pulse, and the Settings zones - all with no
 * sideways scroll. Pulse notes no longer has its own zone picker: it points at
 * the account time zone, whose card (TimeZoneSettings) is checked too when
 * Settings shows it.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/pulse-notes')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

let notes = [
  { id: 5, kind: 'task', local_date: '2026-12-17', title: '2 tasks due today', body: 'File taxes, Call mum.',
    action: { label: 'See tasks', message: 'Show my tasks for today.' }, source: 'rule', created_at: '2026-12-17 14:00:00', read: false },
  { id: 4, kind: 'brief', local_date: '2026-12-17', title: 'Your Thursday',
    body: 'You slept 7 h 20 min. Two tasks are due today; start with the taxes while you are fresh, then take a short walk after lunch.',
    action: { label: 'Plan my day', message: 'What should I focus on today?' }, source: 'model', created_at: '2026-12-17 12:30:00', read: false },
]
let unread = 2
// More live notes than the panel shows: the server sends the top few and counts the rest.
let waiting = 1
let prefs = {
  enabled: true, brief_enabled: true, wrapup_enabled: false, streak_enabled: true, lunch_enabled: true,
  study_enabled: true, goal_enabled: true, task_enabled: true, brief_time: '07:30', wrapup_time: '21:00',
  quiet_start: '22:00', quiet_end: '07:00', time_zone: 'America/New_York', push_enabled: false,
}
let account = { time_zone: 'America/New_York', chosen: false, default: 'America/New_York', today: '2026-12-17' }
const calls = { readAll: 0, dismissed: [], puts: [], zonePuts: [] }
const sent = []

// A device in Kolkata, so the time zone card has a different zone to offer.
const context = await browser.newContext({ viewport: { width: 402, height: 874 }, reducedMotion: 'reduce', isMobile: true, hasTouch: true, timezoneId: 'Asia/Kolkata' })
await context.route('**/api/**', async route => {
  const request = route.request()
  const path = new URL(request.url()).pathname
  if (path === '/api/assistant/chat') {
    sent.push(JSON.parse(request.postData() || '{}').message)
    await route.fulfill({ status: 200, contentType: 'text/event-stream',
      body: `data: ${JSON.stringify({ type: 'done', reply: 'File taxes and Call mum are due today.', queued: [], budget: {} })}\n\ndata: {"type":"end"}\n\n` })
    return
  }
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {}, pulse_unread: unread }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  else if (path === '/api/pulse/notes') body = { notes, waiting, unread }
  else if (path === '/api/pulse/notes/read-all') { calls.readAll += 1; unread = 0; notes = notes.map(n => ({ ...n, read: true })); body = { success: true, unread: 0 } }
  else if (/^\/api\/pulse\/notes\/\d+\/dismiss$/.test(path)) {
    const id = Number(path.split('/')[4])
    calls.dismissed.push(id)
    notes = notes.filter(n => n.id !== id)
    waiting = Math.max(0, waiting - 1)
    body = { success: true, unread }
  }
  else if (path === '/api/pulse/preferences' && request.method() === 'PUT') {
    const changes = JSON.parse(request.postData())
    calls.puts.push(changes)
    prefs = { ...prefs, ...changes }
    body = { preferences: prefs, push: { available: false, public_key: null, devices: 0 }, daily_cap: 3 }
  }
  else if (path === '/api/account/time-zone' && request.method() === 'PUT') {
    const { time_zone } = JSON.parse(request.postData())
    calls.zonePuts.push(time_zone)
    account = { ...account, time_zone, chosen: true }
    prefs = { ...prefs, time_zone }
    body = account
  }
  else if (path === '/api/account/time-zone') body = account
  else if (path === '/api/pulse/preferences') body = { preferences: prefs, push: { available: false, public_key: null, devices: 0 }, daily_cap: 3 }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

async function noSidewaysScroll(where) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  assert.ok(overflow <= 0, `${where}: the page scrolls sideways by ${overflow}px`)
}

try {
  // 1. The launcher says there is something new.
  await page.goto(baseURL + '/settings')
  const launcher = page.getByRole('button', { name: 'Open Pulse, 2 new notes' })
  await launcher.waitFor()

  // 2. Opening Pulse shows the notes and counts as reading them.
  await launcher.click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })
  const inbox = panel.getByRole('region', { name: 'Notes from Pulse' })
  await inbox.getByText('2 tasks due today').waitFor()
  await inbox.getByText('Your Thursday').waitFor()
  assert.equal(await inbox.getByTestId('pulse-notes-waiting').innerText(), '1 more after these')
  for (let i = 0; i < 20 && calls.readAll === 0; i += 1) await page.waitForTimeout(50)
  assert.equal(calls.readAll, 1)
  await page.screenshot({ path: `${artifacts}/inbox.png` })
  await noSidewaysScroll('the panel with notes')

  // 3. A note's action starts a chat with its message, and the note goes.
  await inbox.getByRole('button', { name: 'See tasks' }).click()
  await panel.getByText('File taxes and Call mum are due today.').waitFor()
  assert.deepEqual(sent, ['Show my tasks for today.'])
  assert.deepEqual(calls.dismissed, [5])
  await inbox.getByTestId('pulse-notes-waiting').waitFor({ state: 'detached' })

  // 4. Dismissing the other leaves an empty inbox, which is not drawn at all.
  await inbox.getByRole('button', { name: 'Dismiss: Your Thursday' }).click()
  await inbox.waitFor({ state: 'detached' })
  assert.deepEqual(calls.dismissed, [5, 4])
  await panel.getByRole('button', { name: 'Close Pulse' }).click()
  await page.getByRole('button', { name: 'Open Pulse', exact: true }).waitFor()

  // 5. Settings: the Pulse zone. Edits are drafts until "Save and close", then
  // go out as one write; push's state is honest; the zone points to the account
  // time zone rather than having a picker.
  const pulseTile = page.getByRole('button', { name: 'Pulse: open settings' })
  await pulseTile.getByText('On · 6 of 7 kinds').waitFor()
  await pulseTile.click()
  let zone = page.getByRole('dialog', { name: 'Pulse settings' })
  const section = zone.locator('section').filter({ has: page.getByRole('heading', { name: 'Pulse notes' }) })
  await section.getByText('Let Pulse leave notes').waitFor()
  const lunch = section.getByRole('checkbox', { name: /Lunch reminder/ })
  await lunch.click()
  assert.equal(await lunch.isChecked(), false)
  await section.getByLabel('Morning brief time').fill('06:45')
  await zone.getByText('Unsaved changes in 1 section.').waitFor()
  assert.deepEqual(calls.puts, [], 'nothing is saved before Save and close')
  // Cancel asks first; keep editing.
  await zone.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('dialog', { name: 'Discard your changes?' }).getByRole('button', { name: 'Keep editing' }).click()
  await zone.getByRole('button', { name: 'Save and close' }).click()
  await zone.waitFor({ state: 'detached' })
  assert.deepEqual(calls.puts, [{ lunch_enabled: false, brief_time: '06:45' }])
  await pulseTile.getByText('On · 5 of 7 kinds').waitFor()

  await pulseTile.click()
  zone = page.getByRole('dialog', { name: 'Pulse settings' })
  await zone.getByText('Phone notifications are not set up on this server yet').waitFor()
  await zone.getByText('Times are in your account time zone, America / New York.').waitFor()
  assert.equal(await zone.getByRole('combobox').count(), 0)
  await zone.getByText('No unsaved changes.').waitFor()
  await page.screenshot({ path: `${artifacts}/settings-pulse-zone.png` })
  await noSidewaysScroll('the Pulse zone')
  await zone.getByRole('button', { name: 'Done' }).click()
  await zone.waitFor({ state: 'detached' })

  // The account time zone, in Account and security: a draft too.
  const accountTile = page.getByRole('button', { name: 'Account and security: open settings' })
  await accountTile.click()
  zone = page.getByRole('dialog', { name: 'Account and security settings' })
  const zoneCard = zone.locator('section').filter({ has: page.getByRole('heading', { name: 'Time zone', exact: true }) })
  await zoneCard.getByText('Sunday at 8:00 AM').waitFor()
  await zoneCard.getByText('This device is set to Asia / Kolkata.').waitFor()
  await zoneCard.getByLabel('Change time zone').fill('london')
  await zoneCard.getByRole('combobox', { name: 'Time zone' }).selectOption('Europe/London')
  await zoneCard.getByText('Saves when you press Save and close.', { exact: false }).waitFor()
  // Escape with a change pending asks; discarding sends nothing.
  await page.keyboard.press('Escape')
  await page.getByRole('dialog', { name: 'Discard your changes?' }).getByRole('button', { name: 'Discard' }).click()
  await zone.waitFor({ state: 'detached' })
  assert.deepEqual(calls.zonePuts, [])

  await accountTile.click()
  zone = page.getByRole('dialog', { name: 'Account and security settings' })
  await zoneCard.getByLabel('Change time zone').fill('london')
  await zoneCard.getByRole('combobox', { name: 'Time zone' }).selectOption('Europe/London')
  await zone.getByRole('button', { name: 'Save and close' }).click()
  await zone.waitFor({ state: 'detached' })
  assert.deepEqual(calls.zonePuts, ['Europe/London'])
  await accountTile.getByText('Europe / London').waitFor()

  await accountTile.click()
  zone = page.getByRole('dialog', { name: 'Account and security settings' })
  await zoneCard.getByRole('button', { name: 'Use this device’s time zone' }).click()
  await zoneCard.getByText('This device is set to').waitFor({ state: 'detached' })
  await page.screenshot({ path: `${artifacts}/time-zone.png` })
  await noSidewaysScroll('the account zone')
  await zone.getByRole('button', { name: 'Save and close' }).click()
  await zone.waitFor({ state: 'detached' })
  assert.deepEqual(calls.zonePuts, ['Europe/London', 'Asia/Kolkata'])

  await pulseTile.click()
  zone = page.getByRole('dialog', { name: 'Pulse settings' })
  await zone.getByText('Times are in your account time zone, Asia / Kolkata.').waitFor()
  await zone.getByRole('button', { name: 'Close' }).click()
  await zone.waitFor({ state: 'detached' })
  await page.screenshot({ path: `${artifacts}/settings.png`, fullPage: true })
  await noSidewaysScroll('Settings')

  // 6. A tapped notification opens the app with Pulse already open.
  notes = [{ ...notes[0] ?? {}, id: 9, kind: 'streak', title: 'Your 4-day streak ends at midnight',
    body: 'Nothing is logged for today yet.', action: { label: 'Check in now', mode: 'today' }, read: false }]
  unread = 1
  await page.goto(baseURL + '/settings?pulse_note=9')
  await page.getByRole('dialog', { name: 'Pulse' }).getByText('Your 4-day streak ends at midnight').waitFor()
  assert.ok(!page.url().includes('pulse_note'))
  // Its action opens the check-in, not a free chat.
  await page.getByRole('button', { name: 'Check in now' }).click()
  await page.getByRole('dialog', { name: 'Pulse' }).getByText('Daily check-in').waitFor()

  assert.deepEqual(errors, [])
  console.log('Pulse notes: launcher dot, inbox read on open, action starts a chat, dismiss, notification tap, settings at 402 px with no sideways scroll checks passed.')
} finally {
  await browser.close()
}
