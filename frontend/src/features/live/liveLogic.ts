import type {
  LiveEvent,
  LiveHealth,
  LiveSnapshot,
  LiveTelemetry,
  TwinComponentState,
  TwinMetric,
} from '../../types'

export const HISTORY = 500

// Display bands only; the advisor decides on cost, not on these.
export const WATCH_DELTA = -0.01
export const ALERT_DELTA = -0.03
export const FILTER_WATCH_MBAR = 12
export const FILTER_ALERT_MBAR = 20

export const HEALTH_LABELS: Record<string, string> = {
  compressor_flow_delta: 'Compressor flow',
  compressor_efficiency_delta: 'Compressor efficiency',
  turbine_efficiency_delta: 'Turbine efficiency',
}

export const TAG_TILES: { tag: string; label: string; unit: string; digits: number }[] = [
  { tag: 'DWATT', label: 'Generator output', unit: 'MW', digits: 2 },
  { tag: 'TTXM', label: 'Exhaust temperature', unit: '°C', digits: 1 },
  { tag: 'CPD', label: 'Compressor discharge', unit: 'bar a', digits: 2 },
  { tag: 'FILTER_DP', label: 'Inlet filter ΔP', unit: 'mbar', digits: 1 },
]

export type Link = 'connecting' | 'open' | 'closed'
export type HealthTone = 'nominal' | 'health_watch' | 'health_alert'

export interface LiveState {
  snapshot: LiveSnapshot | null
  link: Link
}

export type LiveAction = { type: 'event'; event: LiveEvent } | { type: 'link'; link: Link }

function keep<T>(items: T[], item: T): T[] {
  const next = [...items, item]
  return next.length > HISTORY ? next.slice(next.length - HISTORY) : next
}

export function reduceLive(state: LiveState, action: LiveAction): LiveState {
  if (action.type === 'link') return { ...state, link: action.link }
  const { event } = action
  if (event.type === 'snapshot') return { ...state, snapshot: event.data }
  const snap = state.snapshot
  if (!snap) return state
  switch (event.type) {
    case 'telemetry':
      return { ...state, snapshot: { ...snap, connected: true, telemetry: keep(snap.telemetry, event.data) } }
    case 'health':
      return { ...state, snapshot: { ...snap, health: keep(snap.health, event.data) } }
    case 'recommendation': {
      const others = snap.recommendations.filter((rec) => rec.id !== event.data.id)
      return { ...state, snapshot: { ...snap, recommendations: [event.data, ...others].sort((a, b) => b.id - a.id) } }
    }
    case 'decision':
      return {
        ...state,
        snapshot: {
          ...snap,
          recommendations: snap.recommendations.map((rec) => (rec.id === event.data.id ? { ...rec, status: event.data.status } : rec)),
        },
      }
    case 'ack':
      return { ...state, snapshot: { ...snap, acks: [...snap.acks, event.data].slice(-50) } }
    case 'connection':
      return { ...state, snapshot: { ...snap, connected: event.data.connected } }
    case 'grid':
      return { ...state, snapshot: { ...snap, grid: event.data } }
    default:
      return state
  }
}

/** What the page can say about its data: the stream to the API, then the API's link to the plant. */
export function linkText({ snapshot, link }: LiveState): string {
  if (link === 'closed') return 'Stream closed, retrying'
  if (link === 'connecting' || !snapshot) return 'Connecting'
  if (!snapshot.connected) return 'No connection to the simulator'
  return snapshot.telemetry.length > 0 ? 'Receiving telemetry' : 'Waiting for the simulator'
}

export function healthTone(delta: number): HealthTone {
  if (delta <= ALERT_DELTA) return 'health_alert'
  if (delta <= WATCH_DELTA) return 'health_watch'
  return 'nominal'
}

export function filterTone(dp: number | undefined): HealthTone {
  if (dp === undefined) return 'nominal'
  if (dp >= FILTER_ALERT_MBAR) return 'health_alert'
  if (dp >= FILTER_WATCH_MBAR) return 'health_watch'
  return 'nominal'
}

export const TONE_LABEL: Record<HealthTone, string> = {
  nominal: 'Within display band',
  health_watch: 'Degrading',
  health_alert: 'Strongly degraded',
}

export function percent(value: number, digits = 2): string {
  const shown = Math.abs(value * 100).toFixed(digits)
  if (Number(shown) === 0) return `${shown} %`
  return `${value > 0 ? '+' : '−'}${shown} %`
}

function healthMetric(health: LiveHealth, key: string): TwinMetric {
  return {
    key,
    label: HEALTH_LABELS[key],
    value: health.mean[key] * 100,
    unit: '%',
    provenance: `UKF estimate ±${(2 * health.std[key] * 100).toFixed(2)} % (2σ), relative to ${health.reference}`,
    reference_value: null,
  }
}

/** The twin's health estimate mapped onto the 3D model's sections. */
export function liveComponents(health: LiveHealth | null, latest: LiveTelemetry | null): TwinComponentState[] {
  const tags = latest?.tags ?? {}
  const inletTone = filterTone(tags.FILTER_DP)
  const flow = health?.mean.compressor_flow_delta ?? 0
  const etaC = health?.mean.compressor_efficiency_delta ?? 0
  const compressorTone = healthTone(Math.min(flow, etaC))
  const turbineTone = healthTone(health?.mean.turbine_efficiency_delta ?? 0)
  const measured = (key: string, label: string, unit: string): TwinMetric[] =>
    tags[key] === undefined
      ? []
      : [{ key, label, value: tags[key], unit, provenance: `Measured ${key}`, reference_value: null }]

  return [
    {
      component_id: 'inlet',
      label: 'Air inlet',
      status: inletTone,
      status_label: tags.FILTER_DP === undefined ? 'No reading yet' : TONE_LABEL[inletTone],
      summary: 'Filter loading from the measured differential pressure.',
      metrics: measured('FILTER_DP', 'Filter ΔP', 'mbar'),
    },
    {
      component_id: 'compressor',
      label: 'Compressor',
      status: compressorTone,
      status_label: health ? TONE_LABEL[compressorTone] : 'Not estimated yet',
      summary: 'Flow and efficiency change estimated from CPD, CTD, TTXM and fuel flow.',
      metrics: health ? [healthMetric(health, 'compressor_flow_delta'), healthMetric(health, 'compressor_efficiency_delta')] : [],
    },
    {
      component_id: 'combustor',
      label: 'Combustor',
      status: 'nominal',
      status_label: 'Not estimated',
      summary: 'The twin does not estimate combustor health.',
      metrics: measured('FUEL_FLOW', 'Fuel gas flow', 'kg/s'),
    },
    {
      component_id: 'turbine',
      label: 'Turbine',
      status: turbineTone,
      status_label: health ? TONE_LABEL[turbineTone] : 'Not estimated yet',
      summary: 'Turbine efficiency change; not recoverable by washing.',
      metrics: health ? [healthMetric(health, 'turbine_efficiency_delta')] : [],
    },
    {
      component_id: 'shaft',
      label: 'Single shaft',
      status: 'nominal',
      status_label: 'Not estimated',
      summary: 'Not modelled by the health estimator.',
      metrics: [],
    },
    {
      component_id: 'generator',
      label: 'Generator',
      status: 'nominal',
      status_label: 'Measured only',
      summary: 'Electrical output as measured.',
      metrics: measured('DWATT', 'Output', 'MW'),
    },
  ]
}

export function recommendationTitle(kind: string): string {
  if (kind === 'offline_wash') return 'Offline compressor wash'
  if (kind === 'filter_change') return 'Inlet filter change'
  return kind
}

export interface SiteSummary {
  ambientC: number
  pressureBar: number | undefined
  inletC: number | undefined
  minC: number
  maxC: number
  /** Ambient temperature over the last 24 h of samples, oldest first. */
  history: { time: string; value: number }[]
}

/** Ambient conditions at the (simulated) site from the latest day of telemetry. */
export function siteSummary(telemetry: LiveTelemetry[]): SiteSummary | null {
  const latest = telemetry.at(-1)
  if (!latest || latest.tags.AMB_T === undefined) return null
  const end = Date.parse(latest.time)
  const history = telemetry
    .filter((sample) => sample.tags.AMB_T !== undefined && end - Date.parse(sample.time) <= 24 * 3600 * 1000)
    .map((sample) => ({ time: sample.time, value: sample.tags.AMB_T }))
  const values = history.map((point) => point.value)
  return {
    ambientC: latest.tags.AMB_T,
    pressureBar: latest.tags.AMB_P,
    inletC: latest.tags.CTIM,
    minC: Math.min(...values),
    maxC: Math.max(...values),
    history,
  }
}
