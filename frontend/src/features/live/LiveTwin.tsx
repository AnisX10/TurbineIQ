import { useMemo, useState } from 'react'
import { AlertTriangle, Check, Radio, ShieldCheck, Wrench, X } from 'lucide-react'
import { api } from '../../api'
import { useTurbineStore } from '../../app/useTurbineStore'
import type { LiveRecommendation } from '../../types'
import { ValueWithUnit } from '../../lib/ValueWithUnit'
import { formatUtcDateTime } from '../../lib/format'
import { EngineOfflineBanner } from '../../components/ui/EngineOfflineBanner'
import { StageCard } from '../overview/StageCard'
import { WorksiteCard } from '../site/WorksiteCard'
import { setPartPickerHost } from '../overview/partPickerHost'
import { HealthTrend } from './HealthTrend'
import { SitePanel } from './SitePanel'
import { SwitchyardPanel } from './SwitchyardPanel'
import { HEALTH_LABELS, TAG_TILES, healthTone, linkText, liveComponents, percent, recommendationTitle } from './liveLogic'
import { useLiveStream } from './useLiveStream'
import '../overview/Overview.css'
import '../overview/KpiRow.css'
import './Live.css'

const NAME_KEY = 'turbineiq.decidedBy'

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

const SETUP = `docker compose up -d                        # MQTT broker + TimescaleDB
python -m turbineiq.plant.run --steps 5000  # plant simulator
python -m turbineiq.twin.ingest             # telemetry to the database
python -m turbineiq.twin.health_service     # estimator + maintenance advisor
TURBINEIQ_LIVE=1 uvicorn turbineiq.api.main:app --port 8000`

function LiveSetup() {
  return (
    <section className="live-panel live-setup" aria-labelledby="live-setup-title">
      <div className="card-heading"><h2 id="live-setup-title">Start the live twin</h2><span><ShieldCheck size={13} aria-hidden="true" /> Simulator only</span></div>
      <p>The API is running without the live bridge. Start these from the project root, each in its own terminal, then reload this page.</p>
      <pre>{SETUP}</pre>
      <p>Approving a recommendation sends the command to the plant simulator only. There is no path to a real control system. The synthetic demo stays available meanwhile.</p>
    </section>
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
  const nameMissing = !name.trim()
  return (
    <article className={`live-rec is-${rec.status}`}>
      <div className="live-rec-head">
        <strong><Wrench size={14} aria-hidden="true" /> #{rec.id} · {recommendationTitle(rec.kind)}</strong>
        <span className={`live-pill pill-${rec.status}`}>{rec.status}</span>
      </div>
      <p>{rec.justification}</p>
      {rec.reason && <p className="live-hint">{rec.reason}</p>}
      {rec.status === 'open' && (
        <div className="live-rec-actions">
          <button type="button" className="live-button live-button-primary" disabled={busy || nameMissing} onClick={() => void decide(true)}>
            <Check size={14} aria-hidden="true" /> Approve (simulator)
          </button>
          <button type="button" className="live-button button-quiet" disabled={busy || nameMissing} onClick={() => void decide(false)}>
            <X size={14} aria-hidden="true" /> Reject
          </button>
          {nameMissing && <span className="live-hint">Enter your name above to decide.</span>}
        </div>
      )}
      {message && <div className="live-error" role="alert">{message}</div>}
    </article>
  )
}

export default function LiveTwin() {
  const { state } = useTurbineStore()
  const enabled = state.liveTwin === true
  const { snapshot, link } = useLiveStream(enabled)
  const [selectedId, setSelectedId] = useState('compressor')
  const [view, setView] = useState<'site' | 'turbine'>('site')
  const [name, setName] = useState(readName)

  const latest = snapshot?.telemetry.at(-1) ?? null
  const health = snapshot?.health.at(-1) ?? null
  const components = useMemo(() => liveComponents(health, latest), [health, latest])
  const selected = components.find((item) => item.component_id === selectedId) ?? components[1]
  const open = snapshot?.recommendations.filter((rec) => rec.status === 'open') ?? []
  const decided = snapshot?.recommendations.filter((rec) => rec.status !== 'open').slice(0, 5) ?? []
  const lastAck = snapshot?.acks.at(-1)

  if (state.engineStatus === 'offline') return <div className="overview-page live-page" id="route-outlet"><EngineOfflineBanner /></div>
  if (state.liveTwin === null) return <div className="overview-page live-page" id="route-outlet" aria-busy="true"><p className="live-empty">Checking whether the live bridge is running…</p></div>
  if (!enabled) return <div className="overview-page live-page" id="route-outlet"><LiveSetup /></div>

  const linkLabel = linkText({ snapshot, link })

  return (
    <div className="overview-page live-page" id="route-outlet" aria-busy={!snapshot}>
      <div className="live-status-row">
        <span className={`live-chip link-${link}${snapshot?.connected ? ' is-connected' : ''}`} role="status"><Radio size={13} aria-hidden="true" /> {linkLabel}</span>
        <span className="live-chip"><ShieldCheck size={13} aria-hidden="true" /> Commands go to the plant simulator only</span>
        <span className="live-status-text">
          {snapshot?.asset_id ?? '…'} · {latest ? `last sample ${formatUtcDateTime(latest.time)} (${latest.status})` : 'no sample yet'}
          {health && ` · health relative to ${health.reference}`}
        </span>
      </div>

      {health?.alarm && (
        <div className="live-alarm" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <span>
            <strong>Sensor check failed.</strong> Parity statistic {health.alarm.statistic.toFixed(1)}σ.{' '}
            {health.alarm.suspect
              ? `Most likely ${health.alarm.suspect}${health.alarm.bias_estimate == null ? '' : ` (bias ≈ ${health.alarm.bias_estimate.toFixed(2)})`}. Health is estimated without it until the sensor is checked.`
              : 'The faulty sensor cannot be named from the data. Health estimates may be biased until the instruments are checked.'}
          </span>
        </div>
      )}

      <section className="kpi-row" aria-label="Latest measured values">
        {TAG_TILES.map(({ tag, label, unit, digits }) => (
          <div className="kpi-item" key={tag}>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value"><ValueWithUnit value={latest?.tags[tag] !== undefined ? latest.tags[tag].toFixed(digits) : '—'} unit={latest?.tags[tag] !== undefined ? unit : undefined} /></div>
            <div className="kpi-detail">Measured {tag}</div>
          </div>
        ))}
      </section>

      <div className="overview-band">
        <div className="stage-column">
          <div className="live-view-switch" role="group" aria-label="3D view">
            <button type="button" aria-pressed={view === 'site'} onClick={() => setView('site')}>Worksite</button>
            <button type="button" aria-pressed={view === 'turbine'} onClick={() => setView('turbine')}>Turbine</button>
          </div>
          {view === 'site'
            ? <WorksiteCard latest={latest} health={health} streamOpen={link === 'open' && snapshot?.connected === true} onOpenTurbine={() => { setSelectedId('compressor'); setView('turbine') }} />
            : <StageCard components={components} selectedComponentId={selected.component_id} onSelectComponent={setSelectedId} active subtitle="GE 6B.03 twin · colour shows estimated health" />}
        </div>
        <div className="live-side">
        <section className="live-panel" aria-labelledby="live-health-title">
          <div className="card-heading"><h2 id="live-health-title">Estimated health</h2><span>{health ? health.status.replaceAll('_', ' ') : 'no estimate yet'}</span></div>
          {health ? (
            <div className="live-health-rows">
              {Object.keys(HEALTH_LABELS).map((key) => {
                const tone = healthTone(health.mean[key])
                return (
                  <div className="live-health-row" key={key}>
                    <span>{HEALTH_LABELS[key]}</span>
                    <strong className={`tone-${tone}`}>{percent(health.mean[key])}</strong>
                    <span className="live-sigma">±{(2 * health.std[key] * 100).toFixed(2)} % (2σ)</span>
                  </div>
                )
              })}
              {health.excluded_sensors.length > 0 && <p className="live-note">Excluded sensors: {health.excluded_sensors.join(', ')}</p>}
              <p className="live-note">{health.model_rev}</p>
            </div>
          ) : (
            <p className="live-empty">The first estimate arrives with the first running sample, after the baseline period.</p>
          )}
          <div className="live-selected">
            <h3>{selected.label} <span className={`live-pill pill-${selected.status}`}>{selected.status_label}</span></h3>
            <p>{selected.summary}</p>
            {selected.metrics.map((metric) => (
              <div className="live-health-row" key={metric.key}>
                <span>{metric.label}</span>
                <strong>{typeof metric.value === 'number' ? (metric.unit === '%' ? `${metric.value >= 0 ? '+' : '−'}${Math.abs(metric.value).toFixed(2)}` : metric.value.toFixed(2)) : String(metric.value)} <span className="unit">{metric.unit}</span></strong>
                <span className="live-sigma">{metric.provenance}</span>
              </div>
            ))}
          </div>
          {view === 'turbine' && <div className="mesh-picker-slot" ref={setPartPickerHost} />}
        </section>
        <SitePanel telemetry={snapshot?.telemetry ?? []} />
        </div>
      </div>

      <SwitchyardPanel grid={snapshot?.grid} />

      <div className="live-lower">
        <section className="live-panel" aria-labelledby="live-trend-title">
          <div className="card-heading"><h2 id="live-trend-title">Health trend</h2><span>{snapshot?.health.length ?? 0} estimates</span></div>
          <HealthTrend health={snapshot?.health ?? []} />
        </section>
        <section className="live-panel" aria-labelledby="live-recs-title">
          <div className="card-heading"><h2 id="live-recs-title">Maintenance recommendations</h2><span>{open.length} open</span></div>
          <div className="live-recs-body">
            <p className="live-note">Economics are placeholders until site values are set. Your name is recorded with each decision.</p>
            <label className="live-label" htmlFor="decided-by">Decided by</label>
            <input id="decided-by" className="live-input" value={name} maxLength={120} placeholder="Your name" autoComplete="name" onChange={(event) => { setName(event.target.value); saveName(event.target.value) }} />
            {open.map((rec) => <RecommendationCard key={rec.id} rec={rec} name={name} />)}
            {open.length === 0 && <p className="live-empty">No open recommendation.</p>}
            {decided.map((rec) => <RecommendationCard key={rec.id} rec={rec} name={name} />)}
            {lastAck && (
              <p className="live-note">
                Last simulator acknowledgement: {lastAck.command?.command ?? 'command'} {lastAck.accepted ? 'accepted' : `refused (${lastAck.reason ?? 'no reason given'})`}
              </p>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
