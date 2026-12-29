export interface TwinMetric {
  key: string
  label: string
  value: number | boolean
  unit: string
  provenance: string
  reference_value: number | null
}

export interface TwinComponentState {
  component_id: string
  label: string
  status: string
  status_label: string
  summary: string
  metrics: TwinMetric[]
}

export interface TwinSnapshot {
  asset_id: string
  sample_index: number
  timestamp_utc: string
  scenario_id: string
  scenario_name: string
  seed: number
  ambient_temperature_c: number
  ambient_pressure_kpa: number
  compressor_efficiency_assumption: number
  compressor_discharge_temperature_k: number
  reference_compressor_discharge_temperature_k: number
  turbine_inlet_temperature_k: number
  exhaust_temperature_k: number
  reference_exhaust_temperature_k: number
  model_electrical_power_kw: number
  synthetic_truth_electrical_power_kw: number
  synthetic_observed_power_kw: number
  power_residual_kw: number
  residual_percent: number
  sensor_fault_label: string
  sensor_fault_injected: boolean
  residual_screen_flag: boolean
  screen_status: string
  scenario_perturbation_label: string
  components: TwinComponentState[]
  data_provenance: string
}

export interface ScenarioDefinition {
  scenario_id: string
  name: string
  description: string
  synthetic_only: boolean
  sample_interval_minutes: number
}

export interface TimelinePoint {
  timestamp_utc: string
  model_electrical_power_kw: number
  synthetic_truth_electrical_power_kw: number
  observed_electrical_power_kw: number
  power_residual_kw: number
  anomaly_flag: boolean
  robust_z_score: number
  [key: string]: string | number | boolean | null
}

export interface TwinRunMetadata {
  asset_id: string
  scenario_id: string
  scenario_name: string
  scenario_description: string
  seed: number
  sample_count: number
  sample_interval_minutes: number
  model_name: string
  synthetic_only: boolean
  data_provenance: string
}

export interface TwinRunPayload {
  run: TwinRunMetadata
  snapshot: TwinSnapshot
  snapshots: TwinSnapshot[]
  timeline: TimelinePoint[]
}

export interface EvidenceHit {
  text: string
  citation: string
  source: string
  page_number: number | null
  section: string | null
  score: number
}

export interface EvidenceResponse {
  query: string
  mode: string
  evidence: EvidenceHit[]
  no_evidence: boolean
}

export interface AssistantResponse {
  answer: string
  mode: string
  warning: string | null
  tool_calls: Array<{ name: string; arguments: Record<string, unknown>; result: Record<string, unknown> }>
  synthetic_only: boolean
}

export interface SelectedTwinSelection {
  scenario_id: string
  seed: number
  sample_index: number
  selected_component_id: string
}

// Live twin (Phase 6): what the twin believes about the running simulator.
export interface LiveTelemetry {
  time: string
  asset_id: string
  seq: number
  status: string
  tags: Record<string, number>
}

export interface LiveSensorAlarm {
  statistic: number
  suspect: string | null
  bias_estimate: number | null
  fit_ratio: number | null
}

export interface LiveHealth {
  time: string
  status: string
  mean: Record<string, number>
  std: Record<string, number>
  parity_statistic: number | null
  alarm: LiveSensorAlarm | null
  excluded_sensors: string[]
  reference: string
  model_rev: string
}

export interface LiveRecommendation {
  id: number
  kind: string
  justification: string
  /** expired: it no longer applies (an earlier run, or the work was done another way); see reason. */
  status: 'open' | 'approved' | 'rejected' | 'expired'
  reason?: string | null
  time?: string
}

export interface LiveAck {
  command: { command?: string; mw?: number; request_id?: string } | null
  accepted: boolean
  reason: string | null
  time?: string
}

export type GridEventKind = 'line_trip' | 'frequency_dip' | 'high_frequency' | 'voltage_sag'

export interface GridEvent {
  id: string
  kind: GridEventKind
  label: string
  detail: string
  started_at: string
  ended_at: string | null
  active: boolean
}

/** Switchyard and grid (synthetic), as /api/live/grid reads it from the telemetry. */
export interface GridStatus {
  available: boolean
  synthetic: boolean
  time: string | null
  unit_status: string | null
  breakers: { generator: 'open' | 'closed' | null; line: 'open' | 'closed' | null }
  frequency_hz: number | null
  hv_bus_kv: number | null
  export_mw: number | null
  export_mvar: number | null
  transformer_oil_c: number | null
  events: GridEvent[]
}

export interface LiveSnapshot {
  asset_id: string
  connected: boolean
  telemetry: LiveTelemetry[]
  health: LiveHealth[]
  recommendations: LiveRecommendation[]
  acks: LiveAck[]
  grid?: GridStatus
  simulator_only: boolean
}

export type LiveEvent =
  | { type: 'snapshot'; data: LiveSnapshot }
  | { type: 'telemetry'; data: LiveTelemetry }
  | { type: 'health'; data: LiveHealth }
  | { type: 'recommendation'; data: LiveRecommendation }
  | { type: 'decision'; data: { id: number; status: 'approved' | 'rejected' | 'expired'; reason?: string | null } }
  | { type: 'ack'; data: LiveAck }
  | { type: 'grid'; data: GridStatus }
  | { type: 'connection'; data: { connected: boolean } }
