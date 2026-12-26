// Training session views from /api/training: types, the stream reducer and formatting.

export interface ScenarioCard {
  id: string
  title: string
  teaching_point: string
  briefing: string
  start: string
  duration_h: number
  step_minutes: number
  speed: number
  advisor: 'hidden' | 'shown'
  events: Array<{ id: string; kind: string; at_h: number; text: string }>
  placeholder_economics: boolean
}

export interface Notice {
  at_h: number
  time: string
  text: string
  source: string
  kind: string
  event?: string
}

export interface Advice {
  at_h: number
  time: string
  kind: string
  text: string
}

export interface CostTrack {
  loss_rate_usd_h: number
  loss_since_last_usd: number
  action_cost_usd: number
}

export interface CostOfWaiting {
  wash?: CostTrack
  filter?: CostTrack
  placeholder_economics?: boolean
}

export interface TraineeView {
  type: 'state'
  session_id: string
  scenario: { id: string; title: string; teaching_point: string; briefing: string; duration_h: number; advisor: string }
  trainee: string
  state: 'ready' | 'running' | 'paused' | 'ended'
  speed: number
  clock: { time: string; elapsed_h: number; remaining_h: number; end: string }
  notices: Notice[]
  dispatch_mw: number | null
  price_multiplier: number
  cost_of_waiting: CostOfWaiting
  advice?: Advice[]
  debrief?: 'pending' | 'failed'
}

export interface TraineeAction {
  at_h: number
  time: string
  command: string
  mw: number | null
  accepted: boolean
  reason: string
  source: string
}

export interface InstructorView {
  type: 'instructor'
  session_id: string
  state: string
  standard: boolean
  truth: {
    status: string
    fouling_flow: number
    fouling_efficiency: number
    filter_dp_mbar: number
    filter_dp_measured_mbar: number | null
    sensor_faults: string[]
    active_events: string[]
  }
  shadow: { advice: Advice[]; cost_of_waiting: CostOfWaiting }
  ledger: { net_usd: number; trips: number; washes: number; filter_changes: number; offline_h: number }
  actions: TraineeAction[]
  pending_events: Array<{ id: string; kind: string; at_h: number }>
  injected: Array<{ event: string; at_h: number; by: string }>
  debrief_error?: string | null
}

export interface DebriefRun {
  label: string
  total_usd: number
  session: { trips: number; washes: number; filter_changes: number; offline_h: number }
  actions: TraineeAction[]
  note: string
}

export interface Debrief {
  session_id?: string
  trainee?: string
  standard?: boolean
  /** Hours played when the instructor ended the session early; null when it ran to its end. */
  ended_early_h?: number | null
  scenario: ScenarioCard
  verdict: string
  teaching_point: string
  runs: Record<string, DebriefRun>
  labels: Record<string, string>
  delta_usd: Record<string, number>
  trips: number
  dispatch_met: number | null
  timeline: Array<{ at_h: number; who: string; what: string }>
  tail_days: number
  placeholder_economics: boolean
  limits: string
}

export interface TrainingSnapshot {
  asset_id: string
  connected: boolean
  trainee: TraineeView | null
  instructor?: InstructorView | null
  debrief: Debrief | null
}

export type TrainingEvent =
  | { type: 'snapshot'; data: TrainingSnapshot }
  | { type: 'trainee'; data: TraineeView | { type: 'debrief'; debrief: Debrief } }
  | { type: 'connection'; data: { connected: boolean } }
  | { type: 'instructor'; data: InstructorView | { type: 'debrief'; debrief: Debrief } | { type: string } }

export interface TrainingState {
  snapshot: TrainingSnapshot | null
  link: 'connecting' | 'open' | 'closed'
}

export type TrainingAction =
  | { type: 'link'; link: TrainingState['link'] }
  | { type: 'event'; event: TrainingEvent }

export function reduceTraining(state: TrainingState, action: TrainingAction): TrainingState {
  if (action.type === 'link') return { ...state, link: action.link }
  const { event } = action
  if (event.type === 'snapshot') return { ...state, snapshot: event.data }
  const base: TrainingSnapshot = state.snapshot ?? { asset_id: '', connected: true, trainee: null, instructor: null, debrief: null }
  if (event.type === 'connection') return { ...state, snapshot: { ...base, connected: event.data.connected } }
  const data = event.data as { type?: string; debrief?: Debrief }
  if (data.type === 'debrief' && data.debrief) return { ...state, snapshot: { ...base, debrief: data.debrief } }
  if (event.type === 'trainee' && data.type === 'state') {
    const view = event.data as TraineeView
    // A new session clears the last debrief.
    const debrief = base.trainee && base.trainee.session_id !== view.session_id ? null : base.debrief
    return { ...state, snapshot: { ...base, trainee: view, debrief } }
  }
  if (event.type === 'instructor' && data.type === 'instructor') {
    return { ...state, snapshot: { ...base, instructor: event.data as InstructorView } }
  }
  return state
}

export type GridEventKind = 'frequency_dip' | 'high_frequency' | 'voltage_sag' | 'line_trip'

export interface GridEventRequest {
  kind: GridEventKind
  duration_h: number
  offset_hz?: number
  depth_pu?: number
  text?: string
}

// Limits as in plant/grid.py and the training API; the runner has the last word.
export const MAX_GRID_EVENT_H = 72
export const GRID_EVENTS: Record<GridEventKind, { label: string; size?: { label: string; max: number; initial: string } }> = {
  frequency_dip: { label: 'Frequency dip', size: { label: 'Drop, Hz', max: 1.5, initial: '0.4' } },
  high_frequency: { label: 'High frequency', size: { label: 'Rise, Hz', max: 1.5, initial: '0.3' } },
  voltage_sag: { label: 'Voltage sag', size: { label: 'Depth, %', max: 50, initial: '12' } },
  line_trip: { label: 'Line trip' },
}

/** The request for the instructor's form, or null while a number is missing or out of range. */
export function gridEventRequest(kind: GridEventKind, duration: string, size: string, text = ''): GridEventRequest | null {
  const duration_h = duration.trim() ? Number(duration) : NaN
  if (!(duration_h > 0 && duration_h <= MAX_GRID_EVENT_H)) return null
  const request: GridEventRequest = { kind, duration_h }
  if (text.trim()) request.text = text.trim()
  const spec = GRID_EVENTS[kind].size
  if (!spec) return request
  const value = size.trim() ? Number(size) : NaN
  if (!(value > 0 && value <= spec.max)) return null
  if (kind === 'voltage_sag') return { ...request, depth_pu: value / 100 }
  return { ...request, offset_hz: kind === 'frequency_dip' ? -value : value }
}

export function usd(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '-'
  const sign = value < 0 ? '-' : ''
  return `${sign}${Math.abs(Math.round(value)).toLocaleString('en-US')} USD`
}

export function signedUsd(value: number): string {
  const rounded = Math.round(value)
  return `${rounded > 0 ? '+' : rounded < 0 ? '-' : ''}${Math.abs(rounded).toLocaleString('en-US')} USD`
}

export function hours(value: number): string {
  if (!Number.isFinite(value)) return '-'
  const total = Math.round(value * 60) // whole minutes first, or 1.999 h reads "1 h 60"
  const whole = Math.floor(total / 60)
  const minutes = total - whole * 60
  return minutes === 0 ? `${whole} h` : `${whole} h ${String(minutes).padStart(2, '0')}`
}

export function percentOf(value: number): string {
  return `${(value * 100).toFixed(1)} %`
}

const COMMANDS: Record<string, string> = {
  offline_wash: 'Offline wash',
  filter_change: 'Filter change',
  base_load: 'Base load',
  load_setpoint: 'Load set point',
}

export function commandLabel(command: string, mw?: number | null): string {
  const label = COMMANDS[command] ?? command
  return mw !== null && mw !== undefined ? `${label} ${mw} MW` : label
}

export function progress(view: TraineeView | null): number {
  if (!view || view.scenario.duration_h <= 0) return 0
  return Math.min(1, Math.max(0, view.clock.elapsed_h / view.scenario.duration_h))
}
