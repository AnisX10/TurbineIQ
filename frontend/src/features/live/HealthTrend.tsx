import { useEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import type { LiveHealth } from '../../types'
import { HEALTH_LABELS, percent } from './liveLogic'

const KEYS = Object.keys(HEALTH_LABELS)
const SERIES: Record<string, string> = {
  compressor_flow_delta: 'var(--series-1)',
  compressor_efficiency_delta: 'var(--series-2)',
  turbine_efficiency_delta: 'var(--series-3)',
}
const SHORT: Record<string, string> = {
  compressor_flow_delta: 'Flow',
  compressor_efficiency_delta: 'η comp.',
  turbine_efficiency_delta: 'η turb.',
}

const HEIGHT = 220
const PAD = { left: 52, right: 70, top: 12, bottom: 26 }

function time(value: string): string {
  return new Date(value).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

/** Estimated health deltas with ±2σ bands, one shared % axis. */
export function HealthTrend({ health }: { health: LiveHealth[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const points = health.filter((item) => KEYS.every((key) => Number.isFinite(item.mean[key])))
  const drawable = points.length >= 2
  // Draw in real pixels so axis text stays legible at phone width.
  const plotRef = useRef<HTMLDivElement>(null)
  const [WIDTH, setWidth] = useState(720)
  useEffect(() => {
    const node = plotRef.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(280, Math.round(entry.contentRect.width))))
    observer.observe(node)
    return () => observer.disconnect()
  }, [drawable])
  if (!drawable) return <p className="live-empty">The trend appears after two health estimates.</p>

  const values = points.flatMap((item) => KEYS.flatMap((key) => [item.mean[key] - 2 * item.std[key], item.mean[key] + 2 * item.std[key]]))
  const lo = Math.min(-0.005, ...values)
  const hi = Math.max(0.005, ...values)
  const plotW = WIDTH - PAD.left - PAD.right
  const x = (i: number) => PAD.left + (i / (points.length - 1)) * plotW
  const y = (v: number) => PAD.top + ((hi - v) / (hi - lo)) * (HEIGHT - PAD.top - PAD.bottom)
  const line = (key: string) => points.map((item, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(item.mean[key]).toFixed(1)}`).join('')
  const band = (key: string) => {
    const upper = points.map((item, i) => `${x(i).toFixed(1)},${y(item.mean[key] + 2 * item.std[key]).toFixed(1)}`)
    const lower = points.map((item, i) => `${x(i).toFixed(1)},${y(item.mean[key] - 2 * item.std[key]).toFixed(1)}`).reverse()
    return `M${upper.join('L')}L${lower.join('L')}Z`
  }
  const last = points[points.length - 1]
  // Direct end labels, nudged apart so they never overlap.
  const labelY = KEYS.map((key) => ({ key, y: y(last.mean[key]) })).sort((a, b) => a.y - b.y)
  for (let i = 1; i < labelY.length; i += 1) labelY[i].y = Math.max(labelY[i].y, labelY[i - 1].y + 13)

  const onMove = (event: PointerEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const ratio = (event.clientX - box.left) / box.width
    setHover(Math.max(0, Math.min(points.length - 1, Math.round(ratio * (points.length - 1)))))
  }
  const hovered = hover === null ? null : points[hover]

  return (
    <figure className="live-trend">
      <div className="live-trend-plot" ref={plotRef}>
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`Estimated health change over ${points.length} estimates, with ±2σ bands. Table view below.`}>
          {[hi, (hi + lo) / 2, lo].map((tick) => (
            <g key={tick}>
              <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(tick)} y2={y(tick)} className="live-grid" />
              <text x={PAD.left - 6} y={y(tick) + 4} textAnchor="end" className="live-axis">{percent(tick, 1)}</text>
            </g>
          ))}
          <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(0)} y2={y(0)} className="live-zero" />
          {KEYS.map((key) => <path key={`band-${key}`} d={band(key)} fill={SERIES[key]} opacity={0.12} />)}
          {KEYS.map((key) => <path key={key} d={line(key)} fill="none" stroke={SERIES[key]} strokeWidth={2} strokeLinejoin="round" />)}
          {labelY.map(({ key, y: ly }) => (
            <g key={`label-${key}`}>
              <circle cx={x(points.length - 1)} cy={y(last.mean[key])} r={4} fill={SERIES[key]} stroke="var(--surface)" strokeWidth={2} />
              <text x={WIDTH - PAD.right + 8} y={ly + 4} className="live-end-label">{SHORT[key]}</text>
            </g>
          ))}
          <text x={PAD.left} y={HEIGHT - 6} className="live-axis">{time(points[0].time)}</text>
          <text x={WIDTH - PAD.right} y={HEIGHT - 6} textAnchor="end" className="live-axis">{time(last.time)}</text>
          {hover !== null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={HEIGHT - PAD.bottom} className="live-crosshair" />
              {KEYS.map((key) => <circle key={key} cx={x(hover)} cy={y(points[hover].mean[key])} r={4} fill={SERIES[key]} stroke="var(--surface)" strokeWidth={2} />)}
            </g>
          )}
          <rect x={PAD.left} y={PAD.top} width={plotW} height={HEIGHT - PAD.top - PAD.bottom} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
        </svg>
        {hovered && hover !== null && (
          <div className="live-tooltip" style={{ left: `${(x(hover) / WIDTH) * 100}%` }} role="status">
            <div className="live-tooltip-time">{time(hovered.time)}</div>
            {KEYS.map((key) => (
              <div key={key} className="live-tooltip-row">
                <span className="legend-swatch" style={{ background: SERIES[key] }} />
                <span>{HEALTH_LABELS[key]}</span>
                <strong>{percent(hovered.mean[key])}</strong>
              </div>
            ))}
          </div>
        )}
      </div>
      <figcaption className="live-legend">
        {KEYS.map((key) => <span key={key}><span className="legend-swatch" style={{ background: SERIES[key] }} />{HEALTH_LABELS[key]} ({SHORT[key]})</span>)}
        <span className="legend-note">Shaded: ±2σ</span>
      </figcaption>
      <details className="live-table">
        <summary>Table view (last 12 estimates)</summary>
        <table>
          <thead><tr><th scope="col">Time</th>{KEYS.map((key) => <th key={key} scope="col">{HEALTH_LABELS[key]}</th>)}</tr></thead>
          <tbody>
            {points.slice(-12).reverse().map((item) => (
              <tr key={item.time}>
                <td>{time(item.time)}</td>
                {KEYS.map((key) => <td key={key}>{percent(item.mean[key])} ± {(2 * item.std[key] * 100).toFixed(2)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}
