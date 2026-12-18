import { apiFetch } from './client'
import type { Movement, MovementHistory, MovementSummary } from './models'

export interface HistoryParams {
  from?: string
  to?: string
  page: number
  page_size: number
  company?: string
  q?: string
}

export const movementsApi = {
  list: (date: string) =>
    apiFetch<Movement[]>(`/api/movements?${new URLSearchParams({ date })}`),
  summary: (id: number) => apiFetch<MovementSummary>(`/api/movements/${id}/summary`),
  history: (params: HistoryParams) => {
    const search = new URLSearchParams()
    if (params.from) search.set('from', params.from)
    if (params.to) search.set('to', params.to)
    search.set('page', String(params.page))
    search.set('page_size', String(params.page_size))
    if (params.company) search.set('company', params.company)
    if (params.q) search.set('q', params.q)
    return apiFetch<MovementHistory>(`/api/movements/history?${search}`)
  },
}
