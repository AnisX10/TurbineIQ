import type { Board, JobKind, WorkOrder } from './workOrderLogic'

const ROOT = '/api/live/work-orders'

async function request<T>(path: string, body?: object): Promise<T> {
  const response = await fetch(path, body && {
    method: 'POST',
    body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json' },
  })
  if (!response.ok) {
    const answer = await response.json().catch(() => null)
    throw new Error(typeof answer?.detail === 'string' ? answer.detail : `Request failed (${response.status})`)
  }
  return (await response.json()) as T
}

const step = (id: string, action: string, by: string, extra: object = {}) =>
  request<WorkOrder>(`${ROOT}/${encodeURIComponent(id)}/${action}`, { decided_by: by, ...extra })

export const workOrdersApi = {
  board: () => request<Board>(ROOT),
  create: (kind: JobKind, by: string) => request<WorkOrder>(ROOT, { kind, decided_by: by }),
  plan: (id: string, by: string, start: string | null) => step(id, 'plan', by, start ? { start } : {}),
  assign: (id: string, by: string, crew: string) => step(id, 'assign', by, { crew }),
  approve: (id: string, by: string) => step(id, 'approve', by),
  cancel: (id: string, by: string) => step(id, 'cancel', by),
}
