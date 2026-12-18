import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The recipe flow: ideas stacked one per row, a picked recipe showing its
 * ingredients and method, and saving it to the book without pulling the page
 * away - they are cooking from the card.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const card = (id, title, prompt, options, extra = {}) => ({
  id, source: 'server', mode: 'choice', topic: 'nutrition', eyebrow: 'Recipe ideas', title, prompt,
  allow_other: false, submit_label: 'Continue', options, ...extra,
})
const ideas = card('recipe-options-1-2-3', 'Three high-protein dinners', 'Per serving. Tap one to see the ingredients and method.', [
  { label: 'Chicken burrito bowl', detail: 'Smoky and quick — 25 min · 540 kcal · 46 g protein', value: 'Let\'s make Chicken burrito bowl [[pick_recipe=1]]' },
  { label: 'Paneer tikka wraps', detail: 'Charred and tangy — 30 min · 480 kcal · 32 g protein', value: 'Let\'s make Paneer tikka wraps [[pick_recipe=2]]' },
  { label: 'Lentil and egg shakshuka', detail: 'One pan — 20 min · 410 kcal · 28 g protein', value: 'Let\'s make Lentil and egg shakshuka [[pick_recipe=3]]' },
], { layout: 'list' })
const detail = card('recipe-1', 'Chicken burrito bowl', 'Smoky and quick — 25 min · 540 kcal · 46 g protein per serving', [
  { label: 'Add to my recipe book', detail: 'Then you can log it as a dish', value: 'Add Chicken burrito bowl to my recipe book [[save_recipe=1]]' },
  { label: 'Not now', detail: null, value: 'Not now [[skip_recipe=1]]' },
], {
  sections: [
    { heading: 'Ingredients · 2 servings', items: ['Chicken breast · 300 g', 'Black beans · 200 g', 'Chipotle paste · 15 g (not counted)'], ordered: false },
    { heading: 'Method', items: ['Cook the rice.', 'Grill the chicken.', 'Build the bowls.'], ordered: true },
  ],
})
const saved = {
  id: 9, type: 'recipe', summary: 'Added Chicken burrito bowl to your recipe book', date: null, status: 'applied', undoable: true,
  target: { path: '/nutrition/book', label: 'Recipe book' }, entities: [{ table: 'recipes', id: 4 }],
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}
const turns = [
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: ideas }, { type: 'input_card', card: ideas }]),
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: detail }, { type: 'input_card', card: detail }]),
  stream([
    { type: 'done', reply: 'Adding Chicken burrito bowl to your recipe book. Enjoy cooking!', queued: [{ type: 'recipe', summary: saved.summary }], budget: {}, card: null },
    { type: 'applied', id: 6, actions: [saved], applied: ['Added'], failed: null },
  ]),
]

const context = await browser.newContext({ viewport: { width: 1280, height: 1000 }, reducedMotion: 'reduce' })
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
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('suggest a protein rich dinner')
  await panel.locator('button[type="submit"]').click()

  // 1. Ideas, one per row so the details fit.
  const options = panel.getByRole('region', { name: 'Three high-protein dinners' })
  await options.waitFor()
  const first = await options.getByRole('button', { name: /Chicken burrito bowl/ }).boundingBox()
  const second = await options.getByRole('button', { name: /Paneer tikka wraps/ }).boundingBox()
  assert.ok(second.y > first.y + first.height - 1, 'ideas should stack one per row')
  await page.screenshot({ path: `${artifacts}/recipe-ideas.png` })
  await options.getByRole('button', { name: /Chicken burrito bowl/ }).click()

  // 2. The recipe: ingredients as a list, the method numbered.
  const recipe = panel.getByRole('region', { name: 'Chicken burrito bowl' })
  await recipe.waitFor()
  assert.equal(await recipe.locator('ul li').count(), 3)
  assert.equal(await recipe.locator('ol li').count(), 3)
  assert.ok(await recipe.getByText('Chipotle paste · 15 g (not counted)').isVisible())
  await page.screenshot({ path: `${artifacts}/recipe-detail.png` })

  // 3. Saved to the book, with an Open link; the page stays where it was.
  await recipe.getByRole('button', { name: /Add to my recipe book/ }).click()
  await panel.getByText('Enjoy cooking!', { exact: false }).waitFor()
  assert.equal(sent.at(-1), 'Add Chicken burrito bowl to my recipe book [[save_recipe=1]]')
  const changes = panel.getByRole('region', { name: 'Changes made' })
  await changes.waitFor()
  assert.ok(await changes.getByRole('link', { name: /Recipe book/ }).isVisible())
  assert.ok(new URL(page.url()).pathname.endsWith('/settings'))
  assert.equal(await panel.getByText('[[', { exact: false }).count(), 0)

  assert.deepEqual(errors, [])
  console.log('Recipe flow: stacked ideas, ingredients and method, save without leaving the chat checks passed.')
} finally {
  await browser.close()
}
