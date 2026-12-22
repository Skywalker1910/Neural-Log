/**
 * The images email uses: the app's own Lucide icons, and the Claude and
 * OpenAI marks, as small transparent PNGs in static/email/.
 *
 * Email clients do not render SVG reliably, so each icon is drawn once here,
 * from the same icon data the app imports (lucide-react), in the colour the app
 * gives it (src/index.css accents), at three times its display size. mailer.py
 * attaches only the ones an email uses (EMAIL_ASSETS there is the allowlist;
 * this list must match it - tests/test_email_assets.py checks).
 *
 * Run after changing the list: `node scripts/email-assets.mjs` from frontend/.
 * The output is committed, so nothing here runs at build or send time.
 */
import { mkdirSync, statSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'

const OUT = resolve('../static/email')
const SCALE = 3
const SIZE = 24 * SCALE

// The app's tokens (src/index.css), named as they are there.
const COLOURS = {
  brand: '#e5484d', fitness: '#f76b15', learning: '#5b7cfa', lifestyle: '#3dbe72',
  goals: '#a96bf0', discipline: '#e0a93b', recovery: '#38bec9', success: '#3dbe72',
  warning: '#e0a93b', muted: '#a1a1a6', paper: '#1b1915',
}

// [lucide name, colour] -> static/email/icon-<name>-<colour>.png
export const ICONS = [
  // Features, as in the sidebar (src/navigation.ts).
  ['calendar-check', 'discipline'], ['dumbbell', 'fitness'], ['utensils-crossed', 'lifestyle'],
  ['heart-pulse', 'recovery'], ['graduation-cap', 'learning'], ['target', 'goals'],
  ['chart-line', 'learning'], ['sparkles', 'brand'], ['newspaper', 'brand'],
  // What an email is about.
  ['inbox', 'brand'], ['user-plus', 'brand'], ['ticket', 'brand'], ['mail-check', 'brand'],
  ['mail', 'muted'], ['key-round', 'brand'], ['lock-keyhole', 'brand'], ['at-sign', 'brand'],
  ['plug', 'muted'], ['shield-check', 'success'], ['shield-alert', 'warning'],
  ['circle-check', 'success'], ['clock', 'warning'], ['hourglass', 'warning'],
  ['trash', 'warning'], ['rotate-ccw', 'success'], ['download', 'muted'],
  // Product news, in its accent.
  ['sparkles', 'goals'], ['zap', 'goals'], ['bug', 'goals'],
]

// simple-icons path data (CC0), as in src/components/settings/BrandIcons.tsx, unmodified
// and in its own colour. ChatGPT gets no image in email: OpenAI's brand page
// asks third parties to use words, not its logos (https://openai.com/brand/).
const BRANDS = {
  'brand-claude': ['#D97757', 'm4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z'],
}

const attrs = (object) => Object.entries(object).filter(([key]) => key !== 'key').map(([key, value]) => `${key}="${value}"`).join(' ')

async function lucideSvg(name, colour) {
  const file = resolve(`node_modules/lucide-react/dist/esm/icons/${name}.mjs`)
  const { __iconData } = await import(pathToFileURL(file).href)
  const body = __iconData.node.map(([tag, props]) => `<${tag} ${attrs(props)}/>`).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${SIZE}" height="${SIZE}" viewBox="0 0 24 24" fill="none" stroke="${colour}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`
}

const brandSvg = ([colour, path]) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="${SIZE}" height="${SIZE}" viewBox="0 0 24 24"><path d="${path}" fill="${colour}"/></svg>`

mkdirSync(OUT, { recursive: true })
const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXECUTABLE_PATH, headless: true })
const page = await browser.newPage({ viewport: { width: SIZE, height: SIZE }, deviceScaleFactor: 1 })

async function draw(svg, file) {
  await page.setContent(`<html><body style="margin:0;background:transparent">${svg}</body></html>`)
  await page.locator('svg').screenshot({ path: `${OUT}/${file}`, omitBackground: true })
  return statSync(`${OUT}/${file}`).size
}

let total = 0
for (const [name, colour] of ICONS) total += await draw(await lucideSvg(name, COLOURS[colour]), `icon-${name}-${colour}.png`)
for (const [name, brand] of Object.entries(BRANDS)) total += await draw(brandSvg(brand), `${name}.png`)
await browser.close()
console.log(`${ICONS.length + Object.keys(BRANDS).length} images in static/email/, ${Math.round(total / 1024)} KB`)
