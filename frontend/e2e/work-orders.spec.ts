import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const order = (over: object) => ({
  id: 'WO-0002', kind: 'offline_wash', state: 'draft', justification: 'Recoverable loss has reached the wash cost.', created_at: '2026-01-05T04:00:00+00:00',
  recommendation_id: 7, planned_start: null, planned_end: null, duration_h: 8, crew: null, approved: false, decided_by: null, request_id: null,
  sent_at: null, started_at: null, finished_at: null, reason: null, history: [], ...over,
})

const day = (n: number) => `2026-01-${String(n).padStart(2, '0')}`
const board = {
  now: '2026-01-05T04:00:00+00:00',
  orders: [
    order({}),
    order({ id: 'WO-0001', kind: 'filter_change', state: 'assigned', duration_h: 4, crew: 'Crew A', recommendation_id: null, planned_start: '2026-01-06T07:00:00+00:00' }),
  ],
  crews: [{ name: 'Crew A', state: 'off_shift', work_order: null, next_start: '2026-01-05T07:00:00+00:00' }],
  calendar: Array.from({ length: 14 }, (_, i) => ({
    date: day(5 + i), crew: 'Crew A', status: i % 7 > 4 ? 'off' : i === 2 ? 'absent' : 'on_shift',
    start: i % 7 > 4 ? null : `${day(5 + i)}T07:00:00+00:00`, end: i % 7 > 4 ? null : `${day(5 + i)}T19:00:00+00:00`,
  })),
  log: [{
    kind: 'offline_wash', cause: 'planned', crew: 'Crew A', work_order: 'WO-0000', started_at: '2025-12-01T07:00:00+00:00', finished_at: '2025-12-01T15:15:00+00:00', waited_h: 0,
    before: { DWATT: 41.02, heat_rate_kj_kwh: 10900, FILTER_DP: 6.1, AMB_T: 12 }, after: { DWATT: 42.3, heat_rate_kj_kwh: 10750, FILTER_DP: 6.1, AMB_T: 19 },
  }],
  synthetic: true, simulator_only: true,
}

async function openBoard(page: Page) {
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok', live_twin: true } }))
  await page.route('**/api/live/work-orders', (route) => route.fulfill({ json: board }))
  await page.goto('/#/work-orders')
  await page.locator('.work-board').waitFor()
}

test('without the live twin the page says what it needs', async ({ page }) => {
  await page.goto('/#/work-orders')
  await expect(page.getByRole('heading', { name: 'Work orders need the live twin' })).toBeVisible()
})

test('a draft is planned with the name, and a refusal is shown on the card', async ({ page }) => {
  const sent: unknown[] = []
  await page.route('**/api/live/work-orders/WO-0002/plan', async (route) => {
    sent.push(route.request().postDataJSON())
    await route.fulfill({ status: 409, json: { detail: 'the unit is booked for WO-0001 at that time' } })
  })
  await openBoard(page)
  const card = page.getByRole('region', { name: 'Draft' }).getByRole('article')
  const plan = card.getByRole('button', { name: 'Next free slot' })
  await expect(plan).toBeDisabled()
  await page.getByLabel('Your name').fill('Test Engineer')
  await plan.click()
  await expect(card.getByRole('alert')).toHaveText('the unit is booked for WO-0001 at that time')
  await card.getByText('Choose the start').click()
  await card.getByLabel('Start, simulated UTC').fill('2026-01-07T08:00')
  await card.getByRole('button', { name: 'Plan', exact: true }).click()
  await expect.poll(() => sent).toEqual([{ decided_by: 'Test Engineer' }, { decided_by: 'Test Engineer', start: '2026-01-07T08:00:00Z' }])
})

test('the calendar and the log show the jobs', async ({ page }) => {
  await openBoard(page)
  await expect(page.locator('.work-calendar .work-job')).toHaveText(/WO-0001\s*Filter 07:00/)
  await expect(page.locator('.work-calendar')).toContainText('Absent')
  await expect(page.locator('.work-log')).toContainText('41.02 → 42.30')
})

test('work orders pass axe in both themes and have no horizontal scroll at 320px', async ({ browser }) => {
  for (const colorScheme of ['light', 'dark'] as const) {
    const context = await browser.newContext({ colorScheme })
    const page = await context.newPage()
    await openBoard(page)
    const results = await new AxeBuilder({ page }).analyze()
    expect(results.violations.map((violation) => violation.id)).toEqual([])
    await page.setViewportSize({ width: 320, height: 800 })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    await context.close()
  }
})
