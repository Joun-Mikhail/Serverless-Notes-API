// Takes the screenshots for aws_screenshots.py. All settings come from the environment.
import { createRequire } from 'node:module'
import { join } from 'node:path'

const { chromium } = createRequire(join(process.env.FRONTEND, 'package.json'))('@playwright/test')
const { SITE, EMAIL, PASSWORD, FOREIGN_NOTE, OUT } = process.env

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

await browser.close()
