import { describe, expect, it } from 'vitest'
import type { LiveHealth, LiveSnapshot, LiveTelemetry } from '../../types'
import { HISTORY, filterTone, healthTone, linkText, liveComponents, percent, reduceLive, siteSummary } from './liveLogic'
import type { LiveState } from './liveLogic'

const snapshot: LiveSnapshot = {
  asset_id: 'GT-01',
  connected: false,
  telemetry: [],
  health: [],
  recommendations: [{ id: 1, kind: 'offline_wash', justification: 'x', status: 'open' }],
  acks: [],
  simulator_only: true,
}

const telemetry = (seq: number): LiveTelemetry => ({ time: `t${seq}`, asset_id: 'GT-01', seq, status: 'running', tags: { DWATT: 40, FILTER_DP: 22 } })

const health: LiveHealth = {
  time: 't',
  status: 'updated',
  mean: { compressor_flow_delta: -0.005, compressor_efficiency_delta: -0.015, turbine_efficiency_delta: -0.04 },
  std: { compressor_flow_delta: 0.001, compressor_efficiency_delta: 0.002, turbine_efficiency_delta: 0.003 },
  parity_statistic: 1,
  alarm: null,
  excluded_sensors: [],
  reference: 'baseline',
  model_rev: 'rev',
}

describe('reduceLive', () => {
  it('says so when the bus goes down, and when a new run has no sample yet', () => {
    let state: LiveState = { snapshot: { ...snapshot, connected: true, telemetry: [telemetry(1)] }, link: 'open' }
    expect(linkText(state)).toBe('Receiving telemetry')
    state = reduceLive(state, { type: 'event', event: { type: 'connection', data: { connected: false } } })
    expect(state.snapshot?.telemetry).toHaveLength(1)
    expect(linkText(state)).toBe('No connection to the simulator')
    state = reduceLive(state, { type: 'event', event: { type: 'snapshot', data: { ...snapshot, connected: true } } })
    expect(linkText(state)).toBe('Waiting for the simulator')
    expect(linkText({ snapshot: null, link: 'open' })).toBe('Connecting')
  })

  const start: LiveState = { snapshot, link: 'open' }

  it('ignores events before the snapshot arrives', () => {
    const empty: LiveState = { snapshot: null, link: 'open' }
    expect(reduceLive(empty, { type: 'event', event: { type: 'telemetry', data: telemetry(1) } })).toBe(empty)
  })

  it('keeps a bounded telemetry history and marks the bus connected', () => {
    let state = start
    for (let seq = 0; seq < HISTORY + 5; seq += 1) state = reduceLive(state, { type: 'event', event: { type: 'telemetry', data: telemetry(seq) } })
    expect(state.snapshot?.telemetry).toHaveLength(HISTORY)
    expect(state.snapshot?.telemetry[0].seq).toBe(5)
    expect(state.snapshot?.connected).toBe(true)
  })

  it('updates a recommendation in place on a decision', () => {
    const state = reduceLive(start, { type: 'event', event: { type: 'decision', data: { id: 1, status: 'approved' } } })
    expect(state.snapshot?.recommendations[0].status).toBe('approved')
    const gone = reduceLive(start, { type: 'event', event: { type: 'decision', data: { id: 1, status: 'expired', reason: 'Already done.' } } })
    expect(gone.snapshot?.recommendations[0]).toMatchObject({ status: 'expired', reason: 'Already done.', kind: 'offline_wash' })
  })

  it('replaces a repeated recommendation and keeps newest first', () => {
    let state = reduceLive(start, { type: 'event', event: { type: 'recommendation', data: { id: 2, kind: 'filter_change', justification: 'y', status: 'open' } } })
    state = reduceLive(state, { type: 'event', event: { type: 'recommendation', data: { id: 1, kind: 'offline_wash', justification: 'z', status: 'open' } } })
    expect(state.snapshot?.recommendations.map((rec) => rec.id)).toEqual([2, 1])
    expect(state.snapshot?.recommendations[1].justification).toBe('z')
  })
})

describe('tones', () => {
  it('bands health deltas and filter pressure drop', () => {
    expect(healthTone(-0.005)).toBe('nominal')
    expect(healthTone(-0.015)).toBe('health_watch')
    expect(healthTone(-0.03)).toBe('health_alert')
    expect(filterTone(undefined)).toBe('nominal')
    expect(filterTone(12)).toBe('health_watch')
    expect(filterTone(20)).toBe('health_alert')
  })

  it('formats signed percentages with a true minus sign', () => {
    expect(percent(-0.0123)).toBe('−1.23 %')
    expect(percent(0.01, 1)).toBe('+1.0 %')
    expect(percent(-0.00001, 1)).toBe('0.0 %')
  })
})

describe('liveComponents', () => {
  it('maps the estimate onto the model sections', () => {
    const parts = liveComponents(health, telemetry(1))
    const byId = Object.fromEntries(parts.map((part) => [part.component_id, part]))
    expect(byId.inlet.status).toBe('health_alert')
    expect(byId.compressor.status).toBe('health_watch')
    expect(byId.turbine.status).toBe('health_alert')
    expect(byId.combustor.status_label).toBe('Not estimated')
    expect(byId.compressor.metrics[1].value).toBeCloseTo(-1.5)
    expect(byId.generator.metrics[0].value).toBe(40)
  })

  it('shows no metrics before the first estimate', () => {
    const parts = liveComponents(null, null)
    expect(parts.every((part) => part.status === 'nominal')).toBe(true)
    expect(parts.find((part) => part.component_id === 'compressor')?.metrics).toEqual([])
    const label = (id: string) => parts.find((part) => part.component_id === id)?.status_label
    expect([label('inlet'), label('compressor'), label('turbine')]).toEqual(['No reading yet', 'Not estimated yet', 'Not estimated yet'])
  })
})

describe('siteSummary', () => {
  const sample = (hour: number, amb: number): LiveTelemetry => ({
    time: new Date(Date.UTC(2026, 6, 1, 0) + hour * 3600 * 1000).toISOString(),
    asset_id: 'GT-01',
    seq: hour,
    status: 'running',
    tags: { AMB_T: amb, AMB_P: 0.995, CTIM: amb - 0.2 },
  })

  it('keeps only the last 24 hours for the range and trend', () => {
    const site = siteSummary([sample(0, 50), sample(10, 25), sample(20, 41), sample(30, 33)])
    expect(site?.ambientC).toBe(33)
    expect(site?.history.map((point) => point.value)).toEqual([25, 41, 33])
    expect(site?.minC).toBe(25)
    expect(site?.maxC).toBe(41)
    expect(site?.pressureBar).toBe(0.995)
  })

  it('is empty without ambient data', () => {
    expect(siteSummary([])).toBeNull()
  })
})
