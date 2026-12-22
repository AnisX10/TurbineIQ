import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'

const health = (time: string, flow: number, etaC: number, etaT: number) => ({
  time,
  status: 'updated',
  mean: { compressor_flow_delta: flow, compressor_efficiency_delta: etaC, turbine_efficiency_delta: etaT },
  std: { compressor_flow_delta: 0.001, compressor_efficiency_delta: 0.0015, turbine_efficiency_delta: 0.001 },
  parity_statistic: 1.2,
  alarm: null,
  excluded_sensors: [],
  reference: 'baseline 2026-01-01',
  model_rev: 'tespy-offdesign rev test',
})

const snapshot = {
  asset_id: 'GT-6B03-01',
  connected: true,
  telemetry: [{ time: '2026-03-01T10:00:00Z', asset_id: 'GT-6B03-01', seq: 9, status: 'running', tags: { DWATT: 38.42, TTXM: 548.3, CPD: 11.21, FILTER_DP: 13.4, FUEL_FLOW: 2.71, AMB_T: 41.7, AMB_P: 0.995, CTIM: 41.5 } }],
  health: [
    health('2026-03-01T06:00:00Z', -0.002, -0.004, -0.001),
    health('2026-03-01T08:00:00Z', -0.004, -0.009, -0.002),
    health('2026-03-01T10:00:00Z', -0.006, -0.014, -0.002),
  ],
  recommendations: [{ id: 7, kind: 'offline_wash', justification: 'Recoverable loss has reached the wash cost.', status: 'open' }],
  acks: [],
  grid: {
    available: true, synthetic: true, time: '2026-03-01T10:00:00Z', unit_status: 'running',
    breakers: { generator: 'closed', line: 'closed' },
    frequency_hz: 49.62, hv_bus_kv: 131.8, export_mw: 38.2, export_mvar: 15.9, transformer_oil_c: 74.3,
    events: [
      { id: 'frequency_dip-1', kind: 'frequency_dip', label: 'Low grid frequency', detail: '49.62 Hz, nominal 50 Hz.', started_at: '2026-03-01T10:00:00Z', ended_at: null, active: true },
      { id: 'line_trip-1', kind: 'line_trip', label: 'Line out', detail: 'The outgoing line is open and the unit cannot export.', started_at: '2026-02-28T02:00:00Z', ended_at: '2026-02-28T14:00:00Z', active: false },
    ],
  },
  simulator_only: true,
}

async function openLive(page: Page) {
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok', live_twin: true } }))
  await page.routeWebSocket(/\/api\/live\/stream$/, (ws) => {
    ws.send(JSON.stringify({ type: 'snapshot', data: snapshot }))
  })
  await page.goto('/#/live')
  await page.locator('.live-health-rows').waitFor()
}

test('without the live bridge the page explains how to start it', async ({ page }) => {
  await page.goto('/#/live')
  await expect(page.getByRole('heading', { name: 'Start the live twin' })).toBeVisible()
  await expect(page.getByText('TURBINEIQ_LIVE=1', { exact: false })).toBeVisible()
  await expect(page.getByText(/plant simulator only/).first()).toBeVisible()
})

test('live page shows measured values, health, trend and an open recommendation', async ({ page }) => {
  await openLive(page)
  await expect(page.locator('.kpi-row')).toContainText('38.42')
  await expect(page.locator('.live-health-rows')).toContainText('−1.40 %')
  await expect(page.getByText('Receiving telemetry')).toBeVisible()
  await expect(page.locator('.site-panel')).toContainText('41.7')
  await expect(page.locator('.site-panel')).toContainText('hot inland desert')
  await expect(page.locator('.live-trend svg')).toBeVisible()
  const approve = page.getByRole('button', { name: /Approve \(simulator\)/ })
  await expect(approve).toBeDisabled()
  await page.getByLabel('Decided by').fill('Test Engineer')
  await expect(approve).toBeEnabled()
})

test('approving posts the decision with the name to the simulator endpoint', async ({ page }) => {
  let body: unknown = null
  await page.route('**/api/live/recommendations/7/approve', async (route) => {
    body = route.request().postDataJSON()
    await route.fulfill({ json: { id: 7, status: 'approved', kind: 'offline_wash', target: 'simulator' } })
  })
  await openLive(page)
  await page.getByLabel('Decided by').fill('Test Engineer')
  await page.getByRole('button', { name: /Approve \(simulator\)/ }).click()
  await expect.poll(() => body).toEqual({ decided_by: 'Test Engineer' })
})

test('live page passes axe in both themes and has no horizontal scroll at 320px', async ({ browser }) => {
  for (const theme of ['light', 'dark'] as const) {
    const context = await browser.newContext({ colorScheme: theme })
    const page = await context.newPage()
    await openLive(page)
    const results = await new AxeBuilder({ page }).exclude('canvas').analyze()
    expect(results.violations.map((violation) => violation.id)).toEqual([])
    await page.setViewportSize({ width: 320, height: 800 })
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
    await context.close()
  }
})

test('switchyard panel follows the grid messages on the stream', async ({ page }) => {
  let push: (data: object) => void = () => {}
  await page.route('**/api/health', (route) => route.fulfill({ json: { status: 'ok', live_twin: true } }))
  await page.routeWebSocket(/\/api\/live\/stream$/, (ws) => {
    push = (data) => ws.send(JSON.stringify({ type: 'grid', data }))
    ws.send(JSON.stringify({ type: 'snapshot', data: snapshot }))
  })
  await page.goto('/#/live')
  const yard = page.locator('.yard-panel')
  await expect(yard).toContainText('49.62')
  await expect(yard.locator('.yard-banner')).toHaveText('Low grid frequency')
  await expect(yard).toContainText('Synthetic')
  push({ ...snapshot.grid, breakers: { generator: 'open', line: 'open' }, frequency_hz: null, hv_bus_kv: 0, export_mw: 0, events: [] })
  await expect(yard.getByRole('img')).toHaveAccessibleName(/line breaker open/)
  await expect(yard.locator('.yard-banner')).toHaveCount(0)
})

test('worksite view ties each asset to live values and opens the turbine', async ({ page }) => {
  await openLive(page)
  const assets = page.getByRole('group', { name: 'Worksite assets' })
  await expect(page.locator('.worksite-detail')).toContainText('Gas turbine package')
  await assets.getByRole('button', { name: 'Exhaust stack' }).click()
  await expect(page.locator('.worksite-detail')).toContainText('548.3 °C')
  await assets.getByRole('button', { name: 'Weather mast' }).click()
  await expect(page.locator('.worksite-detail')).toContainText('41.7 °C')
  await assets.getByRole('button', { name: 'Gas turbine package' }).click()
  await page.getByRole('button', { name: 'Open the turbine in 3D' }).click()
  await expect(page.getByRole('heading', { name: 'Stage' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Turbine', exact: true })).toHaveAttribute('aria-pressed', 'true')
})
