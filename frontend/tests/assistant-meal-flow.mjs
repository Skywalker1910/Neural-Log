import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The meal flow: a starter sends at once, the meal picker groups recent and
 * usual choices, a tap sends the hidden tag without showing it, and a turn
 * that ends on the next card does not pull the page away. Then the sleep form
 * arrives prefilled and sends its own tag.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const day = '2026-12-16'

const pick = (meal, title, options) => ({
  id: `meal-${meal}-${day}`, source: 'server', mode: 'choice', topic: 'nutrition', eyebrow: 'Nutrition',
  title, prompt: 'Tap what you had.', allow_other: true, submit_label: 'Continue', options,
})
const oatsValue = `Breakfast: Oats 60 g, Banana 120 g [[meal=breakfast date=${day} items=5:60,9:120]]`
const breakfast = pick('breakfast', 'What was breakfast?', [
  { label: 'Oats, Banana', value: oatsValue, detail: 'Yesterday · 330 kcal', group: 'Recent' },
  { label: 'Eggs', value: `Breakfast: Eggs 100 g [[meal=breakfast date=${day} items=7:100]]`, detail: 'Monday', group: 'Recent' },
  { label: 'Greek yogurt', value: `Breakfast: Greek yogurt 170 g [[meal=breakfast date=${day} items=8:170]]`, detail: '9 times', group: 'Your usual' },
  { label: 'Skip for now', value: `I have nothing to log for breakfast [[skip meal=breakfast date=${day}]]`, detail: null, group: null },
])
const lunch = pick('lunch', 'What was lunch?', [
  { label: 'Skip for now', value: `I have nothing to log for lunch [[skip meal=lunch date=${day}]]`, detail: null, group: null },
])
const sleep = {
  id: `sleep-${day}`, source: 'server', mode: 'form', topic: 'sleep', eyebrow: 'Recovery', title: 'How did you sleep?',
  prompt: 'Prefilled with your usual times.', allow_other: false, submit_label: 'Log sleep',
  message_suffix: `[[sleep date=${day}]]`,
  fields: [
    { id: 'bedtime', label: 'Bedtime', type: 'time', required: true, value: '23:15' },
    { id: 'wake_time', label: 'Wake time', type: 'time', required: true, value: '07:00' },
    { id: 'quality', label: 'Quality', type: 'rating', required: false, value: null },
  ],
}
const applied = {
  id: 8, type: 'meal', summary: `Breakfast on ${day}: Oats 60 g, Banana 120 g`, date: day, status: 'applied', undoable: true,
  target: { path: `/nutrition?date=${day}&highlight=food_entries:51,food_entries:52`, label: 'Nutrition' },
  entities: [{ table: 'food_entries', id: 51 }, { table: 'food_entries', id: 52 }],
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}

const turns = [
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: breakfast }, { type: 'input_card', card: breakfast }]),
  stream([
    { type: 'done', reply: '', queued: [{ type: 'meal', summary: applied.summary }], budget: {}, card: lunch },
    { type: 'applied', id: 5, actions: [applied], applied: ['Logged 2 item(s)'], failed: null },
    { type: 'input_card', card: lunch },
  ]),
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: sleep }, { type: 'input_card', card: sleep }]),
  stream([{ type: 'done', reply: 'Adding 7 h 45 m of sleep.', queued: [], budget: {} }]),
]

const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' })
const sent = []
await context.route('**/api/**', async route => {
  const path = new URL(route.request().url()).pathname
  if (path === '/api/assistant/chat') {
    sent.push(JSON.parse(route.request().postData() || '{}').message)
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: turns.shift() ?? stream([{ type: 'done', reply: 'ok', queued: [], budget: {} }]) })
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

  // 1. A starter sends at once; nothing is left in the composer.
  await panel.getByRole('button', { name: /Log today’s meals/ }).click()
  const card = panel.getByRole('region', { name: 'What was breakfast?' })
  await card.waitFor()
  assert.equal(sent[0], 'Help me log today’s meals.')
  assert.equal(await panel.getByRole('textbox', { name: 'Message Pulse' }).inputValue(), '')

  // 2. Grouped: recent first, then their usual.
  assert.ok(await card.getByText('Recent', { exact: true }).isVisible())
  assert.ok(await card.getByText('Your usual', { exact: true }).isVisible())
  await page.screenshot({ path: `${artifacts}/meal-picker.png` })

  // 3. A tap sends the tag; the bubble shows only the words.
  await card.getByRole('button', { name: /Oats, Banana/ }).click()
  await panel.getByRole('region', { name: 'What was lunch?' }).waitFor()
  assert.equal(sent[1], oatsValue)
  await panel.getByText('Breakfast: Oats 60 g, Banana 120 g', { exact: true }).waitFor()
  assert.equal(await panel.getByText('[[', { exact: false }).count(), 0)

  // 4. Mid-flow: an Open link, and the page stays put.
  const changes = panel.getByRole('region', { name: 'Changes made' })
  await changes.waitFor()
  assert.ok(await changes.getByRole('link', { name: /Nutrition/ }).isVisible())
  assert.ok(new URL(page.url()).pathname.endsWith('/settings'))

  // 5. The sleep form arrives prefilled and sends its tag.
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('log my sleep')
  // The composer's own button: the lunch card's "Send" is still on screen.
  await panel.locator('button[type="submit"]').click()
  const form = panel.getByRole('region', { name: 'How did you sleep?' })
  await form.waitFor()
  assert.equal(await form.locator('input[type="time"]').first().inputValue(), '23:15')
  await form.getByRole('radio', { name: '4 of 5' }).click()
  await page.screenshot({ path: `${artifacts}/sleep-card.png` })
  await form.getByRole('button', { name: 'Log sleep' }).click()
  await panel.getByText('Adding 7 h 45 m of sleep.').waitFor()
  assert.equal(sent.at(-1), `Bedtime: 23:15; Wake time: 07:00; Quality: 4 out of 5 [[sleep date=${day}]]`)

  assert.deepEqual(errors, [])
  console.log('Meal flow: instant starter, grouped picker, hidden tag, stay-put mid-flow and prefilled sleep form checks passed.')
} finally {
  await browser.close()
}
