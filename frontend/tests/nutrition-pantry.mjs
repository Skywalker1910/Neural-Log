import assert from 'node:assert/strict'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

/**
 * The Nutrition page's three areas on a phone: today's meals, the inventory
 * (by category, searchable, staples hidden and restored, added from the
 * library) and dishes (per-serving numbers, edit, delete). The food picker
 * labels where each result came from, inventory first. Then a photo of a
 * plate: the card opens with portions editable, an unmatched item is picked
 * from its suggestions, Save sends the edited meal, and Undo takes it back.
 * Every screen is checked for horizontal scroll at 402 px.
 */

const baseURL = process.env.BROWSER_TEST_URL || 'http://127.0.0.1:4173'
const artifacts = resolve('../.pytest_cache/ui/nutrition')
mkdirSync(artifacts, { recursive: true })

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const errors = []
const targets = { calories: 2200, protein_g: 130, carbs_g: 250, fat_g: 70, fibre_g: 30, water_ml: 2500, steps: 8000, sleep_minutes: 480, sources: { calories: 'manual', protein: 'manual', carbs: 'manual', fat: 'manual' }, tdee: null }
// A real 1x1 PNG, so the page's own image preparation can decode it.
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')

function food(id, name, category, extra = {}) {
  return {
    id, slug: name.toLowerCase().replace(/\W+/g, '-'), name, category, source: 'library',
    kcal_per_100g: 50, protein_per_100g: 2, carbs_per_100g: 9, fat_per_100g: 0.3, fibre_per_100g: 1.5,
    serving_name: '1 medium', serving_grams: 120, unit: 'g', grams_per_cup: null, is_countable: true,
    is_custom: false, ...extra,
  }
}

const library = {
  onion: food(1, 'Onion', 'vegetable'),
  tomato: food(2, 'Tomato', 'vegetable'),
  apple: food(3, 'Apple', 'fruit'),
  milk: food(4, 'Milk, low-fat (1%)', 'dairy', { unit: 'ml', serving_name: '1 glass', serving_grams: 250, is_countable: false }),
  rice: food(5, 'Basmati Rice, cooked', 'grain', { kcal_per_100g: 130, serving_name: '1 cup', serving_grams: 160, is_countable: false }),
  kale: food(6, 'Kale', 'vegetable'),
  chutney: food(7, 'Mango chutney', 'condiment', { kcal_per_100g: 250 }),
}
const dishFood = food(50, 'Dal chawal', 'prepared', { source: 'recipe', is_custom: true, serving_name: '1 serving', serving_grams: 250, is_countable: false, kcal_per_100g: 120 })

let inventory = [
  { id: 11, food_id: 1, is_default: true, hidden: false, cuisine: null, note: null, added_at: null, food: { ...library.onion, origin: 'inventory' } },
  { id: 12, food_id: 2, is_default: true, hidden: false, cuisine: null, note: null, added_at: null, food: { ...library.tomato, origin: 'inventory' } },
  { id: 13, food_id: 3, is_default: true, hidden: false, cuisine: null, note: null, added_at: null, food: { ...library.apple, origin: 'inventory' } },
  { id: 14, food_id: 4, is_default: true, hidden: false, cuisine: null, note: null, added_at: null, food: { ...library.milk, origin: 'inventory' } },
  { id: 15, food_id: 5, is_default: false, hidden: false, cuisine: 'indian', note: 'the good basmati', added_at: null, food: { ...library.rice, origin: 'inventory' } },
]
let dishes = [{
  id: 9, food_id: 50, name: 'Dal chawal with a long name that has to truncate on a phone', servings: 4, total_grams: null, notes: null, cuisine: 'indian',
  instructions: ['Cook the dal.'], food: dishFood,
  ingredients: [{ id: 1, food_id: 5, grams: 600, position: 0, name: 'Basmati Rice, cooked', in_inventory: true }],
  per_100g: { kcal: 120, protein_g: 5, carbs_g: 22, fat_g: 1.5, fibre_g: 2 },
  per_serving: { kcal: 300, protein_g: 12.5, carbs_g: 55, fat_g: 3.8, fibre_g: 5, grams: 250 },
}]
const calls = []

function inventoryBody(url) {
  const q = (url.searchParams.get('q') || '').toLowerCase()
  const all = url.searchParams.get('include_hidden') === '1'
  const items = inventory.filter(item => (all || !item.hidden) && (!q || item.food.name.toLowerCase().includes(q) || (item.cuisine || '').includes(q)))
  const order = ['vegetable', 'fruit', 'dairy', 'grain']
  const categories = order.map(category => ({ category, count: inventory.filter(item => !item.hidden && item.food.category === category).length })).filter(entry => entry.count)
  return { items, categories, hidden_count: inventory.filter(item => item.hidden).length }
}

function foodsBody() {
  const inInventory = new Set(inventory.filter(item => !item.hidden).map(item => item.food_id))
  const all = Object.values(library).map(item => ({ ...item, origin: inInventory.has(item.id) ? 'inventory' : 'library' }))
  return { foods: [...all.filter(item => item.origin === 'inventory'), { ...dishFood, origin: 'dish' }, ...all.filter(item => item.origin === 'library')] }
}

const photo = {
  proposal: { id: 77, actions: [{
    type: 'photo_meal', date: '2026-12-17', meal: 'lunch', source: 'meal_photo', as_dish: true, name: 'Shrimp rice bowl',
    summary: 'Lunch: Shrimp rice bowl (2 ingredients, about 330 kcal)',
    items: [
      { food_id: 5, name: 'Basmati Rice, cooked', grams: 180, origin: 'inventory', new_food: null },
      { food_id: null, name: 'Yuzu dressing', grams: 25, origin: 'new', new_food: { name: 'Yuzu dressing', kcal_per_100g: 410 } },
    ],
  }] },
  items: [
    { name: 'Basmati rice, cooked', estimated_grams: 180, confidence: 'high', food: { id: 5, name: 'Basmati Rice, cooked', origin: 'inventory' }, suggestions: [] },
    { name: 'Yuzu dressing', estimated_grams: 25, confidence: 'low', food: null, suggestions: [], new: true },
    { name: 'Mystery chutney', estimated_grams: 30, confidence: 'low', food: null, suggestions: [{ food_id: 7, name: 'Mango chutney', origin: 'library' }] },
  ],
  unmatched: [{ name: 'Mystery chutney', estimated_grams: 30, confidence: 'low', food: null, suggestions: [{ food_id: 7, name: 'Mango chutney', origin: 'library' }] }],
  dish_name: 'Shrimp rice bowl', meal: 'lunch', date: '2026-12-17',
}
const appliedAction = {
  id: 31, type: 'photo_meal', summary: 'Lunch: Shrimp rice bowl', date: '2026-12-17', status: 'applied', undoable: true,
  target: { path: '/nutrition?date=2026-12-17', label: 'Nutrition' }, entities: [],
  offer: { kind: 'recipe_book', recipe_id: 44, name: 'Shrimp rice bowl' },
}

const context = await browser.newContext({ viewport: { width: 402, height: 874 }, reducedMotion: 'reduce', hasTouch: true, isMobile: true })
await context.route('**/api/**', async route => {
  const url = new URL(route.request().url())
  const path = url.pathname
  const method = route.request().method()
  let body
  if (path === '/api/current-user') body = { id: 1, username: 'cook', is_admin: false }
  else if (path === '/api/gamification/summary') body = { level: 2, xp_for_next_level: 100, xp_into_level: 20, current_streak: 0, badges: [] }
  else if (path === '/api/assistant/state') body = { configured: true, pending_proposal: null, budget: {} }
  else if (path.startsWith('/api/nutrition/')) body = { date: path.split('/').at(-1), entries: [], by_meal: {}, totals: { calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0, fibre_g: 0 }, targets, body_weight_kg: null }
  else if (path === '/api/inventory' && method === 'GET') body = inventoryBody(url)
  else if (path === '/api/inventory' && method === 'POST') {
    const { food_id } = route.request().postDataJSON()
    calls.push(['add', food_id])
    const added = Object.values(library).find(item => item.id === food_id)
    inventory.push({ id: 100 + food_id, food_id, is_default: false, hidden: false, cuisine: null, note: null, added_at: null, food: { ...added, origin: 'inventory' } })
    body = inventory.at(-1)
  } else if (path.startsWith('/api/inventory/')) {
    const id = Number(path.split('/').at(-1))
    if (method === 'PUT') {
      const change = route.request().postDataJSON()
      calls.push(['update', id, change])
      inventory = inventory.map(item => (item.id === id ? { ...item, ...change } : item))
      body = inventory.find(item => item.id === id)
    } else if (method === 'DELETE') {
      calls.push(['remove', id])
      inventory = inventory.filter(item => item.id !== id)
      body = { success: true }
    }
  } else if (path === '/api/foods') body = foodsBody()
  else if (path === '/api/dishes') body = { dishes }
  else if (path.startsWith('/api/dishes/') && method === 'DELETE') {
    calls.push(['delete-dish', Number(path.split('/').at(-1))])
    dishes = []
    body = { success: true }
  } else if (path === '/api/dishes/44/keep') {
    calls.push(['keep', 44])
    body = { success: true, recipe: { id: 44, name: 'Shrimp rice bowl' } }
  } else if (path === '/api/assistant/meal-photo') {
    calls.push(['photo'])
    body = photo
  } else if (path === '/api/assistant/proposals/77/apply') {
    calls.push(['apply', route.request().postDataJSON().actions])
    body = { success: true, applied: ['Logged 2 item(s)'], failed: null, actions: [appliedAction] }
  } else if (path === '/api/assistant/actions/31/undo') {
    calls.push(['undo'])
    body = { success: true, action: { ...appliedAction, status: 'undone', undoable: false } }
  }
  if (body === undefined) await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: 'No fixture.' }) })
  else await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
})

const page = await context.newPage()
page.on('pageerror', error => errors.push(error.message))

async function noSideScroll(label) {
  const sizes = await page.evaluate(() => ({ width: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }))
  assert.ok(sizes.content <= sizes.width, `${label}: horizontal overflow (${sizes.content} > ${sizes.width})`)
}

try {
  await page.goto(baseURL + '/nutrition')
  await page.getByRole('heading', { name: "Today's totals", exact: true }).waitFor()
  const tabs = page.getByRole('tablist', { name: 'Nutrition' })
  assert.deepEqual(await tabs.getByRole('tab').allInnerTexts(), ["Today's meals", 'Inventory', 'Dishes'])
  assert.equal(await tabs.getByRole('tab', { name: "Today's meals" }).getAttribute('aria-selected'), 'true')
  await noSideScroll('meals')

  // 1. Inventory: a short card per category, opened as needed; search opens matches.
  await tabs.getByRole('tab', { name: 'Inventory' }).click()
  assert.match(page.url(), /view=inventory/)
  const vegetables = page.getByRole('region', { name: 'Vegetables' })
  const tile = name => page.getByRole('button', { name: new RegExp(`^\\d+ ${name}`) })
  const vegToggle = tile('Vegetables')
  await vegToggle.waitFor()
  assert.equal(await vegToggle.getAttribute('aria-expanded'), 'false', 'categories start closed')
  assert.match(await vegToggle.innerText(), /Onion, Tomato/, 'a closed card previews its items')
  assert.equal(await page.getByRole('listitem').filter({ hasText: 'Onion' }).count(), 0, 'no item rows until a category is opened')
  // Tiles never move: opening one shows its items under its row.
  const placesBefore = await Promise.all(['Fruit', 'Dairy', 'Grains'].map(name => tile(name).boundingBox()))
  await page.screenshot({ path: `${artifacts}/inventory-402.png`, fullPage: true })
  await noSideScroll('inventory')
  await vegToggle.click()
  await vegetables.getByText('Onion', { exact: true }).waitFor()
  assert.equal(await page.getByRole('region', { name: 'Dairy' }).count(), 0, 'others stay closed')
  const fruitAfter = await tile('Fruit').boundingBox()
  assert.equal(Math.round(fruitAfter.x), Math.round(placesBefore[0].x), 'a tile in the same row keeps its place')
  assert.equal(Math.round(fruitAfter.y), Math.round(placesBefore[0].y))
  const vegItems = await vegetables.boundingBox()
  const dairyAfter = await tile('Dairy').boundingBox()
  assert.ok(vegItems.y > fruitAfter.y + fruitAfter.height - 1 && vegItems.y < dairyAfter.y, 'items sit under their own row, before the next')
  assert.equal(Math.round(dairyAfter.x), Math.round(placesBefore[1].x), 'the next row keeps its order')
  // One open at a time: opening Grains closes Vegetables.
  await tile('Grains').click()
  await page.getByRole('region', { name: 'Grains' }).waitFor()
  assert.equal(await page.getByRole('region', { name: 'Vegetables' }).count(), 0, 'the previous category closed')
  assert.equal(await vegToggle.getAttribute('aria-expanded'), 'false')
  assert.equal(await page.getByRole('region').filter({ has: page.getByRole('list') }).count(), 1, 'only one list open')
  assert.ok(await page.getByText('indian', { exact: true }).first().isVisible(), 'a cuisine tag shows')
  await page.screenshot({ path: `${artifacts}/inventory-open-402.png`, fullPage: true })
  await noSideScroll('inventory open')

  await page.getByRole('searchbox', { name: 'Search your inventory' }).fill('milk')
  await page.getByRole('region', { name: 'Dairy' }).getByRole('listitem').filter({ hasText: 'Milk, low-fat (1%)' }).waitFor()
  await page.getByRole('searchbox', { name: 'Search your inventory' }).fill('tom')
  await vegetables.getByText('Tomato', { exact: true }).waitFor()
  await vegetables.getByText('Onion', { exact: true }).waitFor({ state: 'detached' })
  await page.getByRole('searchbox', { name: 'Search your inventory' }).fill('')

  // Pulse links to an item it added: that category opens so the row can flash.
  await page.goto(`${baseURL}/nutrition?view=inventory&highlight=pantry_items:13`)
  const fruit = page.getByRole('region', { name: 'Fruit' })
  await fruit.getByRole('listitem').filter({ hasText: 'Apple' }).waitFor()
  assert.equal(await tile('Fruit').getAttribute('aria-expanded'), 'true')

  // 2. Behind More: your own item is removed; a staple is hidden (not removed) and restored.
  await tile('Grains').click()
  await page.getByRole('button', { name: 'More for Basmati Rice, cooked' }).click()
  assert.equal(await page.getByRole('button', { name: 'Remove Basmati Rice, cooked' }).count(), 1)
  await tile('Vegetables').click()
  await vegetables.getByText('Onion', { exact: true }).waitFor()
  assert.equal(await page.getByRole('button', { name: 'Hide Onion' }).count(), 0, 'tucked behind More')
  await page.getByRole('button', { name: 'More for Onion' }).click()
  assert.equal(await page.getByRole('button', { name: 'Remove Onion' }).count(), 0)
  await page.getByRole('button', { name: 'Hide Onion' }).click()
  await vegetables.getByText('Onion', { exact: true }).waitFor({ state: 'detached' })
  assert.deepEqual(calls.at(-1), ['update', 11, { hidden: true }])
  await page.getByRole('button', { name: 'Show hidden items (1)' }).click()
  await page.getByRole('button', { name: 'Restore Onion' }).click()
  assert.deepEqual(calls.at(-1), ['update', 11, { hidden: false }])

  // 3. Add from the library: only what is not already in the inventory.
  await page.getByRole('button', { name: 'From the library' }).click()
  const adder = page.getByRole('dialog', { name: 'Add to your inventory' })
  await adder.getByRole('button', { name: /Kale/ }).waitFor()
  assert.equal(await adder.getByRole('button', { name: /^Onion/ }).count(), 0)
  await adder.getByRole('button', { name: /Kale/ }).click()
  await adder.waitFor({ state: 'hidden' })
  assert.deepEqual(calls.at(-1), ['add', 6])
  await vegetables.getByText('Kale', { exact: true }).waitFor()

  // 4. Dishes: per-serving numbers, a name that truncates rather than scrolls.
  await tabs.getByRole('tab', { name: 'Dishes' }).click()
  const dish = page.getByRole('article', { name: dishes[0].name })
  await dish.waitFor()
  assert.ok(await dish.getByText('kcal / serving').isVisible())
  assert.ok(await dish.getByText('300', { exact: true }).isVisible())
  assert.ok(await dish.getByText(/per 100 g 120 kcal/).isVisible())
  await page.screenshot({ path: `${artifacts}/dishes-402.png`, fullPage: true })
  await noSideScroll('dishes')
  await dish.getByRole('button', { name: /^Edit / }).click()
  await page.getByRole('dialog', { name: 'Edit dish' }).waitFor()
  await noSideScroll('dish editor')
  await page.keyboard.press('Escape')
  await dish.getByRole('button', { name: /^Delete / }).click()
  await dish.waitFor({ state: 'detached' })
  assert.deepEqual(calls.at(-1), ['delete-dish', 9])

  // 5. The picker labels where each result is from, inventory first.
  await page.getByRole('button', { name: 'Add food', exact: true }).click()
  const picker = page.getByRole('dialog', { name: 'Add food' })
  await picker.getByRole('button', { name: /Onion/ }).waitFor()
  const origins = (await picker.getByRole('button').allInnerTexts()).map(text => (text.match(/(Inventory|Dish|Library)$/) || [])[1]).filter(Boolean)
  assert.equal(origins[0], 'Inventory')
  assert.ok(origins.indexOf('Dish') > origins.lastIndexOf('Inventory'))
  assert.ok(origins.indexOf('Library') > origins.indexOf('Dish'))
  await noSideScroll('picker')
  await page.keyboard.press('Escape')

  // 6. Photo of my plate: one dish with a new item, pick the unplaced one, save, keep in the book, undo.
  await page.getByRole('button', { name: 'Photo of my plate' }).click()
  const dialog = page.getByRole('dialog', { name: 'Photo of my plate' })
  await dialog.getByRole('group', { name: 'Which meal' }).getByRole('button', { name: 'lunch', exact: true }).click()
  await dialog.locator('input[type="file"]').first().setInputFiles({ name: 'plate.png', mimeType: 'image/png', buffer: PNG })
  const card = dialog.getByRole('group', { name: 'Meal from your photo' })
  await card.waitFor()
  assert.deepEqual(calls.at(-1), ['photo'])
  assert.equal(await card.getByRole('button', { name: 'One dish' }).getAttribute('aria-pressed'), 'true')
  assert.equal(await card.getByRole('textbox').first().inputValue(), 'Shrimp rice bowl')
  await card.getByText('New · estimated').waitFor()
  const grams = card.getByRole('spinbutton', { name: 'Basmati Rice, cooked grams' })
  assert.equal(await grams.inputValue(), '180', 'portions open ready to edit')
  await grams.fill('210')
  await card.getByRole('region', { name: 'Not matched' }).getByRole('button', { name: /Mango chutney/ }).click()
  await card.getByRole('spinbutton', { name: 'Mango chutney grams' }).waitFor()
  assert.equal(await grams.inputValue(), '210', 'an edit survives adding an item')
  assert.equal(await card.getByRole('region', { name: 'Not matched' }).count(), 0)
  await page.screenshot({ path: `${artifacts}/meal-photo-402.png`, fullPage: true })
  await noSideScroll('meal photo')
  await card.getByRole('button', { name: 'Log Shrimp rice bowl' }).click()
  await dialog.getByText('Logged').waitFor()
  const [, sentActions] = calls.findLast(call => call[0] === 'apply')
  assert.equal(sentActions[0].as_dish, true)
  assert.equal(sentActions[0].name, 'Shrimp rice bowl')
  assert.deepEqual(sentActions[0].items.map(item => [item.food_id, item.grams]), [[5, 210], [null, 25], [7, 30]])
  assert.equal(sentActions[0].meal, 'lunch')
  await dialog.getByText('Add Shrimp rice bowl to your recipe book').waitFor()
  await dialog.getByRole('button', { name: 'Add to recipe book' }).click()
  await dialog.getByText('Shrimp rice bowl is in your recipe book.').waitFor()
  assert.deepEqual(calls.at(-1), ['keep', 44])
  await dialog.getByRole('button', { name: 'Undo' }).click()
  await dialog.locator('.line-through').waitFor()
  assert.deepEqual(calls.at(-1), ['undo'])
  await dialog.getByRole('button', { name: 'Done' }).click()

  assert.deepEqual(errors, [])
  console.log('PASS: Nutrition at 402 px - three areas, inventory by category with search, staples hidden and restored, add from the library, dishes with per-serving numbers, origin-labelled picker, and a meal photo read as one dish, edited, completed, saved, kept in the recipe book and undone. No horizontal scroll, no browser exceptions.')
} finally {
  await browser.close()
}
