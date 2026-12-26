import { useCallback, useEffect, useRef, useState } from 'react'
import { CalendarDays, Check, ClipboardList, Plus, ShieldCheck, Users, X } from 'lucide-react'
import { useTurbineStore } from '../../app/useTurbineStore'
import { EngineOfflineBanner } from '../../components/ui/EngineOfflineBanner'
import { recommendationTitle } from '../live/liveLogic'
import { COLUMNS, calendarRows, change, column, dayLabel, fromField, isWaiting, nextStep, shortTime, toField } from './workOrderLogic'
import type { Board, JobKind, WorkOrder } from './workOrderLogic'
import { workOrdersApi } from './workOrdersApi'
import '../overview/Overview.css'
import '../live/Live.css'
import './WorkOrders.css'

const NAME_KEY = 'turbineiq.decidedBy' // the same name as on the live page
const POLL_MS = 2000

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

/** The board, read again every two seconds while the page is visible. */
function useBoard(enabled: boolean) {
  const [board, setBoard] = useState<Board | null>(null)
  const [error, setError] = useState('')
  const latest = useRef(0)
  const refresh = useCallback(async () => {
    const turn = ++latest.current
    try {
      const next = await workOrdersApi.board()
      if (turn !== latest.current) return // a newer read is on its way
      setBoard(next)
      setError('')
    } catch (problem) {
      if (turn === latest.current) setError(problem instanceof Error ? problem.message : 'The board could not be read.')
    }
  }, [])
  useEffect(() => {
    if (!enabled) return
    const tick = () => { if (!document.hidden) void refresh() }
    const first = window.setTimeout(tick, 0)
    const timer = window.setInterval(tick, POLL_MS)
    return () => { window.clearTimeout(first); window.clearInterval(timer) }
  }, [enabled, refresh])
  return { board, error, refresh }
}

type Run = (action: () => Promise<unknown>) => Promise<boolean>

function OrderCard({ order, crews, name, refresh }: { order: WorkOrder; crews: string[]; name: string; refresh: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [start, setStart] = useState('')
  const [crew, setCrew] = useState('')
  const by = name.trim()
  const off = busy || !by
  const run: Run = async (action) => {
    setBusy(true)
    setMessage('')
    try {
      await action()
      await refresh()
      return true
    } catch (problem) {
      setMessage(problem instanceof Error ? problem.message : 'That was not carried out.')
      return false
    } finally {
      setBusy(false)
    }
  }
  const chosenCrew = crew || order.crew || crews[0] || ''
  const chosenStart = start || toField(order.planned_start)
  const waiting = isWaiting(order)
  const step = nextStep(order)
  return (
    <article className="work-card" aria-label={`${order.id}, ${recommendationTitle(order.kind)}`}>
      <div className="work-card-head"><strong>{recommendationTitle(order.kind)}</strong><span>{order.id}</span></div>
      <dl>
        {order.started_at
          ? <><div><dt>Started</dt><dd>{shortTime(order.started_at)}</dd></div>{order.finished_at && <div><dt>Finished</dt><dd>{shortTime(order.finished_at)}</dd></div>}</>
          : <div><dt>Start</dt><dd>{order.planned_start ? shortTime(order.planned_start) : 'not planned'}</dd></div>}
        <div><dt>Crew</dt><dd>{order.crew ?? 'none yet'}</dd></div>
        <div><dt>Time off line</dt><dd>{order.duration_h} h</dd></div>
      </dl>
      {step && <p className={order.approved ? 'work-step is-approved' : 'work-step'}>{step}</p>}
      {order.reason && order.state !== 'done' && <p className="live-error">{order.reason}</p>}
      <details><summary>Why</summary><p>{order.justification}</p>{order.recommendation_id !== null && <p>From recommendation #{order.recommendation_id}.</p>}</details>
      {waiting && (
        <div className="work-actions">
          {order.state === 'draft' && <button type="button" className="live-button live-button-primary" disabled={off} onClick={() => void run(() => workOrdersApi.plan(order.id, by, null))}><CalendarDays size={14} aria-hidden="true" /> Next free slot</button>}
          {order.state === 'planned' && (
            <>
              <label>Crew<select value={chosenCrew} onChange={(e) => setCrew(e.target.value)}>{crews.map((c) => <option key={c}>{c}</option>)}</select></label>
              <button type="button" className="live-button live-button-primary" disabled={off} onClick={() => void run(() => workOrdersApi.assign(order.id, by, chosenCrew))}><Users size={14} aria-hidden="true" /> Assign</button>
            </>
          )}
          {order.state === 'assigned' && !order.approved && <button type="button" className="live-button live-button-primary" disabled={off} onClick={() => void run(() => workOrdersApi.approve(order.id, by))}><Check size={14} aria-hidden="true" /> Approve (simulator)</button>}
          <details className="work-slot">
            <summary>{order.planned_start ? 'Change the start' : 'Choose the start'}</summary>
            <label>Start, simulated UTC<input type="datetime-local" step={900} value={chosenStart} onChange={(e) => setStart(e.target.value)} /></label>
            <button type="button" className="live-button button-quiet" disabled={off || !fromField(chosenStart)} onClick={() => void run(() => workOrdersApi.plan(order.id, by, fromField(chosenStart))).then((ok) => { if (ok) setStart('') })}>Plan</button>
          </details>
          <button type="button" className="live-button button-quiet" disabled={off} onClick={() => void run(() => workOrdersApi.cancel(order.id, by))}><X size={14} aria-hidden="true" /> Cancel job</button>
        </div>
      )}
      {message && <p className="live-error" role="alert">{message}</p>}
    </article>
  )
}

const CREW_STATE = { available: 'available', working: 'working', off_shift: 'off shift', absent: 'absent' }
const SHIFT_TEXT = { absent: 'Absent', off: 'Off' }

function CrewCalendar({ board }: { board: Board }) {
  const rows = calendarRows(board)
  return (
    <section className="live-panel" aria-labelledby="work-calendar-title">
      <div className="card-heading"><h2 id="work-calendar-title">Crew calendar</h2><span>Synthetic crews</span></div>
      <div className="work-scroll" role="group" aria-label="Crew calendar, scrolls sideways" tabIndex={0}>
        <table className="work-calendar">
          <thead><tr><th scope="col">Crew</th>{rows[0]?.cells.map(({ shift }) => <th scope="col" key={shift.date}>{dayLabel(shift.date)}</th>)}</tr></thead>
          <tbody>
            {rows.map((row) => {
              const now = board.crews.find((crew) => crew.name === row.crew)
              return (
                <tr key={row.crew}>
                  <th scope="row">{row.crew}<span>{now && CREW_STATE[now.state]}{now?.work_order && ` on ${now.work_order}`}</span></th>
                  {row.cells.map(({ shift, jobs }) => (
                    <td key={shift.date} className={`is-${shift.status}`}>
                      {shift.status === 'on_shift' ? `${shift.start!.slice(11, 13)}–${shift.end!.slice(11, 13)}` : SHIFT_TEXT[shift.status]}
                      {jobs.map((job) => <span className={`work-job is-${job.state}`} key={job.id}>{job.id}<br />{job.kind === 'offline_wash' ? 'Wash' : 'Filter'} {(job.started_at ?? job.planned_start)!.slice(11, 16)}</span>)}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="live-note work-pad">A job must fit inside one shift: 8 h for a wash, 4 h for a filter change. Shifts and absences are made up. They bind this board only, not the direct commands on the live page.</p>
    </section>
  )
}

function MaintenanceLog({ board }: { board: Board }) {
  return (
    <section className="live-panel" aria-labelledby="work-log-title">
      <div className="card-heading"><h2 id="work-log-title">Wash and filter log</h2><span>{board.log.length} job{board.log.length === 1 ? '' : 's'}</span></div>
      {board.log.length === 0 ? <p className="live-empty">Every wash and filter change is logged here, also those started from the live page.</p> : (
        <>
          <div className="work-scroll" role="group" aria-label="Wash and filter log, scrolls sideways" tabIndex={0}>
            <table className="work-log">
              <thead><tr><th scope="col">Job</th><th scope="col">Started</th><th scope="col">Back on line</th><th scope="col">Crew</th><th scope="col">Order</th><th scope="col">Output, MW</th><th scope="col">Heat rate, kJ/kWh</th><th scope="col">Filter ΔP, mbar</th><th scope="col">Ambient, °C</th></tr></thead>
              <tbody>
                {board.log.map((entry, i) => (
                  // A restarted simulator can log the same job at the same hour again. Newest first.
                  <tr key={board.log.length - i}>
                    <td>{entry.kind === 'offline_wash' ? 'Wash' : 'Filter change'}{entry.cause === 'trip' && ' after a trip'}</td>
                    <td>{shortTime(entry.started_at)}</td>
                    <td>{entry.finished_at ? shortTime(entry.finished_at) : 'in progress'}</td>
                    <td>{entry.crew}</td>
                    <td>{entry.work_order ?? '—'}</td>
                    <td>{change(entry, 'DWATT', 2)}</td>
                    <td>{change(entry, 'heat_rate_kj_kwh', 0)}</td>
                    <td>{change(entry, 'FILTER_DP', 1)}</td>
                    <td>{change(entry, 'AMB_T', 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="live-note work-pad">Raw readings just before and just after. Output also changes with the ambient temperature, so do not read the difference as the gain from the job.</p>
        </>
      )}
    </section>
  )
}

export default function WorkOrders() {
  const { state } = useTurbineStore()
  const enabled = state.liveTwin === true
  const { board, error, refresh } = useBoard(enabled)
  const [name, setName] = useState(readName)
  const [message, setMessage] = useState('')

  if (state.engineStatus === 'offline') return <div className="overview-page live-page" id="route-outlet"><EngineOfflineBanner /></div>
  if (state.liveTwin === null) return <div className="overview-page live-page" id="route-outlet" aria-busy="true"><p className="live-empty">Checking whether the live bridge is running…</p></div>
  if (!enabled) return (
    <div className="overview-page live-page" id="route-outlet">
      <section className="live-panel live-setup" aria-labelledby="work-setup-title">
        <div className="card-heading"><h2 id="work-setup-title">Work orders need the live twin</h2><span><ShieldCheck size={13} aria-hidden="true" /> Simulator only</span></div>
        <p>Jobs are planned against the running plant simulator. The <a className="work-link" href="#/live">live twin page</a> lists the commands that start it.</p>
      </section>
    </div>
  )

  const crews = board?.crews.map((crew) => crew.name) ?? []
  const cancelled = board?.orders.filter((order) => order.state === 'cancelled') ?? []
  const create = async (kind: JobKind) => {
    setMessage('')
    try {
      await workOrdersApi.create(kind, name.trim())
      await refresh()
    } catch (problem) {
      setMessage(problem instanceof Error ? problem.message : 'The job was not created.')
    }
  }

  return (
    <div className="overview-page live-page work-page" id="route-outlet" aria-busy={!board}>
      <div className="live-status-row">
        <span className="live-chip"><ShieldCheck size={13} aria-hidden="true" /> Commands go to the plant simulator only</span>
        <span className="live-status-text">Simulated time {board?.now ? `${shortTime(board.now)} UTC` : 'not known yet'}</span>
      </div>
      {error && <p className="live-alarm" role="alert">{error}</p>}
      <div className="work-toolbar">
        <label htmlFor="work-by">Your name</label>
        <input id="work-by" className="live-input" value={name} maxLength={120} placeholder="Recorded with each step" autoComplete="name" onChange={(e) => { setName(e.target.value); saveName(e.target.value) }} />
        <button type="button" className="live-button button-quiet" disabled={!name.trim()} onClick={() => void create('offline_wash')}><Plus size={14} aria-hidden="true" /> Wash job</button>
        <button type="button" className="live-button button-quiet" disabled={!name.trim()} onClick={() => void create('filter_change')}><Plus size={14} aria-hidden="true" /> Filter job</button>
        {message && <span className="live-error" role="alert">{message}</span>}
      </div>
      {board && (
        <>
          <section className="work-board" aria-label="Work order board">
            {COLUMNS.map(({ state: key, label, empty }) => {
              const orders = column(board.orders, key)
              return (
                <section className="work-column" key={key} aria-label={label}>
                  <h2><ClipboardList size={13} aria-hidden="true" /> {label} <span>{board.orders.filter((order) => order.state === key).length}</span></h2>
                  {orders.map((order) => <OrderCard key={order.id} order={order} crews={crews} name={name} refresh={refresh} />)}
                  {orders.length === 0 && <p className="live-note">{empty}</p>}
                </section>
              )
            })}
          </section>
          {cancelled.length > 0 && (
            <details className="work-cancelled"><summary>Cancelled jobs ({cancelled.length})</summary>
              <ul>{cancelled.map((order) => <li key={order.id}><strong>{order.id}</strong> {recommendationTitle(order.kind)}. {order.reason}</li>)}</ul>
            </details>
          )}
          {board.calendar.length > 0 && <CrewCalendar board={board} />}
          <MaintenanceLog board={board} />
        </>
      )}
    </div>
  )
}
