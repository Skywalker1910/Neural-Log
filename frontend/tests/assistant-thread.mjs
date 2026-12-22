import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Pulse's chat as one continuous thread.
 *
 * The live conversation is on screen when the panel opens; earlier ones load a
 * page at a time as you scroll up, with a date chip where the day changes, a
 * "New chat" or "Check-in" line between conversations, and a time on every
 * message. New chat keeps what was said above a divider instead of wiping it.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const iso = (daysAgo, hour, minute = 0) => {
  const at = new Date()
  at.setDate(at.getDate() - daysAgo)
  at.setHours(hour, minute, 0, 0)
  return at.toISOString()
}

// Live conversation (id 9): today. Earlier: yesterday's chat (8), a check-in
// three days ago (7), and 70 older messages in a chat (5) a week back.
const live = [
  { id: 500, role: 'user', text: 'two eggs for breakfast', at: iso(0, 8, 5), conversation_id: 9 },
  { id: 501, role: 'assistant', text: 'Adding 2 eggs to breakfast.', at: iso(0, 8, 5), conversation_id: 9 },
]
const older = [
  { id: 420, role: 'assistant', text: 'Logged your run.', at: iso(1, 18, 30), conversation_id: 8, kind: 'general' },
  { id: 419, role: 'user', text: 'ran 5k this evening', at: iso(1, 18, 29), conversation_id: 8, kind: 'general' },
  { id: 300, role: 'assistant', text: 'Sleep saved.', at: iso(3, 7, 2), conversation_id: 7, kind: 'today', subject_date: '2026-12-14' },
  { id: 299, role: 'user', text: 'slept 11 to 6:30', at: iso(3, 7, 1), conversation_id: 7, kind: 'today', subject_date: '2026-12-14' },
  ...Array.from({ length: 70 }, (_, index) => ({
    id: 200 - index, role: index % 2 ? 'assistant' : 'user', text: `Old message ${200 - index}`,
    at: iso(7, 12, 0), conversation_id: 5, kind: 'general',
  })),
]
const threadCalls = []
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')
let photoForm = ''
let applied = null
let kept = false

const context = await browser.newContext({ viewport: { width: 402, height: 874 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' })
await context.route('**/api/**', async route => {
  const request = route.request()
  const url = new URL(request.url())
  const path = url.pathname
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: live, conversation_id: 9 }
  else if (path === '/api/assistant/conversation/reset') body = { success: true }
  else if (path === '/api/assistant/thread') {
    threadCalls.push(url.search)
    const before = Number(url.searchParams.get('before') || Infinity)
    const limit = Number(url.searchParams.get('limit') || 30)
    const rows = older.filter(message => message.id < before)
    const page = rows.slice(0, limit)
    body = { messages: page, next: rows.length > limit ? page.at(-1).id : null }
  } else if (path === '/api/assistant/meal-photo') {
    photoForm = request.postDataBuffer()?.toString('latin1') ?? ''
    await new Promise(done => setTimeout(done, 900))
    body = {
      proposal: { id: 12, actions: [{
        type: 'photo_meal', summary: 'Lunch: Shrimp rice bowl', meal: 'lunch', date: '2026-12-18', as_dish: true, name: 'Shrimp rice bowl',
        items: [{ food_id: 3, name: 'Rice', grams: 180, origin: 'library' }, { food_id: 8, name: 'Shrimp, cooked', grams: 90, origin: 'library' }],
      }] },
      items: [], unmatched: [], dish_name: 'Shrimp rice bowl', meal: 'lunch', date: '2026-12-18',
      reply: 'Here is what I see on your plate. Check the portions, then save.',
    }
  } else if (path === '/api/assistant/proposals/12/apply') {
    applied = request.postDataJSON().actions
    body = { success: true, failed: null, warnings: [], actions: [{
      id: 40, type: 'photo_meal', summary: 'Lunch: Shrimp rice bowl', date: '2026-12-18', status: 'applied', undoable: true,
      target: { path: '/nutrition?date=2026-12-18', label: 'Nutrition' }, entities: [],
      offer: { kind: 'recipe_book', recipe_id: 61, name: 'Shrimp rice bowl' },
    }] }
  } else if (path === '/api/dishes/61/keep') {
    kept = true
    body = { success: true, recipe: { id: 61, name: 'Shrimp rice bowl' } }
  } else if (path === '/api/pulse/notes') body = { notes: [], waiting: 0, unread: 0 }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))
try {
  await page.goto(baseURL + '/settings')
  await page.getByRole('button', { name: 'Open Pulse' }).click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })

  // The live conversation, timed, under a "Today" chip.
  await panel.getByText('Adding 2 eggs to breakfast.').waitFor()
  const liveBubble = panel.getByText('two eggs for breakfast').locator('..')
  assert.match(await liveBubble.locator('time').innerText(), /\d{1,2}:\d{2}/)
  await panel.getByText('Today', { exact: true }).waitFor()

  // The first page of earlier messages fills the space above, without moving
  // the reader off the bottom.
  const history = panel.getByRole('region', { name: 'Earlier messages' })
  await history.getByText('ran 5k this evening').waitFor()
  assert.equal(threadCalls[0], '?limit=30&before=500', 'paging starts just above the live conversation')
  await history.getByText('Yesterday', { exact: true }).waitFor()
  await history.getByRole('separator', { name: /^Check-in for / }).waitFor()
  await panel.getByRole('separator', { name: 'New chat' }).first().waitFor()
  const scroller = panel.locator('.overflow-y-auto').first()
  const atBottom = await scroller.evaluate(box => box.scrollHeight - box.scrollTop - box.clientHeight < 120)
  assert.ok(atBottom, 'opening the panel keeps the newest messages in view')
  await page.screenshot({ path: `${artifacts}/thread.png` })

  // Scrolling to the top reads further back, a page at a time, to the start.
  for (let step = 0; step < 8 && !(await history.getByText('The start of your chats with Pulse').isVisible()); step++) {
    await scroller.evaluate(box => { box.scrollTop = 0 })
    await page.waitForTimeout(400)
  }
  await history.getByText('The start of your chats with Pulse').waitFor()
  await history.getByText('Old message 131').waitFor()
  assert.ok(threadCalls.length >= 3 && threadCalls.slice(1).every(query => /before=\d+/.test(query)), 'later pages carry the cursor')
  const texts = await history.locator('.whitespace-pre-wrap').allInnerTexts()
  assert.equal(new Set(texts).size, texts.length, 'no message appears twice')

  // New chat keeps the finished conversation above a divider.
  await panel.getByRole('button', { name: 'New chat' }).click()
  await history.getByText('two eggs for breakfast').waitFor()
  assert.ok(await panel.getByText('How was your day?').isVisible())

  // A photo is a turn like any other: it shows as theirs at once, "Looking at
  // your plate" sits below it (not above an older card), and the reply follows.
  await panel.locator('input[type="file"]').setInputFiles({ name: 'plate.png', mimeType: 'image/png', buffer: PNG })
  const looking = panel.getByText(/Looking at your plate/)
  await looking.waitFor()
  const photoBubble = panel.getByRole('img', { name: 'Your plate' })
  await photoBubble.waitFor()
  const order = await panel.evaluate((root) => {
    const photo = root.querySelector('img[alt="Your plate"]')
    const status = [...root.querySelectorAll('*')].find(node => node.children.length === 0 && /Looking at your plate/.test(node.textContent || ''))
    return photo && status ? photo.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_FOLLOWING : 0
  })
  assert.ok(order, 'the status comes after the photo it is about')
  await panel.getByText('Here is what I see on your plate. Check the portions, then save.').waitFor()
  assert.match(photoForm, /name="from_chat"\r\n\r\n1/, 'a photo from Pulse joins the conversation')
  await page.screenshot({ path: `${artifacts}/thread-photo.png` })

  // The plate is one dish: logged as one line, then the recipe book is offered.
  const card = panel.getByRole('group', { name: 'Meal from your photo' })
  await card.getByRole('button', { name: 'Log Shrimp rice bowl' }).click()
  await panel.getByText('Add Shrimp rice bowl to your recipe book', { exact: false }).waitFor()
  assert.equal(applied[0].as_dish, true)
  assert.equal(applied[0].items.length, 2)
  await panel.getByRole('button', { name: 'Add to recipe book' }).click()
  await panel.getByText('Shrimp rice bowl is in your recipe book.').waitFor()
  assert.ok(kept)

  assert.deepEqual(errors, [])
  console.log('Pulse thread: photo turns in order, a plate logged as one dish and offered to the recipe book, live chat timed under a day chip, earlier pages on scroll with day and conversation dividers, stays at the bottom on open, no duplicates, New chat keeps history.')
} finally {
  await browser.close()
}
