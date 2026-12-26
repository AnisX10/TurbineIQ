import { describe, expect, it } from 'vitest'
import { commandLabel, gridEventRequest, hours, progress, reduceTraining, signedUsd, usd } from './trainingLogic'
import type { Debrief, TraineeView, TrainingState } from './trainingLogic'

const view = (session_id: string, elapsed_h = 1): TraineeView => ({
  type: 'state',
  session_id,
  scenario: { id: 's', title: 'S', teaching_point: 'p', briefing: 'b', duration_h: 4, advisor: 'hidden' },
  trainee: 'Ana',
  state: 'running',
  speed: 240,
  clock: { time: 't', elapsed_h, remaining_h: 4 - elapsed_h, end: 'e' },
  notices: [],
  dispatch_mw: null,
  price_multiplier: 1,
  cost_of_waiting: {},
})

const empty: TrainingState = { snapshot: null, link: 'connecting' }

describe('reduceTraining', () => {
  it('keeps the latest trainee and instructor views', () => {
    let state = reduceTraining(empty, { type: 'event', event: { type: 'trainee', data: view('a') } })
    expect(state.snapshot?.trainee?.session_id).toBe('a')
    state = reduceTraining(state, { type: 'event', event: { type: 'instructor', data: { type: 'reply' } } })
    expect(state.snapshot?.instructor).toBeNull()
  })

  it('stores a debrief and clears it when a new session starts', () => {
    const debrief = { verdict: 'ok' } as Debrief
    let state = reduceTraining(empty, { type: 'event', event: { type: 'trainee', data: view('a') } })
    state = reduceTraining(state, { type: 'event', event: { type: 'trainee', data: { type: 'debrief', debrief } } })
    expect(state.snapshot?.debrief?.verdict).toBe('ok')
    state = reduceTraining(state, { type: 'event', event: { type: 'trainee', data: view('a', 2) } })
    expect(state.snapshot?.debrief).not.toBeNull()
    state = reduceTraining(state, { type: 'event', event: { type: 'trainee', data: view('b') } })
    expect(state.snapshot?.debrief).toBeNull()
  })

  it('tracks the bus connection', () => {
    let state = reduceTraining(empty, { type: 'event', event: { type: 'trainee', data: view('a') } })
    state = reduceTraining(state, { type: 'event', event: { type: 'connection', data: { connected: false } } })
    expect(state.snapshot?.connected).toBe(false)
    expect(state.snapshot?.trainee?.session_id).toBe('a')
  })

  it('tracks the link', () => {
    expect(reduceTraining(empty, { type: 'link', link: 'open' }).link).toBe('open')
  })
})

describe('formatting', () => {
  it('formats money, hours and commands', () => {
    expect(usd(-1234.4)).toBe('-1,234 USD')
    expect(usd(null)).toBe('-')
    expect(signedUsd(500)).toBe('+500 USD')
    expect(signedUsd(-2500)).toBe('-2,500 USD')
    expect(signedUsd(0)).toBe('0 USD')
    expect(signedUsd(-0.4)).toBe('0 USD')
    expect(hours(2.5)).toBe('2 h 30')
    expect(hours(3)).toBe('3 h')
    expect(hours(1.999)).toBe('2 h')
    expect(hours(0.25)).toBe('0 h 15')
    expect(commandLabel('load_setpoint', 40)).toBe('Load set point 40 MW')
    expect(commandLabel('offline_wash')).toBe('Offline wash')
    expect(progress(view('a', 1))).toBe(0.25)
    expect(progress(null)).toBe(0)
  })
})

describe('gridEventRequest', () => {
  it('turns the form into signed, per-unit values', () => {
    expect(gridEventRequest('frequency_dip', '1', '0.4')).toEqual({ kind: 'frequency_dip', duration_h: 1, offset_hz: -0.4 })
    expect(gridEventRequest('high_frequency', '0.5', '0.3', ' Watch it ')).toEqual({ kind: 'high_frequency', duration_h: 0.5, offset_hz: 0.3, text: 'Watch it' })
    expect(gridEventRequest('voltage_sag', '1', '12')).toEqual({ kind: 'voltage_sag', duration_h: 1, depth_pu: 0.12 })
    expect(gridEventRequest('line_trip', '12', '')).toEqual({ kind: 'line_trip', duration_h: 12 })
  })

  it('refuses missing and out-of-range numbers', () => {
    expect(gridEventRequest('line_trip', '', '')).toBeNull()
    expect(gridEventRequest('line_trip', '73', '')).toBeNull()
    expect(gridEventRequest('frequency_dip', '1', '-0.4')).toBeNull()
    expect(gridEventRequest('frequency_dip', '1', '1.6')).toBeNull()
    expect(gridEventRequest('voltage_sag', '1', 'deep')).toBeNull()
  })
})
