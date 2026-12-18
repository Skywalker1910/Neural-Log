import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * Study: the Learning dashboard's four quadrants, a plan row opening the plans
 * page to tick this week's items, finishing and restoring a plan, archiving
 * and restoring an area,
 * "Plan with Pulse" opening the chat with its question already sent, a plan
 * card in the chat, and a quiz answered one question at a time.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/assistant')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []

const item = (id, week, title, kind, minutes, done = false) => ({
  id, week, position: id, title, detail: kind === 'practice' ? 'Ten problems' : null, kind, minutes,
  topic_id: week, topic_name: title, done,
})
let ticked = false
let planStatus = 'active'
let areaArchived = false
const area = { id: 7, name: 'Algorithms', accent: 'learning', notes: null, weekly_target_minutes: null, topic_count: 2,
  total_minutes: 400, recent_minutes: 240, last_studied: '2026-12-15', active_plans: 1 }
const plan = () => ({
  id: 3, area_id: 7, title: 'DSA in 8 weeks', subject: 'Algorithms', goal: 'Interview ready', level: 'basics', pace: 'thorough',
  start_date: '2026-12-14', end_date: '2027-02-07', hours_per_week: 6, status: planStatus, current_week: 1, week_count: 2,
  weeks: [
    { week: 1, items: [item(1, 1, 'Arrays and hashing', 'learn', 180, ticked), item(2, 1, 'Two pointers practice', 'practice', 180)] },
    { week: 2, items: [item(3, 2, 'Stacks', 'learn', 200), item(4, 2, 'Stack problems', 'practice', 160)] },
  ],
  items_total: 4, items_done: ticked ? 1 : 0, this_week_minutes: 90, this_week_planned: 360,
})
const summary = {
  recent: [{ id: 11, date: '2026-12-15', topic_id: 1, topic_name: 'Arrays and hashing', area_name: 'Algorithms', area_accent: 'learning',
             duration_minutes: 90, started_at: '18:00', ended_at: '19:30', focus_rating: 4, notes: null }],
  by_day: [{ date: '2026-12-14', minutes: 60 }, { date: '2026-12-15', minutes: 90 }],
  by_topic: [{ topic: 'Arrays and hashing', area: 'Algorithms', accent: 'learning', minutes: 150, sessions: 2 },
             { topic: 'Unfiled', area: null, accent: null, minutes: 30, sessions: 1 }],
  totals: { sessions: 3, minutes: 400, this_week_minutes: 90, weekly_target_minutes: 300, streak_days: 2, depth_pct: 64, target_block_minutes: 50 },
}
const planCard = {
  id: 'plan-9', source: 'server', mode: 'choice', topic: 'learning', eyebrow: 'Study plan', title: 'Graphs in 2 weeks',
  prompt: '2 weeks · 6 h a week · Crash course · Interview ready', allow_other: true, other_placeholder: 'Change something, e.g. "more practice"',
  submit_label: 'Continue', layout: 'list',
  options: [{ label: 'Save this plan', detail: 'Adds it to Learning, with its topics', value: 'Save the Graphs in 2 weeks plan [[save_plan=9]]' }],
  sections: [
    { heading: 'Week 1 · Dec 16 – Dec 22 · Traversal', items: ['Learn · BFS and DFS · 200 min', 'Practise · Grid problems · 160 min'], ordered: false },
    { heading: 'Week 2 · Dec 23 – Dec 29 · Shortest paths', items: ['Learn · Dijkstra · 200 min', 'Revise · Everything once · 160 min'], ordered: false },
  ],
}
const quiz = {
  id: 'quiz-5', source: 'server', kind: 'quiz', topic: 'learning', eyebrow: 'Quiz', title: 'Quiz: Graphs', prompt: '3 questions',
  submit_label: 'Finish', quiz_id: 5,
  questions: [
    { question: 'Which finds shortest paths in an unweighted graph?', options: ['BFS', 'DFS'], answer: 0, explanation: 'BFS visits by distance.' },
    { question: 'Dijkstra fails with…', options: ['Cycles', 'Negative edges'], answer: 1, explanation: 'It assumes non-negative weights.' },
    { question: 'A tree with n nodes has how many edges?', options: ['n', 'n - 1', 'n + 1'], answer: 1, explanation: 'Each node but the root has one parent.' },
  ],
}

function stream(events) {
  return events.map(event => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: {"type":"end"}\n\n'
}
const turns = [
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: planCard }, { type: 'input_card', card: planCard }]),
  stream([{ type: 'done', reply: '', queued: [], budget: {}, card: quiz }, { type: 'input_card', card: quiz }]),
  stream([{ type: 'done', reply: '2 of 3. Solid. Worth one more pass over the ones you missed.', queued: [], budget: {} }]),
]

const context = await browser.newContext({ viewport: { width: 1280, height: 1000 }, reducedMotion: 'reduce' })
const sent = []
await context.route('**/api/**', async route => {
  const request = route.request()
  const path = new URL(request.url()).pathname
  if (path === '/api/assistant/chat') {
    sent.push(JSON.parse(request.postData() || '{}').message)
    await route.fulfill({ status: 200, contentType: 'text/event-stream', body: turns.shift() ?? stream([{ type: 'done', reply: 'ok', queued: [], budget: {} }]) })
    return
  }
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'tester', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 3, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path === '/api/assistant/conversation') body = { messages: [] }
  else if (path === '/api/assistant/thread') body = { messages: [], next: null }
  else if (path === '/api/learning') body = summary
  else if (path === '/api/learning/plans') {
    const every = new URL(request.url()).searchParams.get('status') === 'all'
    body = { plans: every || planStatus === 'active' ? [plan()] : [] }
  }
  else if (path === '/api/learning/areas') {
    const archivedList = new URL(request.url()).searchParams.get('archived') === '1'
    body = { areas: archivedList === areaArchived ? [area] : [] }
  }
  else if (path === '/api/learning/topics') body = { topics: [
    { id: 1, area_id: 7, name: 'Arrays and hashing', notes: null, status: 'active', area_name: 'Algorithms', area_accent: 'learning', session_count: 2, total_minutes: 150, last_studied: '2026-12-15' },
  ] }
  else if (path === '/api/learning/plan-items/1' && request.method() === 'PUT') { ticked = true; body = { success: true, done: true } }
  else if (path === '/api/learning/plans/3' && request.method() === 'PUT') { planStatus = JSON.parse(request.postData()).status; body = { success: true } }
  else if (path === '/api/learning/areas/7' && request.method() === 'DELETE') { areaArchived = true; body = { success: true } }
  else if (path === '/api/learning/areas/7' && request.method() === 'PUT') { areaArchived = Boolean(JSON.parse(request.postData()).archived); body = area }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

try {
  // 1. The dashboard: four quadrants, then recent sessions.
  await page.goto(baseURL + '/learning')
  for (const title of ['This week', 'Study time', 'Study plans', 'Areas', 'Recent sessions']) {
    await page.getByRole('heading', { name: title, exact: true }).waitFor()
  }
  assert.ok(await page.getByRole('progressbar', { name: 'Weekly goal' }).isVisible())
  assert.ok(await page.getByText('Unfiled', { exact: true }).isVisible())
  await page.screenshot({ path: `${artifacts}/learning-dashboard.png`, fullPage: true })

  // 2. A plan row opens the plans page on that plan: tick an item, finish it, restore it.
  await page.locator('a[data-entity="study_plans:3"]').click()
  await page.waitForURL(/\/learning\/plans\?plan=3/)
  const card = page.locator('div[data-entity="study_plans:3"]')
  await card.waitFor()
  assert.ok(await card.getByText('Week 1 of 2 · Thorough', { exact: false }).isVisible())
  assert.ok(await card.getByText('1h 30m of 6h').isVisible())
  const box = card.getByRole('checkbox', { name: /Arrays and hashing/ })
  assert.equal(await box.getAttribute('aria-checked'), 'false')
  await box.click()
  await page.waitForFunction(() => document.querySelector('[role="checkbox"][aria-label^="Arrays and hashing"]')?.getAttribute('aria-checked') === 'true')
  assert.ok(await card.getByText('1 of 4 done').isVisible())
  assert.ok(await card.getByText('Stack problems').isVisible(), 'opened from a link, every week shows')
  await page.screenshot({ path: `${artifacts}/study-plan-learning.png` })
  await card.getByRole('button', { name: 'Mark DSA in 8 weeks done' }).click()
  await page.getByRole('tab', { name: /On the go/ }).click()
  await page.getByText('No plans on the go').waitFor()
  await page.getByRole('tab', { name: /Finished/ }).click()
  await page.getByRole('button', { name: 'Restore DSA in 8 weeks' }).click()
  await page.getByRole('tab', { name: /On the go/ }).click()
  await page.locator('div[data-entity="study_plans:3"]').waitFor()

  // 3. Areas: archive one, find it under archived, restore it.
  await page.goto(baseURL + '/learning/areas')
  await page.locator('[data-entity="learning_areas:7"]').waitFor()
  assert.ok(await page.getByText('1 study plan on the go').isVisible())
  await page.getByRole('button', { name: 'Archive Algorithms' }).click()
  await page.getByRole('button', { name: 'Restore Algorithms' }).click()
  await page.locator('[data-entity="learning_areas:7"]').waitFor()
  await page.screenshot({ path: `${artifacts}/learning-areas.png`, fullPage: true })
  await page.goto(baseURL + '/learning')

  // 4. A plan proposed in chat: weeks as sections, Save, and a way to change it.
  await page.getByRole('button', { name: 'Open Pulse' }).click()
  const panel = page.getByRole('dialog', { name: 'Pulse' })
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('plan graphs for 2 weeks')
  await panel.locator('button[type="submit"]').click()
  const proposed = panel.getByRole('region', { name: 'Graphs in 2 weeks' })
  await proposed.waitFor()
  assert.equal(await proposed.locator('ul').count(), 2)
  assert.ok(await proposed.getByRole('button', { name: /Save this plan/ }).isVisible())
  assert.ok(await proposed.getByPlaceholder('Change something, e.g. "more practice"…').isVisible())
  await page.screenshot({ path: `${artifacts}/study-plan-chat.png` })

  // 5. A quiz: marked as you go, the score sent at the end.
  await panel.getByRole('textbox', { name: 'Message Pulse' }).fill('quiz me on graphs')
  await panel.locator('button[type="submit"]').click()
  const quizCard = panel.getByRole('region', { name: 'Quiz: Graphs' })
  await quizCard.waitFor()
  await quizCard.getByRole('radio', { name: 'BFS' }).click()
  await quizCard.getByText('Right.').waitFor()
  await quizCard.getByRole('button', { name: 'Next' }).click()
  await quizCard.getByRole('radio', { name: 'Cycles' }).click()
  await quizCard.getByText('Not quite.').waitFor()
  assert.ok(await quizCard.getByLabel('Right answer').isVisible())
  await page.screenshot({ path: `${artifacts}/quiz.png` })
  await quizCard.getByRole('button', { name: 'Next' }).click()
  await quizCard.getByRole('radio', { name: 'n - 1' }).click()
  await quizCard.getByRole('button', { name: 'Finish' }).click()
  await panel.getByText('2 of 3. Solid.', { exact: false }).waitFor()
  assert.equal(sent.at(-1), 'Quiz on Graphs: 2 of 3 [[quiz_done=5 score=2]]')
  assert.equal(await panel.getByText('[[', { exact: false }).count(), 0)

  assert.deepEqual(errors, [])
  console.log('Study flow: Learning quadrants, plans page with ticking and restore, areas archive and restore, plan card in chat, and a marked quiz checks passed.')
} finally {
  await browser.close()
}
