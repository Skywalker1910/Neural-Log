import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Planning with Pulse: the "Set a goal" starter, the goal's category and form,
 * the proposed goal with milestones and first steps, ticking several tasks off
 * at once, and the targets form prefilled with today's numbers.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const field = (id, label, type, value = null, extra = {}) => ({
  id, label, type, value, required: false, placeholder: null, min: null, max: null, step: null, unit: null, ...extra,
})
const category = {
  id: 'goal-category', source: 'server', mode: 'choice', topic: 'goals', eyebrow: 'New goal',
  title: 'What is the goal about?', prompt: '', allow_other: false, submit_label: 'Continue',
  options: [
    { label: 'Fitness', detail: 'Strength, running, body weight', value: 'Fitness [[goal category=fitness]]' },
    { label: 'Learning', detail: null, value: 'Learning [[goal category=learning]]' },
  ],
}
const details = {
  id: 'goal-details', source: 'server', mode: 'form', topic: 'goals', eyebrow: 'New goal', title: 'Describe the goal',
  prompt: 'Give it a number if it has one.', allow_other: false, submit_label: 'Plan it',
  fields: [
    field('title', 'Goal', 'text', null, { required: true }),
    field('metric', 'Measured in', 'text'),
    field('target', 'Target', 'number'),
    field('by', 'By', 'date', '2027-03-10', { required: true }),
  ],
  message_suffix: '[[goal category=fitness details=1]]',
}
const proposed = {
  id: 'goal-4', source: 'server', mode: 'choice', topic: 'goals', eyebrow: 'New goal', title: 'Run a half marathon',
  prompt: '5 → 21.1 km · by Mar 10', allow_other: true, other_placeholder: 'Change something, e.g. "fewer milestones"',
  submit_label: 'Continue', layout: 'list',
  options: [{ label: 'Save this goal', detail: 'Adds it to Goals, with its milestones and tasks', value: 'Save the goal Run a half marathon [[save_goal=4]]' }],
  sections: [
    { heading: 'Milestones', items: ['Run 10 km', 'Run 15 km', 'Race day · by Mar 10'], ordered: true },
    { heading: 'First steps, added to your tasks', items: ['Buy running shoes'], ordered: false },
  ],
}
const tasks = {
  id: 'tasks-done', source: 'server', mode: 'multi', topic: 'goals', eyebrow: 'Tasks', title: 'What did you get done?',
  prompt: 'Tick everything you finished.', allow_other: false, submit_label: 'Mark done', layout: 'list',
  options: [
    { label: 'Call the dentist', detail: 'Overdue', value: 'Call the dentist [[task_done=1]]' },
    { label: 'Renew passport', detail: null, value: 'Renew passport [[task_done=2]]' },
    { label: 'Buy milk', detail: 'Due today', value: 'Buy milk [[task_done=3]]' },
  ],
}
const targets = {
  id: 'targets', source: 'server', mode: 'form', topic: 'goals', eyebrow: 'Targets', title: 'Your daily targets',
  prompt: 'Change any you like.', allow_other: false, submit_label: 'Save targets',
  fields: [
    field('calories', 'Calories', 'number', '2200', { unit: 'kcal' }),
    field('water', 'Water', 'number', '2500', { unit: 'ml' }),
    field('sleep', 'Sleep', 'number', '8', { unit: 'h', step: 0.5 }),
  ],
  message_suffix: '[[targets set=1]]',
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}
const withCard = card => stream([{ type: 'done', reply: '', queued: [], budget: {}, card }, { type: 'input_card', card }])
const said = reply => stream([{ type: 'done', reply, queued: [], budget: {} }])
const turns = [
  withCard(category), withCard(details), withCard(proposed), said('Saving Run a half marathon.'),
  withCard(tasks), said('Nice. Ticked off: Call the dentist, Buy milk.'),
  withCard(targets), said('Updated: water 3,000 ml.'),
]

const context = await browser.newContext({ viewport: { width: 1280, height: 1000 }, reducedMotion: 'reduce' })
const sent = []
await context.route('**/api/**', async route => {
  const request = route.request()
  const path = new URL(request.url()).pathname
  if (path === '/api/assistant/chat') {
    sent.push(JSON.parse(request.postData() || '{}').message)
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: turns.shift() ?? said('ok') })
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

async function send(panel, text) {
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill(text)
  await panel.locator('button[type="submit"]').click()
}

try {
  await page.goto(baseURL + '/goals')
  await page.getByRole('button', { name: 'Open Pulse' }).click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })

  // 1. The starter sends at once and the category card comes back.
  await panel.getByRole('button', { name: /Set a goal/ }).click()
  const categoryCard = panel.getByRole('region', { name: 'What is the goal about?' })
  await categoryCard.waitFor()
  assert.equal(sent.at(-1), 'Help me set a goal.')

  // 2. A category tap, then the form.
  await categoryCard.getByRole('button', { name: /Fitness/ }).click()
  const form = panel.getByRole('region', { name: 'Describe the goal' })
  await form.waitFor()
  assert.equal(sent.at(-1), 'Fitness [[goal category=fitness]]')
  await form.getByLabel('Goal').fill('Run a half marathon')
  await form.getByLabel('Measured in').fill('km')
  await form.getByLabel('Target').fill('21.1')
  await form.getByRole('button', { name: 'Plan it' }).click()
  const goal = panel.getByRole('region', { name: 'Run a half marathon' })
  await goal.waitFor()
  assert.equal(sent.at(-1), 'Goal: Run a half marathon; Measured in: km; Target: 21.1; By: 2027-03-10 [[goal category=fitness details=1]]')

  // 3. The goal: milestones in order, first steps, saved with one tap.
  assert.equal(await goal.locator('ol li').count(), 3)
  assert.ok(await goal.getByText('Buy running shoes').isVisible())
  await page.screenshot({ path: `${artifacts}/goal-card.png` })
  await goal.getByRole('button', { name: /Save this goal/ }).click()
  await panel.getByText('Saving Run a half marathon.').waitFor()
  assert.equal(sent.at(-1), 'Save the goal Run a half marathon [[save_goal=4]]')

  // 4. Several tasks ticked at once.
  await send(panel, 'I finished some tasks')
  const list = panel.getByRole('region', { name: 'What did you get done?' })
  await list.waitFor()
  await list.getByRole('button', { name: /Call the dentist/ }).click()
  await list.getByRole('button', { name: /Buy milk/ }).click()
  await page.screenshot({ path: `${artifacts}/tasks-card.png` })
  await list.getByRole('button', { name: 'Mark done' }).click()
  await panel.getByText('Ticked off: Call the dentist, Buy milk.', { exact: false }).waitFor()
  assert.equal(sent.at(-1), 'Call the dentist [[task_done=1]], Buy milk [[task_done=3]]')

  // 5. Targets, prefilled: change one and save.
  await send(panel, 'show my targets')
  const targetCard = panel.getByRole('region', { name: 'Your daily targets' })
  await targetCard.waitFor()
  assert.equal(await targetCard.getByLabel('Calories').inputValue(), '2200')
  await targetCard.getByLabel('Water').fill('3000')
  await targetCard.getByRole('button', { name: 'Save targets' }).click()
  await panel.getByText('Updated: water 3,000 ml.').waitFor()
  assert.equal(sent.at(-1), 'Calories: 2200 kcal; Water: 3000 ml; Sleep: 8 h [[targets set=1]]')
  assert.equal(await panel.getByText('[[', { exact: false }).count(), 0)

  assert.deepEqual(errors, [])
  console.log('Planning flow: goal starter, category, form and milestones card, multi-task tick and prefilled targets checks passed.')
} finally {
  await browser.close()
}
