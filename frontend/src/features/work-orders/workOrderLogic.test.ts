import { describe, expect, it } from 'vitest'
import { calendarRows, change, column, fromField, isWaiting, nextStep, shortTime, toField } from './workOrderLogic'
import type { Board, LogEntry, WorkOrder } from './workOrderLogic'

const order = (over: Partial<WorkOrder>): WorkOrder => ({
  id: 'WO-0001', kind: 'offline_wash', state: 'draft', justification: '', created_at: null, recommendation_id: null,
  planned_start: null, planned_end: null, duration_h: 8, crew: null, approved: false, decided_by: null, request_id: null,
  sent_at: null, started_at: null, finished_at: null, reason: null, history: [], ...over,
})

describe('work orders', () => {
  it('groups by state and caps the done column', () => {
    const orders = Array.from({ length: 8 }, (_, i) => order({ id: `WO-${i}`, state: i < 7 ? 'done' : 'draft' }))
    expect(column(orders, 'done')).toHaveLength(5)
    expect(column(orders, 'draft').map((o) => o.id)).toEqual(['WO-7'])
  })

  it('says what comes next', () => {
    expect(nextStep(order({}))).toBe('Needs a start time.')
    expect(nextStep(order({ state: 'assigned' }))).toBe('Needs approval.')
    expect(nextStep(order({ state: 'assigned', approved: true, decided_by: 'Mo' }))).toMatch(/^Approved by Mo/)
    const sent = order({ state: 'assigned', approved: true, sent_at: '2026-01-05T07:00:00+00:00' })
    expect(nextStep(sent)).toMatch(/^Sent/)
    expect(isWaiting(sent)).toBe(false)
    expect(isWaiting(order({ state: 'planned' }))).toBe(true)
    expect(isWaiting(order({ state: 'done' }))).toBe(false)
  })

  it('puts a night job after midnight in the night it belongs to', () => {
    const board: Board = {
      now: null, log: [],
      crews: [{ name: 'B', state: 'available', work_order: null, next_start: null }],
      calendar: [
        { date: '2026-01-05', crew: 'B', status: 'on_shift', start: '2026-01-05T19:00:00+00:00', end: '2026-01-06T07:00:00+00:00' },
        { date: '2026-01-06', crew: 'B', status: 'on_shift', start: '2026-01-06T19:00:00+00:00', end: '2026-01-07T07:00:00+00:00' },
        { date: '2026-01-10', crew: 'B', status: 'off', start: null, end: null },
      ],
      orders: [
        order({ state: 'assigned', crew: 'B', planned_start: '2026-01-06T02:00:00+00:00' }),
        order({ id: 'x', state: 'cancelled', crew: 'B', planned_start: '2026-01-06T20:00:00+00:00' }),
      ],
    }
    expect(calendarRows(board)[0].cells.map((cell) => cell.jobs.length)).toEqual([1, 0, 0])
  })

  it('reads and writes times as UTC', () => {
    expect(shortTime('2026-01-05T07:00:00+00:00')).toMatch(/5 Jan 07:00$/)
    expect(shortTime(null)).toBe('—')
    expect(fromField(toField('2026-01-05T07:00:00+00:00'))).toBe('2026-01-05T07:00:00Z')
    expect(fromField('')).toBeNull()
  })

  it('shows a dash for a missing reading', () => {
    const entry = { before: { DWATT: 39.1 }, after: {} } as unknown as LogEntry
    expect(change(entry, 'DWATT', 2)).toBe('39.10 → —')
  })
})
