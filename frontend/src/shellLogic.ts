import type { ScenarioDefinition, TwinRunPayload, TwinSnapshot } from './types'
import type { RoutePage } from './app/router'
export type { RoutePage, ThemePreference } from './app/router'
export type EngineStatus = 'checking' | 'connected' | 'offline'

/** Pages about the simulated unit; the others show the synthetic demo. */
export function onPlantSimulator(page: RoutePage): boolean {
  return page === 'live' || page === 'work-orders' || page === 'instructor'
}

export function getBoundaryDetails({
  run,
  snapshot,
  scenario,
  scenarioId,
}: {
  run: TwinRunPayload | null
  snapshot: TwinSnapshot | null
  scenario: ScenarioDefinition | undefined
  scenarioId: string
}): { modelName: string; provenance: string; scenario: string } {
  return {
    modelName: run?.run.model_name ?? 'Simplified open-cycle reference model',
    provenance: snapshot?.data_provenance ?? 'Locally generated synthetic operating data.',
    scenario: scenario?.name ?? scenarioId,
  }
}
