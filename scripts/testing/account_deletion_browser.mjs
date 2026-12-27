// Browser part of account_deletion_browser.py. All settings come from the environment.
import { createRequire } from 'node:module'
import { join } from 'node:path'

const { chromium } = createRequire(join(process.env.FRONTEND, 'package.json'))('@playwright/test')
const { SITE, EMAIL, PASSWORD } = process.env

const browser = await chromium.launch()
const page = await (await browser.newContext({ locale: 'en-GB' })).newPage()
await page.goto(`${SITE}/auth`)
await page.getByRole('button', { name: /continue to secure sign-in/i }).click()
await page.waitForURL(/amazoncognito\.com/)
await page.locator('input[name="username"]:visible').fill(EMAIL)
await page.locator('input[name="password"]:visible').fill(PASSWORD)
await page.locator('input[name="signInSubmitButton"]:visible').click()
await page.getByRole('heading', { name: /welcome/i }).waitFor()
console.log('signed in')

await page.getByRole('link', { name: 'Settings' }).first().click()
await page.getByRole('button', { name: 'Delete account' }).click()
const dialog = page.getByRole('alertdialog', { name: 'Delete your account?' })
await dialog.getByRole('button', { name: 'Cancel' }).click()
await dialog.waitFor({ state: 'hidden' })
console.log('cancel closes the dialog')

await page.getByRole('button', { name: 'Delete account' }).click()
const answer = page.waitForResponse((r) => r.url().endsWith('/account') && r.request().method() === 'DELETE')
await dialog.getByRole('button', { name: 'Delete account and notes' }).click()
console.log('DELETE /account answered', (await answer).status())
await page.getByRole('button', { name: /continue to secure sign-in/i }).waitFor()
console.log('signed out afterwards')
await browser.close()
