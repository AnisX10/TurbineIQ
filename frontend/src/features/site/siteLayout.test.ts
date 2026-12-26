import { describe, expect, it } from 'vitest'
import type { LiveHealth, LiveTelemetry } from '../../types'
import { SITE_ASSET_ORDER, siteAssets, sunState } from './siteLayout'

const latest: LiveTelemetry = {
  time: '2026-07-19T15:00:00Z',
  asset_id: 'GT-01',
  seq: 1,
  status: 'running',
  tags: { FILTER_DP: 21, TTXM: 561.2, DWATT: 38.4, FUEL_FLOW: 2.7, AMB_T: 43.1, AMB_P: 0.993, CPD: 11.9 },
}

const health: LiveHealth = {
  time: latest.time,
  status: 'updated',
  mean: { compressor_flow_delta: -0.012, compressor_efficiency_delta: -0.004, turbine_efficiency_delta: -0.001 },
  std: { compressor_flow_delta: 0.001, compressor_efficiency_delta: 0.001, turbine_efficiency_delta: 0.001 },
  parity_statistic: 1,
  alarm: { statistic: 6.2, suspect: null, bias_estimate: null, fit_ratio: null },
  excluded_sensors: [],
  reference: 'baseline',
  model_rev: 'rev',
}

describe('siteAssets', () => {
  const byId = Object.fromEntries(siteAssets(latest, health, true).map((asset) => [asset.id, asset]))

  it('lists every asset once, in a fixed order', () => {
    expect(siteAssets(latest, health, true).map((asset) => asset.id)).toEqual(SITE_ASSET_ORDER)
  })

  it('colours assets from the twin: filter from ΔP, package from health, control room from the sensor alarm', () => {
    expect(byId.filter_house.tone).toBe('health_alert')
    expect(byId.gas_turbine.tone).toBe('health_watch')
    expect(byId.control_room.tone).toBe('health_alert')
    expect(byId.control_room.status).toBe('Sensor check failed')
    expect(byId.generator.tone).toBe('nominal')
  })

  it('puts the live tag first so the scene label shows it', () => {
    expect(byId.exhaust_stack.values[0].value).toBe('561.2 °C')
    expect(byId.met_mast.values[0].value).toBe('43.1 °C')
    expect(byId.filter_house.values[0]).toEqual({ label: 'FILTER_DP', value: '21.0 mbar', tag: 'FILTER_DP' })
  })

  it('says when the unit is not running or there is no data', () => {
    const tripped = siteAssets({ ...latest, status: 'offline_wash' }, null, false)
    expect(tripped.find((asset) => asset.id === 'exhaust_stack')?.status).toBe('No flow')
    expect(tripped.find((asset) => asset.id === 'generator')?.status).toBe('Not running (offline wash)')
    expect(siteAssets(null, null, false).find((asset) => asset.id === 'generator')?.values).toEqual([])
  })

  it('claims nothing about an asset before the first sample', () => {
    const empty = siteAssets(null, null, false)
    const equipment = empty.filter((asset) => asset.id !== 'control_room')
    expect(new Set(equipment.map((asset) => asset.status))).toEqual(new Set(['No reading yet']))
    expect(empty.find((asset) => asset.id === 'control_room')?.status).toBe('No live data')
  })
})

describe('sunState', () => {
  it('is day at 15:00 and night at 03:00 solar time', () => {
    expect(sunState('2026-07-19T15:00:00Z').daylight).toBe(1)
    expect(sunState('2026-07-19T03:00:00Z').daylight).toBe(0)
    expect(sunState('2026-07-19T03:00:00Z').label).toBe('03:00 solar time · night')
  })
})
