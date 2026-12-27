// Takes the screenshots for aws_screenshots.py. All settings come from the environment.
import { createRequire } from 'node:module'
import { join } from 'node:path'

const { chromium } = createRequire(join(process.env.FRONTEND, 'package.json'))('@playwright/test')
const { SITE, EMAIL, PASSWORD, FOREIGN_NOTE, OUT, API, TOKEN, EDIT_NOTE } = process.env

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 824, height: 700 }, deviceScaleFactor: 3, locale: 'en-GB' })
const page = await context.newPage()
const settle = () => page.waitForTimeout(1200)

async function shot(name, clip) {
  await page.screenshot({ path: join(OUT, name), clip })
  console.log('saved', name)
}

await page.goto(`${SITE}/auth`)
await page.getByRole('button', { name: /continue to secure sign-in/i }).click()
await page.waitForURL(/amazoncognito\.com/)
await page.locator('input[name="username"]:visible').fill(EMAIL)
await page.locator('input[name="password"]:visible').fill(PASSWORD)
await page.locator('input[name="signInSubmitButton"]:visible').click()
await page.waitForURL((url) => url.origin === SITE && !url.pathname.startsWith('/auth'))
await page.getByRole('heading', { name: /welcome/i }).waitFor()
await settle()

// In-app navigation keeps the tokens, which live in memory and session storage.
await page.goto(`${SITE}/notes`)
await page.getByRole('heading', { name: 'Notes', exact: true }).waitFor()
await page.getByRole('link', { name: 'Reading list' }).waitFor()
await settle()
await shot('aws-12-notes-list.png')
await shot('aws-13-hosted-cloudfront-notes.png')

await page.goto(`${SITE}/notes/${FOREIGN_NOTE}`)
await page.getByText('This note belongs to another account').waitFor()
await settle()
const card = await page.getByRole('main').boundingBox()
await shot('aws-11-isolation-forbidden.png', { x: 0, y: card.y, width: 824, height: 370 })

// --- narrow views for figures that stand side by side --------------------------------------
const open = async (options = {}) => {
  const context = await browser.newContext({ viewport: { width: 440, height: 900 }, deviceScaleFactor: 3, locale: 'en-GB', ...options })
  return context.newPage()
}

/** Picture of the given element, with a small margin around it. */
async function cut(target, name, locator, margin = 10) {
  const box = await locator.boundingBox()
  const width = target.viewportSize().width
  await target.screenshot({
    path: join(OUT, name),
    fullPage: true,
    clip: { x: Math.max(0, box.x - margin), y: Math.max(0, box.y - margin), width: Math.min(width, box.width + 2 * margin), height: box.height + 2 * margin },
  })
  console.log('saved', name)
}

async function signIn(target) {
  await target.goto(`${SITE}/auth`)
  await target.getByRole('button', { name: /continue to secure sign-in/i }).click()
  await target.waitForURL(/amazoncognito\.com/)
  await target.locator('input[name="username"]:visible').fill(EMAIL)
  await target.locator('input[name="password"]:visible').fill(PASSWORD)
  await target.locator('input[name="signInSubmitButton"]:visible').click()
  await target.waitForURL((url) => url.origin === SITE && !url.pathname.startsWith('/auth'))
  await target.getByRole('heading', { name: /welcome/i }).waitFor()
}

const visitor = await open()
await visitor.goto(`${SITE}/auth`)
await visitor.getByRole('tab', { name: 'Sign in' }).waitFor()
await visitor.waitForTimeout(1200)
await cut(visitor, 'ui-sign-in.png', visitor.getByRole('main'))
await visitor.getByRole('tab', { name: 'Create account' }).click()
await visitor.getByLabel('E-mail address').fill('new.user@example.com')
await visitor.getByLabel('Password', { exact: true }).fill('Example-pass-2026')
await visitor.getByLabel('Confirm password').fill('Example-pass-202')
await visitor.getByRole('button', { name: /create account/i }).last().click() // shows the mismatch, sends nothing
await visitor.waitForTimeout(800)
await cut(visitor, 'ui-register.png', visitor.getByRole('main'))

const writer = await open()
await signIn(writer)
await writer.goto(`${SITE}/notes/${EDIT_NOTE}`)
await writer.getByLabel('Content').waitFor()
await writer.waitForTimeout(1200)
await cut(writer, 'ui-editor.png', writer.getByRole('main'))
const headers = { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'application/json' }
const changed = await fetch(`${API.replace(/\/$/, '')}/notes/${EDIT_NOTE}`, {
  method: 'PUT',
  headers,
  body: JSON.stringify({ title: 'Packing list', content: 'Passport, charger, rain jacket, two notebooks.', version: 1 }),
})
if (changed.status !== 200) throw new Error(`second writer got HTTP ${changed.status}`)
await writer.getByLabel('Content').fill('Passport, charger, rain jacket, one notebook, two pens and sunglasses.')
await writer.getByRole('button', { name: /save changes/i }).click()
await writer.getByText('This note was changed somewhere else').waitFor()
await writer.waitForTimeout(800)
await writer.evaluate(() => window.scrollTo(0, 0))
await cut(writer, 'ui-conflict.png', writer.getByRole('main'))

const invalid = await open()
await signIn(invalid)
await invalid.goto(`${SITE}/notes/new`)
await invalid.getByLabel('Content').fill('A note without a title.')
await invalid.getByRole('button', { name: /create note/i }).click()
await invalid.waitForTimeout(800)
await cut(invalid, 'ui-validation.png', invalid.getByRole('main'))

for (const [name, options] of [
  ['ui-mobile.png', { viewport: { width: 375, height: 740 }, isMobile: true, hasTouch: true }],
  ['ui-dark.png', { viewport: { width: 375, height: 740 }, colorScheme: 'dark' }],
]) {
  const phone = await open(options)
  await signIn(phone)
  await phone.goto(`${SITE}/notes`)
  await phone.getByRole('link', { name: 'Reading list' }).waitFor()
  await phone.waitForTimeout(1500)
  await phone.screenshot({ path: join(OUT, name) })
  console.log('saved', name)
}

await browser.close()
