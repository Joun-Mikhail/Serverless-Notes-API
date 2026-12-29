// Takes the screenshots for aws_screenshots.py. All settings come from the environment.
// Every note is created through the web client; nothing is drawn or edited afterwards.
import { createRequire } from 'node:module'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'

const { chromium } = createRequire(join(process.env.FRONTEND, 'package.json'))('@playwright/test')
const { SITE, EMAIL, PASSWORD, OTHER_EMAIL, OTHER_PASSWORD, OUT, VERSION, COMMIT } = process.env

const browser = await chromium.launch()

async function open(options = {}) {
  const context = await browser.newContext({ viewport: { width: 824, height: 800 }, deviceScaleFactor: 3, locale: 'en-GB', ...options })
  return context.newPage()
}

const settle = (page) => page.waitForTimeout(1200)

function record(name, page, extra = {}) {
  writeFileSync(join(OUT, `${name}.json`), JSON.stringify({
    takenAt: new Date().toISOString(), version: VERSION, commit: COMMIT, url: page.url(),
    viewport: page.viewportSize(), deviceScaleFactor: 3, browser: `Chromium ${browser.version()}`, ...extra,
  }, null, 2) + '\n')
  console.log('saved', name)
}

/** Picture of one element with a small margin around it. */
async function cut(page, name, locator, extra = {}, margin = 10) {
  await page.evaluate(() => window.scrollTo(0, 0))
  const box = await locator.boundingBox()
  const width = page.viewportSize().width
  await page.screenshot({
    path: join(OUT, `${name}.png`),
    fullPage: true,
    clip: { x: Math.max(0, box.x - margin), y: Math.max(0, box.y - margin), width: Math.min(width, box.width + 2 * margin), height: box.height + 2 * margin },
  })
  record(name, page, extra)
}

async function whole(page, name, extra = {}) {
  await page.screenshot({ path: join(OUT, `${name}.png`) })
  record(name, page, extra)
}

async function signIn(page, email, password) {
  await page.goto(`${SITE}/auth`)
  await page.getByRole('button', { name: /continue to secure sign-in/i }).click()
  await page.waitForURL(/amazoncognito\.com/)
  await page.locator('input[name="username"]:visible').fill(email)
  await page.locator('input[name="password"]:visible').fill(password)
  await page.locator('input[name="signInSubmitButton"]:visible').click()
  await page.waitForURL((url) => url.origin === SITE && !url.pathname.startsWith('/auth'))
  await page.getByRole('heading', { name: /welcome/i }).waitFor()
}

/** In-app navigation: a full page load would lose the tokens, which live only in memory. */
async function goTo(page, path) {
  await page.evaluate((target) => {
    window.history.pushState({}, '', target)
    window.dispatchEvent(new PopStateEvent('popstate'))
  }, path)
}

/** Make the text field small by dragging its resize handle, as a user would. */
async function shrink(page, height = 96) {
  const field = page.getByLabel('Content')
  await field.scrollIntoViewIfNeeded()
  const box = await field.boundingBox()
  await page.mouse.move(box.x + box.width - 4, box.y + box.height - 4)
  await page.mouse.down()
  await page.mouse.move(box.x + box.width - 4, box.y + height - 4, { steps: 8 })
  await page.mouse.up()
  await page.evaluate(() => { document.activeElement?.blur(); window.scrollTo(0, 0) })
}

/** Create a note with the editor of the web client and return its id. */
async function createNote(page, title, content) {
  await goTo(page, '/notes/new')
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Content').fill(content)
  const answer = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/notes'))
  await page.getByRole('button', { name: /create note/i }).click()
  const response = await answer
  if (response.status() !== 201) throw new Error(`POST /notes answered ${response.status()}`)
  const id = (await response.json()).data.noteId
  await page.waitForTimeout(1500)
  return id
}

const NOTES = [
  ['Exam dates', 'Networks: 12 January, 9:00.\nCryptography: 19 January, 13:00.\nRegister for both before Friday.'],
  ['Shopping list', 'Oat milk, coffee, lemons, rice, spinach, bread.'],
  ['Packing list', 'Passport, charger, rain jacket, one notebook and two pens.'],
  ['Reading for the seminar', 'Chapter 4 of the textbook and the article about access tokens.'],
  ['Room for the group work', 'Monday 15:00, library, second floor.'],
]

// --- before signing in ----------------------------------------------------------------------
const visitor = await open({ viewport: { width: 440, height: 900 } })
await visitor.goto(`${SITE}/auth`)
await visitor.getByRole('tab', { name: 'Sign in' }).waitFor()
await settle(visitor)
await cut(visitor, 'ui-sign-in', visitor.getByRole('main'))
await visitor.getByRole('tab', { name: 'Create account' }).click()
await visitor.getByLabel('E-mail address').fill('new.user@example.com')
await visitor.getByLabel('Password', { exact: true }).fill('Example-pass-2026')
await visitor.getByLabel('Confirm password').fill('Example-pass-202')
await visitor.getByRole('button', { name: /create account/i }).last().click() // shows the mismatch, sends nothing
await visitor.waitForTimeout(800)
await cut(visitor, 'ui-register', visitor.getByRole('main'))

// --- the owner creates the notes ------------------------------------------------------------
const owner = await open()
await signIn(owner, EMAIL, PASSWORD)
const ids = {}
for (const [title, content] of NOTES) ids[title] = await createNote(owner, title, content)
await goTo(owner, '/notes')
await owner.getByRole('link', { name: 'Exam dates' }).waitFor()
await owner.waitForTimeout(8000) // the "Note created" messages leave the screen
await cut(owner, 'ui-notes', owner.getByRole('main'))

// --- another user opens a note of the owner --------------------------------------------------
const intruder = await open()
await signIn(intruder, OTHER_EMAIL, OTHER_PASSWORD)
const refused = intruder.waitForResponse((r) => r.request().method() === 'GET' && r.url().includes(ids['Exam dates']))
await goTo(intruder, `/notes/${ids['Exam dates']}`)
const answer = await refused
const body = await answer.json()
await intruder.getByText('This note belongs to another account').waitFor()
await settle(intruder)
const forbidden = { response: { status: answer.status(), body } }
await cut(intruder, 'ui-forbidden', intruder.getByRole('main'), forbidden)
await cut(intruder, 'ui-forbidden-box', intruder.getByRole('alert'), forbidden, 6)

// --- two browser sessions of the owner edit the same note ------------------------------------
const first = await open({ viewport: { width: 440, height: 900 } })
const second = await open({ viewport: { width: 440, height: 900 } })
for (const page of [first, second]) {
  await signIn(page, EMAIL, PASSWORD)
  await goTo(page, `/notes/${ids['Packing list']}`)
  await page.getByLabel('Content').waitFor()
  await settle(page)
}
await shrink(first)
await cut(first, 'ui-editor', first.getByRole('main'))
await second.getByLabel('Content').fill('Passport, charger, rain jacket, two notebooks.')
await second.getByRole('button', { name: /save changes/i }).click()
await second.waitForTimeout(2000)
await first.getByLabel('Content').fill('Passport, charger, rain jacket, one notebook, two pens and sunglasses.')
await first.getByRole('button', { name: /save changes/i }).click()
await first.getByText('This note was changed somewhere else').waitFor()
await first.waitForTimeout(8000)
await shrink(first)
await cut(first, 'ui-conflict', first.getByRole('main'))

// --- empty title ------------------------------------------------------------------------------
await goTo(second, '/notes/new')
await second.getByLabel('Content').fill('A note without a title.')
await second.getByRole('button', { name: /create note/i }).click()
await second.waitForTimeout(8000) // the earlier "Note saved" message leaves the screen
await cut(second, 'ui-validation', second.getByRole('main'))

// --- account deletion dialog (cancelled) -------------------------------------------------------
await goTo(owner, '/settings')
await owner.getByRole('button', { name: /delete (my )?account/i }).click()
await owner.getByRole('alertdialog').waitFor()
await owner.waitForTimeout(800)
await cut(owner, 'ui-delete-account', owner.getByRole('alertdialog'), {}, 0)
await owner.getByRole('alertdialog').getByRole('button', { name: /cancel/i }).click()

// --- narrow window, light and dark theme -------------------------------------------------------
for (const [name, options] of [
  ['ui-mobile', { viewport: { width: 375, height: 740 }, isMobile: true, hasTouch: true, colorScheme: 'light' }],
  ['ui-dark', { viewport: { width: 375, height: 740 }, colorScheme: 'dark' }],
]) {
  const phone = await open(options)
  await signIn(phone, EMAIL, PASSWORD)
  await goTo(phone, '/notes')
  await phone.getByRole('link', { name: 'Exam dates' }).waitFor()
  await phone.waitForTimeout(1500)
  await whole(phone, name, { colorScheme: options.colorScheme })
}

await browser.close()
