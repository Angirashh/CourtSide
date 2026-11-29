// One-off Playwright verification script for the mobile-reliability branch's 5 gaps.
// Not part of the app or CI -- run manually: node scripts/verify-mobile-reliability.mjs
// Points at the dev servers already running on :5173/:8000 (does not start its own).
import { chromium } from 'playwright'
import { mkdir } from 'node:fs/promises'

const BASE = 'http://127.0.0.1:5173'
const SHOT_DIR = '/tmp/mobile-reliability-screenshots'
await mkdir(SHOT_DIR, { recursive: true })

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 390, height: 844 } })
const page = await context.newPage()

const consoleErrors = []
page.on('console', (msg) => {
  if (msg.type() === 'error') consoleErrors.push(msg.text())
})
page.on('pageerror', (err) => consoleErrors.push(String(err)))

let failures = 0
function check(label, ok) {
  console.log(`${ok ? 'PASS' : 'FAIL'} - ${label}`)
  if (!ok) failures++
}

// 1. Failed request -> ErrorState -> Try again recovers.
{
  let blocked = true
  await page.route('**/api/v1/public/tournaments', (route) => {
    if (blocked) return route.fulfill({ status: 500, body: 'boom' })
    return route.continue()
  })
  await page.goto(`${BASE}/tournaments`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(500)
  const errorVisible = await page.getByText(/couldn.t load/i).isVisible().catch(() => false)
  const retryButton = page.getByRole('button', { name: /try again/i })
  const retryVisible = await retryButton.isVisible().catch(() => false)
  await page.screenshot({ path: `${SHOT_DIR}/1-error-state.png` })
  check('ErrorState renders on a failed request', errorVisible && retryVisible)

  blocked = false
  await retryButton.click()
  await page.waitForTimeout(1500)
  const stillError = await page.getByText(/couldn.t load/i).isVisible().catch(() => false)
  await page.screenshot({ path: `${SHOT_DIR}/2-error-state-recovered.png` })
  check('"Try again" recovers once the request succeeds', !stillError)
  await page.unroute('**/api/v1/public/tournaments')
}

// 2 & 3. Offline banner, cached data persists, back online + refetch.
{
  await page.goto(`${BASE}/tournaments`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(500)
  const cardCountBefore = await page.locator('[class*="grid"] a').count().catch(() => 0)

  await context.setOffline(true)
  await page.waitForTimeout(300)
  const offlineBannerVisible = await page.getByText(/you.re offline/i).isVisible().catch(() => false)
  const dataStillThere = (await page.locator('[class*="grid"] a').count().catch(() => 0)) >= cardCountBefore
  await page.screenshot({ path: `${SHOT_DIR}/3-offline-banner.png` })
  check('Offline banner appears', offlineBannerVisible)
  check('Cached tournament list stays visible while offline', dataStillThere)

  await context.setOffline(false)
  await page.waitForTimeout(300)
  const backOnlineVisible = await page.getByText(/back online/i).isVisible().catch(() => false)
  await page.screenshot({ path: `${SHOT_DIR}/4-back-online.png` })
  check('"Back online" shows on reconnect', backOnlineVisible)
  await page.waitForTimeout(2500)
  const bannerGone = !(await page.getByText(/back online/i).isVisible().catch(() => false))
  check('"Back online" message clears itself after a few seconds', bannerGone)
}

// 4. Manifest loads cleanly, no console errors.
{
  const manifestResponse = await page.goto(`${BASE}/manifest.webmanifest`)
  const manifestOk = manifestResponse && manifestResponse.ok()
  const manifestJson = await manifestResponse.json().catch(() => null)
  check('manifest.webmanifest returns 200 and parses as JSON', manifestOk && !!manifestJson?.name)

  // Earlier steps deliberately forced 500s via page.route; clear that noise before the clean-load check.
  consoleErrors.length = 0
  await page.goto(`${BASE}/`, { waitUntil: 'networkidle' })
  await page.waitForTimeout(1000)
  await page.screenshot({ path: `${SHOT_DIR}/5-landing-page.png` })
  const relevantErrors = consoleErrors.filter((e) => !/favicon|ERR_INTERNET_DISCONNECTED/i.test(e))
  check(`No unexpected console errors (${relevantErrors.length} found)`, relevantErrors.length === 0)
  if (relevantErrors.length) console.log(relevantErrors.slice(0, 10).join('\n'))
}

await browser.close()
console.log(`\n${failures === 0 ? 'ALL CHECKS PASSED' : `${failures} CHECK(S) FAILED`}`)
console.log(`Screenshots saved to ${SHOT_DIR}`)
process.exit(failures === 0 ? 0 : 1)
