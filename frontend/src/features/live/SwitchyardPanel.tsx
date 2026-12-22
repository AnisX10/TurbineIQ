import { UtilityPole } from 'lucide-react'
import type { GridEvent, GridStatus } from '../../types'
import './Switchyard.css'

type BreakerState = 'open' | 'closed' | null

function clock(value: string): string {
  return `${new Date(value).toUTCString().slice(5, 22)} UTC`
}

function reading(value: number | null, digits: number): string {
  return value === null ? '—' : value.toFixed(digits)
}

/** A breaker on the one-line diagram: filled and in line when closed, hollow with a gap when open. */
function Breaker({ x, state, label }: { x: number; state: BreakerState; label: string }) {
  return (
    <g className={`yard-breaker is-${state ?? 'unknown'}`}>
      <rect x={x - 11} y={39} width={22} height={22} rx={2} />
      <text x={x} y={82}>{label}</text>
      <text x={x} y={97} className="yard-state">{state ?? 'no data'}</text>
    </g>
  )
}

function OneLine({ grid }: { grid: GridStatus }) {
  const { generator, line } = grid.breakers
  const energised = line === 'closed'
  const wire = (live: boolean) => `yard-wire ${live ? 'is-live' : ''}`
  return (
    <svg
      className="yard-diagram"
      viewBox="0 0 560 110"
      role="img"
      aria-label={`One-line diagram: generator, generator breaker ${generator ?? 'unknown'}, step-up transformer, HV bus, line breaker ${line ?? 'unknown'}, grid`}
    >
      <path className={wire(generator === 'closed')} d="M56 50H119" />
      <path className={wire(energised)} d="M141 50H206M246 50H320M320 50H389" />
      <path className={wire(energised)} d="M411 50H492" />
      <circle className="yard-part" cx={36} cy={50} r={20} />
      <text x={36} y={55} className="yard-symbol">G</text>
      <text x={36} y={97}>Generator</text>
      <Breaker x={130} state={generator} label="Generator breaker" />
      <circle className="yard-part" cx={218} cy={50} r={13} />
      <circle className="yard-part" cx={234} cy={50} r={13} />
      <text x={226} y={97}>Transformer</text>
      <path className={`yard-bus ${energised ? 'is-live' : ''}`} d="M320 22V78" />
      <text x={320} y={97}>HV bus</text>
      <Breaker x={400} state={line} label="Line breaker" />
      <path className="yard-part" d="M492 74 510 26 528 74M497 60H523M503 45H517" />
      <text x={510} y={97}>Grid</text>
    </svg>
  )
}

function EventRow({ event }: { event: GridEvent }) {
  return (
    <li>
      <span className={`live-pill ${event.active ? 'pill-open' : ''}`}>{event.active ? 'in force' : 'ended'}</span>
      <strong>{event.label}</strong>
      <span>{event.detail}</span>
      <span className="yard-when">{clock(event.started_at)}{event.ended_at ? ` to ${clock(event.ended_at)}` : ''}</span>
    </li>
  )
}

/** The switchyard past the generator terminals: breakers, readings and grid events, all synthetic. */
export function SwitchyardPanel({ grid }: { grid: GridStatus | undefined }) {
  const active = grid?.events.filter((event) => event.active) ?? []
  return (
    <section className="live-panel yard-panel" aria-labelledby="yard-title">
      <div className="card-heading"><h2 id="yard-title">Switchyard and grid</h2><span><UtilityPole size={13} aria-hidden="true" /> Synthetic</span></div>
      {!grid?.available ? <p className="live-empty">No switchyard readings in this telemetry yet.</p> : (
        <>
          <div className="yard-announce" role="status">
            {active.length > 0 && <p className="yard-banner">{active.map((event) => event.label).join(' · ')}</p>}
          </div>
          <div className="yard-body">
            <div className="yard-scroll" role="group" aria-label="One-line diagram" tabIndex={0}><OneLine grid={grid} /></div>
            <dl className="yard-values">
              <div><dt>Frequency</dt><dd>{reading(grid.frequency_hz, 2)}<span className="unit">Hz</span></dd></div>
              <div><dt>HV bus</dt><dd>{reading(grid.hv_bus_kv, 1)}<span className="unit">kV</span></dd></div>
              <div><dt>Export</dt><dd>{reading(grid.export_mw, 2)}<span className="unit">MW</span></dd></div>
              <div><dt>Reactive</dt><dd>{reading(grid.export_mvar, 1)}<span className="unit">MVAr</span></dd></div>
              <div><dt>Transformer oil</dt><dd>{reading(grid.transformer_oil_c, 1)}<span className="unit">°C</span></dd></div>
            </dl>
          </div>
          {grid.events.length > 0
            ? <ul className="yard-events" aria-label="Grid events">{grid.events.map((event) => <EventRow key={event.id} event={event} />)}</ul>
            : <p className="live-empty">No grid event since this page's data began.</p>}
          <p className="live-note yard-note">Readings come from a simple steady-state grid model, not a real switchyard. Events are read from the breakers, frequency and voltage above.</p>
        </>
      )}
    </section>
  )
}
