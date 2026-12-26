import type { GridEventRequest, ScenarioCard } from './trainingLogic'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status})`
    throw new Error(detail)
  }
  return (await response.json()) as T
}

const post = <T,>(path: string, body: object) => request<T>(`/api/training/${path}`, { method: 'POST', body: JSON.stringify(body) })

export const trainingApi = {
  health: () => request<{ training?: boolean }>('/api/health'),
  scenarios: () => request<ScenarioCard[]>('/api/training/scenarios'),
  start: (scenario: string, trainee: string, by: string, speed?: number) =>
    post('start', speed === undefined ? { scenario, trainee, by } : { scenario, trainee, by, speed }),
  control: (action: 'pause' | 'resume' | 'end', by: string) => post(action, { by }),
  speed: (speed: number, by: string) => post('speed', { speed, by }),
  inject: (event: string, by: string) => post('inject', { event, by }),
  gridEvent: (event: GridEventRequest, by: string) => post('grid-event', { ...event, by }),
  notice: (text: string, by: string) => post('notice', { text, by }),
}
