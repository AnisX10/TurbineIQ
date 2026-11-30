import { lazy, Suspense, useEffect, useMemo, useReducer, useState } from 'react'
import { AlertTriangle, Check, Radio, ShieldCheck, Wrench, X } from 'lucide-react'
import { api } from './api'
import type {
  LiveEvent,
  LiveHealth,
  LiveRecommendation,
  LiveSnapshot,
  LiveTelemetry,
  TwinComponentState,
} from './types'

const TurbineViewer = lazy(() => import('./TurbineViewer').then((module) => ({ default: module.TurbineViewer })))

const HISTORY = 500
const NAME_KEY = 'turbineiq.decidedBy'

// Display thresholds only; the advisor decides on cost, not on these.
const WATCH_DELTA = -0.01
const ALERT_DELTA = -0.03
const FILTER_WATCH_MBAR = 12
const FILTER_ALERT_MBAR = 20

const HEALTH_LABELS: Record<string, string> = {
  compressor_flow_delta: 'Compressor flow',
  compressor_efficiency_delta: 'Compressor efficiency',
  turbine_efficiency_delta: 'Turbine efficiency',
}

const TAG_TILES: { tag: string; label: string; unit: string; digits: number }[] = [
  { tag: 'DWATT', label: 'Generator output', unit: 'MW', digits: 2 },
  { tag: 'TTXM', label: 'Exhaust temperature', unit: '°C', digits: 1 },
  { tag: 'CPD', label: 'Compressor discharge', unit: 'bar a', digits: 2 },
  { tag: 'CTD', label: 'Discharge temperature', unit: '°C', digits: 1 },
  { tag: 'FUEL_FLOW', label: 'Fuel gas flow', unit: 'kg/s', digits: 3 },
  { tag: 'FILTER_DP', label: 'Inlet filter ΔP', unit: 'mbar', digits: 1 },
]

type Link = 'connecting' | 'open' | 'closed'

interface State {
  snapshot: LiveSnapshot | null
  link: Link
}

type Action = { type: 'event'; event: LiveEvent } | { type: 'link'; link: Link }

function keep<T>(items: T[], item: T): T[] {
  const next = [...items, item]
  return next.length > HISTORY ? next.slice(next.length - HISTORY) : next
}

function reduce(state: State, action: Action): State {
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
    default:
      return state
  }
}

function useLiveStream(enabled: boolean): State {
  const [state, dispatch] = useReducer(reduce, { snapshot: null, link: 'connecting' })

  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket | null = null
    let retry = 0
    let timer: number | undefined
    let stopped = false

    const connect = () => {
      dispatch({ type: 'link', link: 'connecting' })
      const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${window.location.host}/api/live/stream`)
      socket.onopen = () => {
        retry = 0
        dispatch({ type: 'link', link: 'open' })
      }
      socket.onmessage = (message) => {
        try {
          dispatch({ type: 'event', event: JSON.parse(message.data) as LiveEvent })
        } catch {
          // A malformed frame is dropped; the next snapshot repairs the view.
        }
      }
      socket.onclose = () => {
        dispatch({ type: 'link', link: 'closed' })
        if (stopped) return
        retry = Math.min(retry + 1, 5)
        timer = window.setTimeout(connect, 1000 * 2 ** retry)
      }
    }
    connect()
    return () => {
      stopped = true
      window.clearTimeout(timer)
      socket?.close()
    }
  }, [enabled])

  return state
}

function readName(): string {
  try {
    return window.localStorage.getItem(NAME_KEY) ?? ''
  } catch {
    return ''
  }
}

function saveName(name: string): void {
  try {
    window.localStorage.setItem(NAME_KEY, name)
  } catch {
    // Remembering the name is a convenience only.
  }
}

function pct(value: number, digits = 2): string {
  return `${value >= 0 ? '+' : ''}${(value * 100).toFixed(digits)} %`
}

function tone(delta: number): 'nominal' | 'health_watch' | 'health_alert' {
  if (delta <= ALERT_DELTA) return 'health_alert'
  if (delta <= WATCH_DELTA) return 'health_watch'
  return 'nominal'
}

function filterTone(dp: number | undefined): 'nominal' | 'health_watch' | 'health_alert' {
  if (dp === undefined) return 'nominal'
  if (dp >= FILTER_ALERT_MBAR) return 'health_alert'
  if (dp >= FILTER_WATCH_MBAR) return 'health_watch'
  return 'nominal'
}

const STATUS_LABEL: Record<string, string> = {
  nominal: 'Within display band',
  health_watch: 'Degrading',
  health_alert: 'Strongly degraded',
}

function healthMetric(health: LiveHealth, key: string) {
  return {
    key,
    label: HEALTH_LABELS[key],
    value: health.mean[key],
    unit: 'fraction',
    provenance: `UKF estimate ±${(2 * health.std[key] * 100).toFixed(2)} % (2σ), relative to ${health.reference}`,
    reference_value: null,
  }
}

// Map the twin's health estimate onto the 3D model's sections.
function liveComponents(health: LiveHealth | null, latest: LiveTelemetry | null): TwinComponentState[] {
  const dp = latest?.tags.FILTER_DP
  const inletTone = filterTone(dp)
  const flow = health?.mean.compressor_flow_delta ?? 0
  const etaC = health?.mean.compressor_efficiency_delta ?? 0
  const etaT = health?.mean.turbine_efficiency_delta ?? 0
  const compressorTone = tone(Math.min(flow, etaC))
  const turbineTone = tone(etaT)
  const tags = latest?.tags ?? {}
  const measured = (key: string, label: string, unit: string) =>
    tags[key] === undefined
      ? []
      : [{ key, label, value: tags[key], unit, provenance: `Measured ${key}`, reference_value: null }]

  return [
    {
      component_id: 'inlet',
      label: 'Inlet & filter house',
      status: inletTone,
      status_label: STATUS_LABEL[inletTone],
      summary: 'Filter loading from the measured differential pressure.',
      metrics: measured('FILTER_DP', 'Filter ΔP', 'mbar'),
    },
    {
      component_id: 'compressor',
      label: 'Compressor',
      status: compressorTone,
      status_label: STATUS_LABEL[compressorTone],
      summary: 'Flow and efficiency change estimated from CPD, CTD, TTXM and fuel flow.',
      metrics: health
        ? [healthMetric(health, 'compressor_flow_delta'), healthMetric(health, 'compressor_efficiency_delta')]
        : [],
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
      status_label: STATUS_LABEL[turbineTone],
      summary: 'Turbine efficiency change; not recoverable by washing.',
      metrics: health ? [healthMetric(health, 'turbine_efficiency_delta')] : [],
    },
    {
      component_id: 'shaft',
      label: 'Shaft',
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

const TREND_COLORS: Record<string, string> = {
  compressor_flow_delta: 'var(--accent)',
  compressor_efficiency_delta: 'var(--amber)',
  turbine_efficiency_delta: 'var(--green)',
}

function HealthTrend({ health }: { health: LiveHealth[] }) {
  const points = health.filter((item) => item.status === 'updated' || item.status === 'no_gas_path_data')
  if (points.length < 2) return <div className="live-empty">The trend appears after two estimates.</div>
  const width = 640
  const height = 180
  const pad = { left: 46, right: 10, top: 10, bottom: 22 }
  const keys = Object.keys(HEALTH_LABELS)
  const values = points.flatMap((item) =>
    keys.flatMap((key) => [item.mean[key] - 2 * item.std[key], item.mean[key] + 2 * item.std[key]]),
  )
  const lo = Math.min(-0.005, ...values)
  const hi = Math.max(0.005, ...values)
  const x = (i: number) => pad.left + (i / (points.length - 1)) * (width - pad.left - pad.right)
  const y = (v: number) => pad.top + ((hi - v) / (hi - lo)) * (height - pad.top - pad.bottom)
  const line = (key: string, offset = 0) =>
    points.map((item, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(item.mean[key] + offset * item.std[key]).toFixed(1)}`).join('')
  const band = (key: string) => {
    const upper = points.map((item, i) => `${x(i).toFixed(1)},${y(item.mean[key] + 2 * item.std[key]).toFixed(1)}`)
    const lower = points.map((item, i) => `${x(i).toFixed(1)},${y(item.mean[key] - 2 * item.std[key]).toFixed(1)}`).reverse()
    return `M${upper.join('L')}L${lower.join('L')}Z`
  }
  const ticks = [hi, (hi + lo) / 2, lo]
  return (
    <figure className="live-trend">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Estimated health deltas over time with 2 sigma bands">
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={pad.left} x2={width - pad.right} y1={y(tick)} y2={y(tick)} stroke="var(--border)" />
            <text x={pad.left - 6} y={y(tick) + 4} textAnchor="end" fill="var(--faint)" fontSize="11">{pct(tick, 1)}</text>
          </g>
        ))}
        <line x1={pad.left} x2={width - pad.right} y1={y(0)} y2={y(0)} stroke="var(--border-strong)" strokeDasharray="3 3" />
        {keys.map((key) => (
          <g key={key}>
            <path d={band(key)} fill={TREND_COLORS[key]} opacity={0.12} />
            <path d={line(key)} fill="none" stroke={TREND_COLORS[key]} strokeWidth={1.6} />
          </g>
        ))}
        <text x={pad.left} y={height - 5} fill="var(--faint)" fontSize="11">{new Date(points[0].time).toLocaleString()}</text>
        <text x={width - pad.right} y={height - 5} textAnchor="end" fill="var(--faint)" fontSize="11">{new Date(points[points.length - 1].time).toLocaleString()}</text>
      </svg>
      <figcaption className="live-legend">
        {keys.map((key) => (
          <span key={key}><span className="legend-swatch" style={{ background: TREND_COLORS[key] }} />{HEALTH_LABELS[key]}</span>
        ))}
        <span className="legend-note">Shaded: ±2σ</span>
      </figcaption>
    </figure>
  )
}

// The decision comes back over the stream, which updates the card.
function RecommendationCard({ rec, name }: { rec: LiveRecommendation; name: string }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const decide = async (approve: boolean) => {
    setBusy(true)
    setMessage('')
    try {
      await api.decide(rec.id, approve, name.trim())
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The decision was not recorded.')
    } finally {
      setBusy(false)
    }
  }
  const title = rec.kind === 'offline_wash' ? 'Offline compressor wash' : rec.kind === 'filter_change' ? 'Inlet filter change' : rec.kind
  return (
    <article className={`live-rec status-${rec.status}`}>
      <div className="live-rec-head">
        <strong><Wrench size={14} /> #{rec.id} · {title}</strong>
        <span className="live-rec-status">{rec.status}</span>
      </div>
      <p>{rec.justification}</p>
      {rec.status === 'open' && (
        <div className="live-rec-actions">
          <button type="button" className="button button-primary" disabled={busy || !name.trim()} onClick={() => void decide(true)}>
            <Check size={14} /> Approve (simulator)
          </button>
          <button type="button" className="button button-quiet" disabled={busy || !name.trim()} onClick={() => void decide(false)}>
            <X size={14} /> Reject
          </button>
        </div>
      )}
      {message && <div className="field-error" role="alert">{message}</div>}
    </article>
  )
}

export function LiveTwin({ enabled }: { enabled: boolean }) {
  const { snapshot, link } = useLiveStream(enabled)
  const [selectedComponentId, setSelectedComponentId] = useState('compressor')
  const [name, setName] = useState(readName)

  const latest = snapshot?.telemetry.at(-1) ?? null
  const health = snapshot?.health.at(-1) ?? null
  const components = useMemo(() => liveComponents(health, latest), [health, latest])
  const selected = components.find((item) => item.component_id === selectedComponentId) ?? components[1]
  const open = snapshot?.recommendations.filter((rec) => rec.status === 'open') ?? []
  const decided = snapshot?.recommendations.filter((rec) => rec.status !== 'open').slice(0, 5) ?? []
  const lastAck = snapshot?.acks.at(-1)

  if (!enabled) {
    return (
      <div className="workspace-page">
        <div className="page-title-row">
          <div>
            <h1>Live twin</h1>
            <p>The live view needs the plant simulator, the health service and the API with the live bridge.</p>
          </div>
          <span className="mode-badge"><ShieldCheck size={14} /> Simulator only</span>
        </div>
        <section className="panel live-setup">
          <h2>Start the live twin</h2>
          <pre>{`docker compose up -d                       # MQTT broker + TimescaleDB
python -m turbineiq.plant.run --steps 5000 # plant simulator
python -m turbineiq.twin.ingest            # telemetry to the database
python -m turbineiq.twin.health_service    # estimator + maintenance advisor
TURBINEIQ_LIVE=1 uvicorn turbineiq.api.main:app --port 8000`}</pre>
          <p className="panel-description">Approving a recommendation here sends the command to the plant simulator only. There is no path to a real control system.</p>
        </section>
      </div>
    )
  }

  return (
    <div className="workspace-page">
      <div className="page-title-row">
        <div>
          <h1>Live twin</h1>
          <p>
            {snapshot?.asset_id ?? '…'} · {latest ? `last sample ${new Date(latest.time).toLocaleString()} (${latest.status})` : 'waiting for telemetry'}
            {health && ` · health relative to ${health.reference}`}
          </p>
        </div>
        <div className="live-badges">
          <span className={`mode-badge live-link link-${link}`}><Radio size={14} /> {link === 'open' ? (snapshot?.connected ? 'Bus connected' : 'Bus not connected') : link === 'connecting' ? 'Connecting' : 'Stream closed, retrying'}</span>
          <span className="mode-badge"><ShieldCheck size={14} /> Commands go to the simulator only</span>
        </div>
      </div>

      {health?.alarm && (
        <div className="live-alarm" role="alert">
          <AlertTriangle size={16} />
          <span>
            <strong>Sensor check failed.</strong> Parity statistic {health.alarm.statistic.toFixed(1)}σ.{' '}
            {health.alarm.suspect
              ? `Most likely ${health.alarm.suspect} (bias ≈ ${health.alarm.bias_estimate?.toFixed(2)}).`
              : 'The faulty sensor cannot be named from the data.'}{' '}
            Health estimates may be biased until the sensor is checked.
          </span>
        </div>
      )}

      <div className="metric-row live-metric-row">
        {TAG_TILES.map(({ tag, label, unit, digits }) => (
          <div className="metric-card" key={tag}>
            <div className="metric-label">{label}</div>
            <div className="metric-value">{latest?.tags[tag] !== undefined ? `${latest.tags[tag].toFixed(digits)} ${unit}` : '—'}</div>
            <div className="metric-detail">{tag}</div>
          </div>
        ))}
      </div>

      <div className="visual-workspace">
        <Suspense fallback={<div className="viewer-module-loading panel">Loading interactive 3D viewer…</div>}>
          <TurbineViewer components={components} selectedComponentId={selected.component_id} onSelectComponent={setSelectedComponentId} />
        </Suspense>
        <section className="panel inspector-panel">
          <div className="panel-heading">
            <div><h2>Estimated health</h2></div>
            <span className="small-badge">{health ? health.status.replaceAll('_', ' ') : 'no estimate yet'}</span>
          </div>
          {health ? (
            <div className="component-metrics">
              {Object.keys(HEALTH_LABELS).map((key) => (
                <div className="component-metric" key={key}>
                  <div className="component-metric-main">
                    <span>{HEALTH_LABELS[key]}</span>
                    <strong className={`live-${tone(health.mean[key])}`}>{pct(health.mean[key])}</strong>
                  </div>
                  <div className="metric-reference">±{(2 * health.std[key] * 100).toFixed(2)} % (2σ)</div>
                </div>
              ))}
              {health.excluded_sensors.length > 0 && <div className="metric-provenance">Excluded sensors: {health.excluded_sensors.join(', ')}</div>}
              <div className="metric-provenance">{health.model_rev}</div>
            </div>
          ) : (
            <div className="live-empty">The first estimate arrives with the first running sample (or after the baseline period).</div>
          )}
          <div className="inspector-rule" />
          <div className="inspector-section-title">{selected.label} · {selected.status_label}</div>
          <p className="component-summary">{selected.summary}</p>
        </section>
      </div>

      <div className="live-lower">
        <section className="panel live-panel">
          <div className="panel-heading"><div><h2>Health trend</h2></div><span className="small-badge">{snapshot?.health.length ?? 0} estimates</span></div>
          <HealthTrend health={snapshot?.health ?? []} />
        </section>
        <section className="panel live-panel">
          <div className="panel-heading"><div><h2>Maintenance recommendations</h2></div><span className="small-badge">{open.length} open</span></div>
          <p className="panel-description">Economics are placeholders until site values are set. Your name is recorded with each decision.</p>
          <label className="field-label" htmlFor="decided-by">Decided by</label>
          <input
            id="decided-by"
            className="live-name"
            value={name}
            maxLength={120}
            placeholder="Your name"
            onChange={(event) => { setName(event.target.value); saveName(event.target.value) }}
          />
          <div className="live-recs">
            {open.map((rec) => <RecommendationCard key={rec.id} rec={rec} name={name} />)}
            {open.length === 0 && <div className="live-empty">No open recommendation.</div>}
            {decided.map((rec) => <RecommendationCard key={rec.id} rec={rec} name={name} />)}
          </div>
          {lastAck && (
            <div className="metric-provenance">
              Last simulator acknowledgement: {lastAck.command?.command ?? 'command'} {lastAck.accepted ? 'accepted' : `refused (${lastAck.reason ?? 'no reason'})`}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
