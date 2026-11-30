import { useState } from 'react'
import type { PointerEvent } from 'react'
import { MapPin } from 'lucide-react'
import type { LiveTelemetry } from '../../types'
import { siteSummary } from './liveLogic'

const W = 320
const H = 72
const PAD = { left: 4, right: 4, top: 8, bottom: 8 }

function hourLabel(value: string): string {
  return new Date(value).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function AmbientSpark({ history, minC, maxC }: { history: { time: string; value: number }[]; minC: number; maxC: number }) {
  const [hover, setHover] = useState<number | null>(null)
  if (history.length < 2) return null
  const lo = minC - 0.5
  const hi = maxC + 0.5
  const x = (i: number) => PAD.left + (i / (history.length - 1)) * (W - PAD.left - PAD.right)
  const y = (v: number) => PAD.top + ((hi - v) / (hi - lo)) * (H - PAD.top - PAD.bottom)
  const path = history.map((point, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(point.value).toFixed(1)}`).join('')
  const onMove = (event: PointerEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    setHover(Math.max(0, Math.min(history.length - 1, Math.round(((event.clientX - box.left) / box.width) * (history.length - 1)))))
  }
  const point = hover === null ? null : history[hover]
  return (
    <div className="site-spark">
      <div className="site-spark-head">
        <span>Ambient temperature, last 24 h</span>
        <span>{point ? `${hourLabel(point.time)} · ${point.value.toFixed(1)} °C` : `${minC.toFixed(1)} to ${maxC.toFixed(1)} °C`}</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Ambient temperature over the last 24 hours, from ${minC.toFixed(1)} to ${maxC.toFixed(1)} °C`}>
        <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={2} vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
        {point && hover !== null && <line x1={x(hover)} x2={x(hover)} y1={0} y2={H} stroke="var(--control-strong)" vectorEffect="non-scaling-stroke" />}
        <rect x={0} y={0} width={W} height={H} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
    </div>
  )
}

/** The onshore worksite the twin's plant simulator stands in for. */
export function SitePanel({ telemetry }: { telemetry: LiveTelemetry[] }) {
  const site = siteSummary(telemetry)
  return (
    <section className="live-panel site-panel" aria-labelledby="site-title">
      <div className="card-heading"><h2 id="site-title">Site</h2><span><MapPin size={13} aria-hidden="true" /> Simulated</span></div>
      <p className="site-lede">Onshore, hot inland desert. Conditions are illustrative for inland North Africa, not measured at a real location.</p>
      {site ? (
        <>
          <div className="site-values">
            <div><span>Ambient</span><strong>{site.ambientC.toFixed(1)}<span className="unit">°C</span></strong><small>AMB_T</small></div>
            <div><span>Pressure</span><strong>{site.pressureBar !== undefined ? site.pressureBar.toFixed(3) : '—'}<span className="unit">bar a</span></strong><small>AMB_P</small></div>
            <div><span>Compressor inlet</span><strong>{site.inletC !== undefined ? site.inletC.toFixed(1) : '—'}<span className="unit">°C</span></strong><small>CTIM</small></div>
          </div>
          <AmbientSpark history={site.history} minC={site.minC} maxC={site.maxC} />
        </>
      ) : <p className="live-empty">Site conditions appear with the first sample.</p>}
      <ul className="site-effects">
        <li>Hot afternoons lower output and raise exhaust temperature; the twin corrects health for ambient.</li>
        <li>Desert dust loads the inlet filter (filter ΔP above) and fouls the compressor, which the washes recover.</li>
      </ul>
    </section>
  )
}
