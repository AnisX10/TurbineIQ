// Work order board from /api/live/work-orders: types, grouping and formatting. Times are simulated, in UTC.

export type OrderState = 'draft' | 'planned' | 'assigned' | 'in_progress' | 'done' | 'cancelled'
export type JobKind = 'offline_wash' | 'filter_change'

export interface WorkOrder {
  id: string
  kind: JobKind
  state: OrderState
  justification: string
  created_at: string | null
  recommendation_id: number | null
  planned_start: string | null
  planned_end: string | null
  duration_h: number
  crew: string | null
  approved: boolean
  decided_by: string | null
  request_id: string | null
  sent_at: string | null
  started_at: string | null
  finished_at: string | null
  reason: string | null
  history: Array<{ at: string | null; what: string; by: string | null }>
}

export interface CrewStatus {
  name: string
  state: 'available' | 'working' | 'off_shift' | 'absent'
  work_order: string | null
  next_start: string | null
}

export interface CalendarShift {
  date: string
  crew: string
  status: 'on_shift' | 'absent' | 'off'
  start: string | null
  end: string | null
}

export interface LogEntry {
  kind: JobKind
  cause: 'planned' | 'trip'
  crew: string
  work_order: string | null
  started_at: string
  finished_at: string | null
  waited_h: number
  before: Record<string, number>
  after: Record<string, number>
}

export interface Board {
  now: string | null
  orders: WorkOrder[]
  crews: CrewStatus[]
  calendar: CalendarShift[]
  log: LogEntry[]
}

export const COLUMNS: Array<{ state: OrderState; label: string; empty: string }> = [
  { state: 'draft', label: 'Draft', empty: 'Advice from the twin lands here.' },
  { state: 'planned', label: 'Planned', empty: 'Jobs with a start time.' },
  { state: 'assigned', label: 'Assigned', empty: 'Jobs with a crew.' },
  { state: 'in_progress', label: 'In progress', empty: 'The unit is not down for a job.' },
  { state: 'done', label: 'Done', empty: 'Nothing finished yet.' },
]

export const SHOWN_DONE = 5

/** Orders of one column, newest first; done jobs are capped (the log has them all). */
export function column(orders: WorkOrder[], state: OrderState): WorkOrder[] {
  const found = orders.filter((order) => order.state === state)
  return state === 'done' ? found.slice(0, SHOWN_DONE) : found
}

export function isWaiting(order: WorkOrder): boolean {
  return (order.state === 'draft' || order.state === 'planned' || order.state === 'assigned') && order.sent_at === null
}

/** What happens next with a job, in one line. */
export function nextStep(order: WorkOrder): string {
  if (order.sent_at) return 'Sent. Waiting for the plant simulator to answer.'
  if (order.state === 'draft') return 'Needs a start time.'
  if (order.state === 'planned') return 'Needs a crew.'
  if (order.state === 'assigned') {
    return order.approved
      ? `Approved by ${order.decided_by ?? 'a person'}. Starts when simulated time reaches the slot.`
      : 'Needs approval.'
  }
  if (order.state === 'in_progress') return 'The unit is off line for this job.'
  return ''
}

export function shortTime(value: string | null): string {
  if (!value) return '—'
  return `${new Date(value).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' })} ${value.slice(11, 16)}`
}

export function dayLabel(date: string): string {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', timeZone: 'UTC' })
}

/** Value for a datetime-local field, which this page reads as UTC. */
export function toField(value: string | null): string {
  return value ? value.slice(0, 16) : ''
}

export function fromField(value: string): string | null {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value) ? `${value}:00Z` : null
}

export interface CalendarRow {
  crew: string
  cells: Array<{ shift: CalendarShift; jobs: WorkOrder[] }>
}

function jobStart(order: WorkOrder): string | null {
  return order.started_at ?? order.planned_start
}

/** One row per crew. A job sits in the shift it starts in, so a night job after midnight stays with its night. */
export function calendarRows(board: Board): CalendarRow[] {
  const booked = board.orders.filter((order) => order.crew && (order.state === 'assigned' || order.state === 'in_progress' || order.state === 'done'))
  return board.crews.map(({ name }) => ({
    crew: name,
    cells: board.calendar.filter((shift) => shift.crew === name).map((shift) => ({
      shift,
      jobs: booked.filter((order) => {
        const start = jobStart(order)
        if (order.crew !== name || !start || !shift.start || !shift.end) return false
        return Date.parse(shift.start) <= Date.parse(start) && Date.parse(start) < Date.parse(shift.end)
      }),
    })),
  }))
}

/** "39.10 → 41.02", or a dash where a reading is missing. */
export function change(entry: LogEntry, tag: string, digits: number): string {
  const show = (value: number | undefined) => (value === undefined ? '—' : value.toFixed(digits))
  return `${show(entry.before[tag])} → ${show(entry.after[tag])}`
}
