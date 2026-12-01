import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { Box as BoxIcon } from 'lucide-react'
import type { LiveHealth, LiveTelemetry } from '../../types'
import { useStageTokens } from '../viewer/stageTokens'
import { isRunning, siteAssets, sunState } from './siteLayout'
import type { SiteAssetId } from './siteLayout'
import type { SiteColours } from './WorksiteScene'
import './Worksite.css'

const WorksiteScene = lazy(() => import('./WorksiteScene').then((module) => ({ default: module.WorksiteScene })))

function hasWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas')
    const context = canvas.getContext('webgl2') ?? canvas.getContext('webgl')
    context?.getExtension('WEBGL_lose_context')?.loseContext()
    return context !== null
  } catch {
    return false
  }
}

function usePrefersReducedMotion(): boolean {
  const [reduce, setReduce] = useState(() => typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)')
    const update = () => setReduce(query.matches)
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  return reduce
}

/** The onshore worksite in 3D, each asset tied to what the twin knows about it. */
export function WorksiteCard({ latest, health, streamOpen, onOpenTurbine }: {
  latest: LiveTelemetry | null
  health: LiveHealth | null
  streamOpen: boolean
  onOpenTurbine: () => void
}) {
  const tokens = useStageTokens()
  const labelLayer = useRef<HTMLDivElement>(null)
  const [selectedId, setSelectedId] = useState<SiteAssetId>('gas_turbine')
  const [webgl] = useState(hasWebGL)
  const reduceMotion = usePrefersReducedMotion()
  const assets = useMemo(() => siteAssets(latest, health, streamOpen), [latest, health, streamOpen])
  const sun = useMemo(() => sunState(latest?.time), [latest?.time])
  const selected = assets.find((asset) => asset.id === selectedId) ?? assets[0]
  const colours: SiteColours = useMemo(() => ({
    steel: '#8b9198',
    enclosure: '#c8ccc6',
    concrete: '#b9b5ad',
    sand: '#d8b98a',
    dune: '#cfac78',
    duct: '#a7adb2',
    watch: tokens.watch,
    alert: tokens.alert,
    selected: tokens.selected,
  }), [tokens.watch, tokens.alert, tokens.selected])

  return (
    <section className="viewer-panel panel worksite-panel" aria-labelledby="worksite-title">
      <div className="viewer-heading">
        <div><h2 id="worksite-title">Worksite</h2><p>Onshore GE 6B.03-class unit · simplified generic layout, not a site drawing</p></div>
        <span className="model-state" role="status">{sun.label}</span>
      </div>
      <div className="stage-viewport worksite-viewport">
        {webgl ? (
          <Suspense fallback={<div className="worksite-loading">Loading the 3D worksite…</div>}>
            <div className="viewer-stage">
            <div className="viewer-html-layer worksite-label-layer" ref={labelLayer} />
            <WorksiteScene portal={labelLayer as RefObject<HTMLElement>} assets={assets} selectedId={selectedId} onSelect={setSelectedId} sun={sun} running={isRunning(latest)} colours={colours} reduceMotion={reduceMotion} />
            </div>
          </Suspense>
        ) : <div className="worksite-loading">WebGL is unavailable. The asset list below shows the same live values.</div>}
        <div className="viewer-note">Orbit with drag. Pan with right-drag. Zoom with scroll. Click an asset or its label to inspect it.</div>
      </div>
      <div className="worksite-assets" role="group" aria-label="Worksite assets">
        {assets.map((asset) => (
          <button key={asset.id} type="button" className={`worksite-asset tone-${asset.tone}`} aria-pressed={asset.id === selected.id} onClick={() => setSelectedId(asset.id)}>
            <span className="worksite-dot" aria-hidden="true" />{asset.label}
          </button>
        ))}
      </div>
      <div className="worksite-detail" aria-live="polite">
        <div className="worksite-detail-head">
          <strong>{selected.label}</strong>
          <span className={`live-pill pill-${selected.tone}`}>{selected.status}</span>
        </div>
        <p>{selected.role}</p>
        {selected.values.length > 0 ? (
          <dl>
            {selected.values.map((value) => <div key={value.label}><dt>{value.label}</dt><dd>{value.value}</dd></div>)}
          </dl>
        ) : <p className="live-note">No live value for this asset yet.</p>}
        {selected.id === 'gas_turbine' && (
          <button type="button" className="live-button button-quiet" onClick={onOpenTurbine}><BoxIcon size={14} aria-hidden="true" /> Open the turbine in 3D</button>
        )}
      </div>
    </section>
  )
}
