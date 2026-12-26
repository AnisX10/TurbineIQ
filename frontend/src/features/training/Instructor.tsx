import { useEffect, useReducer, useState } from 'react'
import { Eye, GraduationCap, Megaphone, Pause, Play, ShieldCheck, Square, UtilityPole, Zap } from 'lucide-react'
import { trainingApi } from './trainingApi'
import {
  GRID_EVENTS,
  commandLabel,
  gridEventRequest,
  hours,
  percentOf,
  progress,
  reduceTraining,
  signedUsd,
  usd,
} from './trainingLogic'
import type { CostOfWaiting, Debrief, GridEventKind, InstructorView, ScenarioCard, TraineeView, TrainingEvent } from './trainingLogic'
import '../overview/Overview.css'
import '../live/Live.css'
import './Training.css'

const NAME_KEY = 'turbineiq.instructor'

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

const SETUP = `docker compose up -d                                   # MQTT broker + TimescaleDB
python -m turbineiq.training.references                # once: reference runs for the debriefs
python -m turbineiq.training.session --asset TIQ-TRAIN-01
TURBINEIQ_LIVE=1 TURBINEIQ_TRAINING=1 TURBINEIQ_ASSET_ID=TIQ-TRAIN-01 \\
  uvicorn turbineiq.api.main:app --port 8003`

function useTrainingStream(enabled: boolean) {
  const [state, dispatch] = useReducer(reduceTraining, { snapshot: null, link: 'connecting' })
  useEffect(() => {
    if (!enabled) return
    let socket: WebSocket | null = null
    let retry = 0
    let timer: number | undefined
    let stopped = false
    const connect = () => {
      dispatch({ type: 'link', link: 'connecting' })
      const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
      socket = new WebSocket(`${scheme}://${window.location.host}/api/training/stream`)
      socket.onopen = () => {
        retry = 0
        dispatch({ type: 'link', link: 'open' })
      }
      socket.onmessage = (message) => {
        try {
          dispatch({ type: 'event', event: JSON.parse(message.data) as TrainingEvent })
        } catch {
          // A malformed frame is dropped; the next view repairs the page.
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

function useControl(name: string) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true)
    setMessage('')
    try {
      await action()
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'The control was not carried out.')
    } finally {
      setBusy(false)
    }
  }
  return { busy: busy || !name.trim(), message, run }
}

function Setup() {
  return (
    <section className="live-panel live-setup" aria-labelledby="training-setup-title">
      <div className="card-heading"><h2 id="training-setup-title">Start the training stack</h2><span><ShieldCheck size={13} aria-hidden="true" /> Simulator only</span></div>
      <p>This API runs without training. A training session uses its own simulated unit (TIQ-TRAIN-01) and its own API on port 8003; the live twin is not touched. Start these from the project root, then open this page from port 8003.</p>
      <pre>{SETUP}</pre>
    </section>
  )
}

function StartPanel({ scenarios, name, onName }: { scenarios: ScenarioCard[]; name: string; onName: (n: string) => void }) {
  const [scenarioId, setScenarioId] = useState('')
  const [trainee, setTrainee] = useState('')
  const [speed, setSpeed] = useState('')
  const control = useControl(name)
  const selected = scenarios.find((s) => s.id === scenarioId) ?? scenarios[0]
  const speedValue = speed.trim() ? Number(speed) : undefined
  const speedBad = speedValue !== undefined && !(speedValue >= 1 && speedValue <= 100000)
  return (
    <section className="live-panel" aria-labelledby="training-start-title">
      <div className="card-heading"><h2 id="training-start-title"><GraduationCap size={14} aria-hidden="true" /> New session</h2><span>Simulator only</span></div>
      <div className="training-form">
        <label>Scenario
          <select value={selected?.id ?? ''} onChange={(e) => setScenarioId(e.target.value)}>
            {scenarios.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
        </label>
        <label>Trainee<input value={trainee} maxLength={120} onChange={(e) => setTrainee(e.target.value)} placeholder="Trainee's name" /></label>
        <label>Instructor<input value={name} maxLength={120} onChange={(e) => onName(e.target.value)} placeholder="Your name" /></label>
        <label>Speed<input value={speed} inputMode="decimal" onChange={(e) => setSpeed(e.target.value)} placeholder={selected ? `${selected.speed}× (scenario)` : ''} aria-invalid={speedBad} /></label>
      </div>
      {selected && (
        <div className="training-card">
          <p><strong>{selected.title}.</strong> {selected.briefing}</p>
          <p className="live-note">Teaching point (not shown to the trainee): {selected.teaching_point}</p>
          <p className="live-note">{hours(selected.duration_h)} simulated in {selected.step_minutes}-minute steps · advisor {selected.advisor} · {selected.events.length} scripted event{selected.events.length === 1 ? '' : 's'}{selected.placeholder_economics ? ' · placeholder economics' : ''}</p>
        </div>
      )}
      <div className="live-rec-actions">
        <button
          type="button"
          className="live-button live-button-primary"
          disabled={control.busy || !selected || !trainee.trim() || speedBad}
          onClick={() => void control.run(() => trainingApi.start(selected!.id, trainee.trim(), name.trim(), speedValue))}
        >
          <Play size={14} aria-hidden="true" /> Start session
        </button>
        {!name.trim() && <span className="live-note">Enter your name to control a session.</span>}
      </div>
      {control.message && <p className="live-alarm" role="alert">{control.message}</p>}
    </section>
  )
}

function CostRows({ cost }: { cost: CostOfWaiting }) {
  if (!cost.wash && !cost.filter) return <p className="live-empty">The advisor has no estimate yet.</p>
  const rows: Array<[string, CostOfWaiting['wash']]> = [['Compressor fouling', cost.wash], ['Inlet filter ΔP', cost.filter]]
  return (
    <table className="training-table">
      <thead><tr><th>What waiting costs</th><th>Now, USD/h</th><th>Since last action</th><th>Cost of acting</th></tr></thead>
      <tbody>
        {rows.map(([label, track]) => track && (
          <tr key={label}><td>{label}</td><td>{track.loss_rate_usd_h.toFixed(0)}</td><td>{usd(track.loss_since_last_usd)}</td><td>{usd(track.action_cost_usd)}</td></tr>
        ))}
      </tbody>
    </table>
  )
}

function GridEventForm({ name }: { name: string }) {
  const control = useControl(name)
  const [kind, setKind] = useState<GridEventKind>('frequency_dip')
  const [duration, setDuration] = useState('1')
  const [size, setSize] = useState(GRID_EVENTS.frequency_dip.size?.initial ?? '')
  const [text, setText] = useState('')
  const spec = GRID_EVENTS[kind].size
  const request = gridEventRequest(kind, duration, size, text)
  return (
    <div className="training-sub">
      <h3><UtilityPole size={13} aria-hidden="true" /> Start a grid event (synthetic)</h3>
      <p className="live-note">Starts now, on the simulated grid only. The session becomes non-standard, as when an event is brought forward.</p>
      <div className="live-rec-actions">
        <label className="training-inline">Event
          <select value={kind} onChange={(e) => { const next = e.target.value as GridEventKind; setKind(next); setSize(GRID_EVENTS[next].size?.initial ?? '') }}>
            {Object.entries(GRID_EVENTS).map(([id, event]) => <option key={id} value={id}>{event.label}</option>)}
          </select>
        </label>
        <label className="training-inline">Duration, h <input value={duration} inputMode="decimal" onChange={(e) => setDuration(e.target.value)} /></label>
        {spec && <label className="training-inline">{spec.label} <input value={size} inputMode="decimal" onChange={(e) => setSize(e.target.value)} /></label>}
        <input className="training-notice" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} aria-label="Notice for the trainee" placeholder="Notice for the trainee (optional, a short one is sent otherwise)" />
        <button type="button" className="live-button" disabled={control.busy || !request} onClick={() => void control.run(async () => { await trainingApi.gridEvent(request!, name.trim()); setText('') })}>Start event</button>
        {!request && <span className="live-hint">{spec ? `Up to 72 h and up to ${spec.max} ${spec.label.split(', ')[1]}.` : 'Up to 72 h.'}</span>}
      </div>
      {control.message && <p className="live-alarm" role="alert">{control.message}</p>}
    </div>
  )
}

function SessionPanel({ view, instructor, name }: { view: TraineeView; instructor: InstructorView | null; name: string }) {
  const control = useControl(name)
  const [speed, setSpeed] = useState('')
  const [notice, setNotice] = useState('')
  const by = name.trim()
  const ended = view.state === 'ended'
  return (
    <section className="live-panel" aria-labelledby="training-session-title">
      <div className="card-heading">
        <h2 id="training-session-title">{view.scenario.title} · {view.trainee}</h2>
        <span className={`live-pill pill-${view.state}`}>{view.state}</span>
      </div>
      <div className="training-clock">
        <div><span>Simulated time</span><strong>{new Date(view.clock.time).toUTCString().slice(5, 22)} UTC</strong></div>
        <div><span>Elapsed</span><strong>{hours(view.clock.elapsed_h)}</strong></div>
        <div><span>Remaining</span><strong>{hours(view.clock.remaining_h)}</strong></div>
        <div><span>Speed</span><strong>{view.speed}×</strong></div>
        <div className="training-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress(view) * 100)}><i style={{ width: `${progress(view) * 100}%` }} /></div>
      </div>
      {!ended && (
        <div className="live-rec-actions training-controls">
          {view.state === 'paused'
            ? <button type="button" className="live-button live-button-primary" disabled={control.busy} onClick={() => void control.run(() => trainingApi.control('resume', by))}><Play size={14} aria-hidden="true" /> Resume</button>
            : <button type="button" className="live-button" disabled={control.busy} onClick={() => void control.run(() => trainingApi.control('pause', by))}><Pause size={14} aria-hidden="true" /> Pause</button>}
          <label className="training-inline">Speed <input value={speed} inputMode="decimal" onChange={(e) => setSpeed(e.target.value)} placeholder={String(view.speed)} /></label>
          <button type="button" className="live-button" disabled={control.busy || !(Number(speed) >= 1)} onClick={() => void control.run(() => trainingApi.speed(Number(speed), by))}>Set speed</button>
          <button type="button" className="live-button live-button-danger" disabled={control.busy} onClick={() => void control.run(() => trainingApi.control('end', by))}><Square size={14} aria-hidden="true" /> End and debrief</button>
        </div>
      )}
      {!ended && instructor && instructor.pending_events.length > 0 && (
        <div className="training-sub">
          <h3><Zap size={13} aria-hidden="true" /> Bring an event forward</h3>
          <p className="live-note">Starts it now. The session then becomes non-standard and the references are rerun for the debrief.</p>
          <div className="live-rec-actions">
            {instructor.pending_events.map((e) => (
              <button key={e.id} type="button" className="live-button" disabled={control.busy} onClick={() => void control.run(() => trainingApi.inject(e.id, by))}>
                {e.id} <span className="live-note">({e.kind}, due {hours(e.at_h)})</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {!ended && <GridEventForm name={name} />}
      {!ended && (
        <div className="training-sub">
          <h3><Megaphone size={13} aria-hidden="true" /> Send a notice</h3>
          <div className="live-rec-actions">
            <input className="training-notice" value={notice} maxLength={500} onChange={(e) => setNotice(e.target.value)} placeholder="Shown to the trainee as it is" />
            <button type="button" className="live-button" disabled={control.busy || !notice.trim()} onClick={() => void control.run(async () => { await trainingApi.notice(notice.trim(), by); setNotice('') })}>Send</button>
          </div>
        </div>
      )}
      {control.message && <p className="live-alarm" role="alert">{control.message}</p>}
      {view.debrief === 'pending' && <p className="live-note training-pad">Computing the debrief: the reference runs can take a few minutes if they are not cached.</p>}
      {view.debrief === 'failed' && <p className="live-alarm" role="alert">The debrief could not be computed{instructor?.debrief_error ? ` (${instructor.debrief_error})` : ''}. You can start a new session.</p>}
    </section>
  )
}

function HiddenTruth({ instructor }: { instructor: InstructorView }) {
  const t = instructor.truth
  return (
    <section className="live-panel" aria-labelledby="training-truth-title">
      <div className="card-heading"><h2 id="training-truth-title"><Eye size={14} aria-hidden="true" /> Hidden truth</h2><span>Instructor only</span></div>
      <div className="training-clock">
        <div><span>Unit</span><strong>{t.status}</strong></div>
        <div><span>Compressor flow fouling</span><strong>{percentOf(t.fouling_flow)}</strong></div>
        <div><span>Efficiency fouling</span><strong>{percentOf(t.fouling_efficiency)}</strong></div>
        <div><span>Filter ΔP true / measured</span><strong>{t.filter_dp_mbar.toFixed(1)} / {t.filter_dp_measured_mbar?.toFixed(1) ?? '-'} mbar</strong></div>
      </div>
      <p className="live-note">
        Faulty instruments: {t.sensor_faults.length ? t.sensor_faults.join(', ') : 'none'} · Events in force: {t.active_events.length ? t.active_events.join(', ') : 'none'}
        {!instructor.standard && ' · Non-standard session (the instructor changed the events)'}
      </p>
      <p className="live-note">Session so far: {usd(instructor.ledger.net_usd)} net, {instructor.ledger.trips} trip(s), {instructor.ledger.offline_h} h offline.</p>
    </section>
  )
}

function ShadowPanel({ instructor, advisorShown }: { instructor: InstructorView; advisorShown: boolean }) {
  return (
    <section className="live-panel" aria-labelledby="training-shadow-title">
      <div className="card-heading"><h2 id="training-shadow-title">Shadow advisor</h2><span>{advisorShown ? 'Shown to the trainee' : 'Hidden from the trainee'}</span></div>
      <CostRows cost={instructor.shadow.cost_of_waiting} />
      {instructor.shadow.advice.length === 0
        ? <p className="live-empty">No recommendation yet.</p>
        : <ul className="training-list">{instructor.shadow.advice.map((a, i) => <li key={i}><strong>{hours(a.at_h)}</strong> {commandLabel(a.kind)}: {a.text}</li>)}</ul>}
    </section>
  )
}

function ActivityPanel({ view, instructor }: { view: TraineeView; instructor: InstructorView | null }) {
  const rows = [
    ...view.notices.map((n) => ({ at: n.at_h, who: n.source, what: n.text })),
    ...(instructor?.actions ?? []).map((a) => ({ at: a.at_h, who: 'trainee', what: `${commandLabel(a.command, a.mw)} (${a.accepted ? 'accepted' : `refused: ${a.reason}`})` })),
  ].sort((a, b) => a.at - b.at)
  return (
    <section className="live-panel" aria-labelledby="training-activity-title">
      <div className="card-heading"><h2 id="training-activity-title">Notices and the trainee's actions</h2><span>{rows.length}</span></div>
      {rows.length === 0
        ? <p className="live-empty">Nothing yet.</p>
        : <ul className="training-list">{rows.map((r, i) => <li key={i}><strong>{hours(r.at)}</strong> <span className="live-pill">{r.who}</span> {r.what}</li>)}</ul>}
    </section>
  )
}

function DebriefPanel({ debrief }: { debrief: Debrief }) {
  return (
    <section className="live-panel" aria-labelledby="training-debrief-title">
      <div className="card-heading"><h2 id="training-debrief-title">Debrief · {debrief.scenario.title}{debrief.trainee ? ` · ${debrief.trainee}` : ''}</h2><span>{debrief.standard === false ? 'Non-standard' : 'Standard'}</span></div>
      <div className="training-card">
        <p><strong>{debrief.verdict}</strong></p>
        <p>{debrief.teaching_point}</p>
        {debrief.ended_early_h != null && <p>Ended early, after {hours(debrief.ended_early_h)} of {hours(debrief.scenario.duration_h)}. Every run below stops at that hour.</p>}
      </div>
      <table className="training-table">
        <thead><tr><th>Run</th><th>Net</th><th>Trainee vs this run</th><th>Trips</th><th>Washes</th><th>Filter changes</th><th>Offline h</th></tr></thead>
        <tbody>
          {Object.entries(debrief.runs).map(([key, run]) => (
            <tr key={key} className={key === 'trainee' ? 'is-trainee' : undefined}>
              <td>{debrief.labels[key] ?? key}</td>
              <td>{usd(run.total_usd)}</td>
              <td>{key === 'trainee' ? '' : signedUsd(debrief.delta_usd[key])}</td>
              <td>{run.session.trips}</td><td>{run.session.washes}</td><td>{run.session.filter_changes}</td><td>{run.session.offline_h}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="live-note">Net margin over the session plus a common {debrief.tail_days}-day tail, on the simulator's true output and fuel.{debrief.runs.hindsight?.note ? ` Hindsight: ${debrief.runs.hindsight.note}` : ''}</p>
      {debrief.dispatch_met !== null && <p className="live-note">Dispatcher requests met {Math.round(debrief.dispatch_met * 100)} % of the time asked.</p>}
      <ul className="training-list">{debrief.timeline.map((r, i) => <li key={i}><strong>{hours(r.at_h)}</strong> <span className="live-pill">{r.who}</span> {r.what}</li>)}</ul>
      <p className="live-note">{debrief.limits}{debrief.placeholder_economics ? ' Economics here are the advisor\'s placeholders.' : ''}</p>
      {debrief.session_id && <p className="live-note">Saved as data/generated/training/sessions/{debrief.session_id}/debrief.md</p>}
    </section>
  )
}

export default function Instructor() {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [scenarios, setScenarios] = useState<ScenarioCard[]>([])
  const [name, setName] = useState(readName)
  const stream = useTrainingStream(enabled === true)

  useEffect(() => {
    let cancelled = false
    trainingApi.health().then((h) => { if (!cancelled) setEnabled(Boolean(h.training)) }).catch(() => { if (!cancelled) setEnabled(false) })
    trainingApi.scenarios().then((list) => { if (!cancelled) setScenarios(list) }).catch(() => undefined)
    return () => { cancelled = true }
  }, [])

  const onName = (value: string) => {
    setName(value)
    saveName(value)
  }

  if (enabled === null) return <section className="route-loading" aria-busy="true" aria-label="Loading instructor station" />
  const snap = stream.snapshot
  const view = snap?.trainee ?? null
  const instructor = snap?.instructor ?? null
  const running = view !== null && view.state !== 'ended'

  return (
    <div className="overview-page training-page" id="route-outlet">
      <div className="live-status-row">
        <span className={`live-chip link-${stream.link}${snap?.connected ? ' is-connected' : ''}`}>{enabled ? (stream.link === 'open' ? (snap?.connected ? 'Training bus connected' : 'Waiting for the bus') : 'Connecting') : 'Training off'}</span>
        <span className="live-status-text">Training runs on its own simulated unit ({snap?.asset_id || 'TIQ-TRAIN-01'}). Commands reach the plant simulator only.</span>
      </div>
      {!enabled && <Setup />}
      {enabled && !running && <StartPanel scenarios={scenarios} name={name} onName={onName} />}
      {enabled && view && running && (
        <>
          <label className="training-inline training-name">Instructor <input value={name} maxLength={120} onChange={(e) => onName(e.target.value)} placeholder="Your name" /></label>
          <SessionPanel view={view} instructor={instructor} name={name} />
          <div className="training-grid">
            {instructor && <HiddenTruth instructor={instructor} />}
            {instructor && <ShadowPanel instructor={instructor} advisorShown={view.scenario.advisor === 'shown'} />}
          </div>
          <ActivityPanel view={view} instructor={instructor} />
        </>
      )}
      {enabled && view && !running && view.debrief && !snap?.debrief && <SessionPanel view={view} instructor={instructor} name={name} />}
      {enabled && snap?.debrief && <DebriefPanel debrief={snap.debrief} />}
    </div>
  )
}
