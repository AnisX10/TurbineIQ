import type { LiveHealth, LiveTelemetry } from '../../types'
import type { HealthTone } from '../live/liveLogic'
import { filterTone, healthTone, percent } from '../live/liveLogic'

/**
 * A generic onshore single-shaft gas turbine worksite, simplified for display.
 * Positions are in metres (x along the machine axis, y up). It is not a site
 * drawing or an OEM arrangement.
 */
export type SiteAssetId =
  | 'filter_house'
  | 'gas_turbine'
  | 'generator'
  | 'exhaust_stack'
  | 'transformer'
  | 'fuel_gas_skid'
  | 'control_room'
  | 'met_mast'

export interface SiteValue {
  label: string
  value: string
  tag?: string
}

export interface SiteAsset {
  id: SiteAssetId
  label: string
  role: string
  tone: HealthTone
  status: string
  values: SiteValue[]
  /** Where the floating label sits in the scene (metres). */
  labelAt: [number, number, number]
}

export const SITE_ASSET_ORDER: SiteAssetId[] = [
  'filter_house',
  'gas_turbine',
  'generator',
  'exhaust_stack',
  'transformer',
  'fuel_gas_skid',
  'control_room',
  'met_mast',
]

const TONE_STATUS: Record<HealthTone, string> = {
  nominal: 'Within display band',
  health_watch: 'Degrading',
  health_alert: 'Strongly degraded',
}

function tag(latest: LiveTelemetry | null, key: string, digits: number, unit: string): SiteValue[] {
  const value = latest?.tags[key]
  return value === undefined ? [] : [{ label: key, value: `${value.toFixed(digits)} ${unit}`, tag: key }]
}

function worst(...tones: HealthTone[]): HealthTone {
  if (tones.includes('health_alert')) return 'health_alert'
  if (tones.includes('health_watch')) return 'health_watch'
  return 'nominal'
}

export function isRunning(latest: LiveTelemetry | null): boolean {
  return latest?.status === 'running'
}

/** Each worksite asset with the live values and health colour the twin has for it. */
export function siteAssets(latest: LiveTelemetry | null, health: LiveHealth | null, streamOpen: boolean): SiteAsset[] {
  const mean = health?.mean ?? {}
  const compressorTone = healthTone(Math.min(mean.compressor_flow_delta ?? 0, mean.compressor_efficiency_delta ?? 0))
  const turbineTone = healthTone(mean.turbine_efficiency_delta ?? 0)
  const inletTone = filterTone(latest?.tags.FILTER_DP)
  const running = isRunning(latest)
  const unitState = latest ? (running ? 'Running' : `Not running (${latest.status.replaceAll('_', ' ')})`) : 'No sample yet'
  const healthValues: SiteValue[] = health
    ? [
        { label: 'Compressor efficiency', value: percent(mean.compressor_efficiency_delta ?? 0) },
        { label: 'Compressor flow', value: percent(mean.compressor_flow_delta ?? 0) },
        { label: 'Turbine efficiency', value: percent(mean.turbine_efficiency_delta ?? 0) },
      ]
    : []
  const alarm = Boolean(health?.alarm)

  const assets: Record<SiteAssetId, SiteAsset> = {
    filter_house: {
      id: 'filter_house',
      label: 'Inlet filter house',
      role: 'Filters desert air before the compressor. Dust raises the pressure drop.',
      tone: inletTone,
      status: TONE_STATUS[inletTone],
      values: [...tag(latest, 'FILTER_DP', 1, 'mbar'), ...tag(latest, 'CTIM', 1, '°C')],
      labelAt: [0.5, 16.5, -1],
    },
    gas_turbine: {
      id: 'gas_turbine',
      label: 'Gas turbine package',
      role: 'GE 6B.03-class single-shaft unit: compressor, combustor and turbine in an acoustic enclosure.',
      tone: worst(compressorTone, turbineTone),
      status: health ? TONE_STATUS[worst(compressorTone, turbineTone)] : unitState,
      values: [...healthValues, ...tag(latest, 'CPD', 2, 'bar a'), ...tag(latest, 'CTD', 1, '°C')],
      labelAt: [7, 8.2, 0],
    },
    generator: {
      id: 'generator',
      label: 'Generator',
      role: 'Driven through the load gear at the cold end.',
      tone: 'nominal',
      status: unitState,
      values: tag(latest, 'DWATT', 2, 'MW'),
      labelAt: [-11, 7, 3],
    },
    exhaust_stack: {
      id: 'exhaust_stack',
      label: 'Exhaust stack',
      role: 'Simple-cycle exhaust. Exhaust temperature rises as the hot section and compressor degrade.',
      tone: turbineTone,
      status: running ? 'Exhausting' : 'No flow',
      values: tag(latest, 'TTXM', 1, '°C'),
      labelAt: [22.5, 25, 0],
    },
    transformer: {
      id: 'transformer',
      label: 'Step-up transformer',
      role: 'Exports the generator output to the grid.',
      tone: 'nominal',
      status: running ? 'Exporting' : 'Not exporting',
      values: tag(latest, 'DWATT', 2, 'MW'),
      labelAt: [-17, 7, 11],
    },
    fuel_gas_skid: {
      id: 'fuel_gas_skid',
      label: 'Fuel gas skid',
      role: 'Conditions and meters the pipeline gas to the combustor.',
      tone: 'nominal',
      status: running ? 'Supplying' : 'Isolated',
      values: tag(latest, 'FUEL_FLOW', 3, 'kg/s'),
      labelAt: [5, 5.5, 12],
    },
    control_room: {
      id: 'control_room',
      label: 'Control room and twin',
      role: 'Unit control plus the twin services. Twin commands reach the plant simulator only.',
      tone: alarm ? 'health_alert' : 'nominal',
      status: alarm ? 'Sensor check failed' : streamOpen ? 'Twin connected' : 'No live data',
      values: [
        { label: 'Health estimate', value: health ? health.status.replaceAll('_', ' ') : 'none yet' },
        ...(health ? [{ label: 'Relative to', value: health.reference }] : []),
      ],
      labelAt: [-15, 6.5, -15],
    },
    met_mast: {
      id: 'met_mast',
      label: 'Weather mast',
      role: 'Ambient conditions at the simulated hot inland desert site.',
      tone: 'nominal',
      status: 'Measuring',
      values: [...tag(latest, 'AMB_T', 1, '°C'), ...tag(latest, 'AMB_P', 3, 'bar a')],
      labelAt: [29, 14.5, -13],
    },
  }
  // Without a sample nothing has been checked, so no asset is "within its band" or "measuring".
  const noReading = (asset: SiteAsset) => latest === null && asset.tone === 'nominal' && asset.id !== 'control_room'
  return SITE_ASSET_ORDER.map((id) => assets[id]).map((asset) => (noReading(asset) ? { ...asset, status: 'No reading yet' } : asset))
}

export interface SunState {
  /** Sun elevation, −1 (midnight) to 1 (noon). */
  elevation: number
  daylight: number
  position: [number, number, number]
  sky: string
  label: string
}

function mix(a: string, b: string, t: number): string {
  const pa = [1, 3, 5].map((i) => Number.parseInt(a.slice(i, i + 2), 16))
  const pb = [1, 3, 5].map((i) => Number.parseInt(b.slice(i, i + 2), 16))
  return `#${pa.map((v, i) => Math.round(v + (pb[i] - v) * t).toString(16).padStart(2, '0')).join('')}`
}

/**
 * Sun from the sample time. The simulator treats the timestamp hour as local
 * solar time (hottest at 15:00), so the scene does too.
 */
export function sunState(time: string | undefined): SunState {
  const date = time ? new Date(time) : null
  const hour = date && !Number.isNaN(date.getTime()) ? date.getUTCHours() + date.getUTCMinutes() / 60 : 12
  const angle = (Math.PI * (hour - 6)) / 12
  const elevation = Math.sin(angle)
  const daylight = Math.max(0, Math.min(1, (elevation + 0.15) / 0.5))
  const distance = 120
  const position: [number, number, number] = [
    Math.cos(angle) * distance,
    Math.max(6, elevation * distance),
    45,
  ]
  const sky = mix('#0b1220', '#bcd7ea', daylight)
  const label = `${String(Math.floor(hour)).padStart(2, '0')}:${String(Math.round((hour % 1) * 60) % 60).padStart(2, '0')} solar time · ${daylight > 0.5 ? 'day' : daylight > 0 ? 'twilight' : 'night'}`
  return { elevation, daylight, position, sky, label }
}
