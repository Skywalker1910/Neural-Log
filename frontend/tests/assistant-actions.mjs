import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The assistant applying, navigating, undoing and asking with cards.
 *
 * The chat stream is scripted: each POST to /api/assistant/chat returns the
 * next canned turn, so this checks what the panel does with each event, not
 * what a model would say.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const day = '2026-12-16'
const targets = { calories: 2200, protein_g: 130, carbs_g: 250, fat_g: 70, fibre_g: 30, water_ml: 2500, steps: 8000, sleep_minutes: 480, sources: {}, tdee: null }

const choiceCard = {
  id: 'model-1', source: 'model', mode: 'choice', topic: 'nutrition', eyebrow: 'Nutrition',
  title: 'What was breakfast?', prompt: 'Your recent breakfasts first.', allow_other: true, submit_label: 'Continue',
  options: [{ label: 'Oats', value: 'Oats', detail: '4 times this week' }, { label: 'Eggs on toast', value: 'Eggs on toast', detail: null }],
}
const formCard = {
  id: 'model-2', source: 'model', mode: 'form', topic: 'learning', eyebrow: 'Learning', title: 'Plan details', prompt: '',
  allow_other: false, submit_label: 'Send',
  fields: [
    { id: 'f0', label: 'Hours a week', type: 'slider', required: true, min: 1, max: 20, step: 1, unit: 'h', placeholder: null },
    { id: 'f1', label: 'Confidence', type: 'rating', required: false, min: 1, max: 5, step: null, unit: null, placeholder: null },
  ],
}
const applied = {
  id: 7, type: 'meal', summary: `Breakfast on ${day}: Oats 80 g`, date: day, status: 'applied', undoable: true,
  target: { path: `/nutrition?date=${day}&highlight=food_entries:41`, label: 'Nutrition' },
  entities: [{ table: 'food_entries', id: 41 }],
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}

const turns = [
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: choiceCard }, { type: 'input_card', card: choiceCard }]),
  stream([
    { type: 'done', reply: 'Adding 80 g of oats.', queued: [{ type: 'meal', summary: applied.summary }], budget: {} },
    { type: 'applied', id: 3, actions: [applied], applied: ['Logged 1 item(s)'], failed: null },
  ]),
  stream([
    // Streamed text: a preview that the done event replaces, not a second bubble.
    { type: 'text', delta: 'Ready to ', step: 1 },
    { type: 'text', delta: 'confirm.', step: 1 },
    { type: 'done', reply: 'Ready to confirm.', queued: [], budget: {}, trace_id: 9 },
    { type: 'proposal', id: 4, actions: [{ type: 'delete', summary: `Delete Oats 80 g from breakfast on ${day}` }] },
  ]),
]

const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce' })
const sent = []
let undone = false
const feedback = []
await context.route('**/api/**', async route => {
  const request = route.request()
  const path = new URL(request.url()).pathname
  if (path === '/api/assistant/chat') {
    sent.push(JSON.parse(request.postData() || '{}').message)
    const body = path && (turns.shift() ?? stream([{ type: 'done', reply: 'ok', queued: [], budget: {}, card: formCard }, { type: 'input_card', card: formCard }]))
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body })
    return
  }
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  else if (path === '/api/assistant/proposals/4/discard') body = { success: true }
  else if (path === '/api/assistant/traces/9/feedback') { feedback.push(JSON.parse(request.postData() || '{}').value); body = { success: true } }
  else if (path === '/api/assistant/actions/7/undo') { undone = true; body = { success: true, action: { ...applied, status: 'undone', undoable: false } } }
  else if (path.startsWith('/api/nutrition/')) {
    const entry = {
      id: 41, meal: 'breakfast', grams: 80, position: 1, food_id: 1, name: 'Oats', unit: 'g', via_assistant: true,
      macros: { calories: 300, protein_g: 10, carbs_g: 54, fat_g: 6, fibre_g: 8 },
    }
    body = { date: day, entries: [entry], by_meal: { breakfast: [entry] }, totals: { calories: 300, protein_g: 10, carbs_g: 54, fat_g: 6, fibre_g: 8 }, targets, body_weight_kg: null }
  }
  // Anything unscripted fails the way a section error does, which pages handle.
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

try {
  await page.goto(baseURL + '/settings')
  await page.getByRole('button', { name: 'Open Pulse' }).click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('log breakfast')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()

  // 1. The model's card: options from history, tap sends at once.
  const card = panel.getByRole('region', { name: 'What was breakfast?' })
  await card.waitFor()
  assert.ok(await card.getByText('4 times this week').isVisible())
  assert.ok(await card.getByRole('textbox', { name: 'Something else' }).isVisible())
  await page.screenshot({ path: `${artifacts}/card.png` })
  await card.getByRole('button', { name: /Oats/ }).click()

  // 2. Applied: the page behind follows, the row flashes and carries its mark.
  await page.waitForURL(`**/nutrition?date=${day}&highlight=food_entries:41`)
  assert.equal(sent[1], 'Oats')
  const changes = panel.getByRole('region', { name: 'Changes made' })
  await changes.waitFor()
  assert.ok(await changes.getByRole('link', { name: /Nutrition/ }).isVisible())
  const row = page.locator('[data-entity="food_entries:41"]')
  await row.waitFor()
  await page.waitForFunction(() => document.querySelector('[data-entity="food_entries:41"]')?.classList.contains('entity-flash'))
  assert.equal(await row.getByText('Added by Pulse').count(), 1)
  await page.screenshot({ path: `${artifacts}/applied.png` })

  await changes.getByRole('button', { name: 'Undo' }).click()
  await changes.getByText('Undone').waitFor()
  assert.ok(undone)
  assert.equal(await changes.getByRole('button', { name: 'Undo' }).count(), 0)

  // 3. A deletion waits for a tap.
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('remove the oats')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()
  await panel.getByText('Confirm to delete').waitFor()
  assert.ok(await panel.getByRole('button', { name: 'Delete', exact: true }).isVisible())
  await panel.getByRole('button', { name: 'Keep it' }).click()

  // 3b. The streamed reply lands once, and can be rated against its trace.
  assert.equal(await panel.getByText('Ready to confirm.', { exact: true }).count(), 1)
  const rating = panel.getByRole('group', { name: 'Rate this reply' })
  await rating.getByRole('button', { name: 'Good reply' }).click()
  await rating.locator('[aria-pressed="true"]').waitFor()
  await rating.getByRole('button', { name: 'Good reply' }).click()
  await rating.locator('[aria-pressed="true"]').waitFor({ state: 'detached' })
  assert.deepEqual(feedback, [1, 0])

  // 4. A form card: slider and rating compose one message.
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('plan my study')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()
  const form = panel.getByRole('region', { name: 'Plan details' })
  await form.waitFor()
  await form.getByRole('slider', { name: 'Hours a week' }).fill('6')
  await form.getByRole('radio', { name: '4 of 5' }).click()
  await page.screenshot({ path: `${artifacts}/form.png` })
  await form.getByRole('button', { name: 'Send' }).click()
  await panel.getByText('Hours a week: 6 h; Confidence: 4 out of 5').waitFor()
  assert.equal(sent.at(-1), 'Hours a week: 6 h; Confidence: 4 out of 5')

  assert.deepEqual(errors, [])
  console.log('Assistant cards, apply-and-follow, row highlight, undo, held deletion, streamed reply, reply rating and form card checks passed.')
} finally {
  await browser.close()
}
