import { apiFetch } from './client'
import type { Region } from './models'

export const regionsApi = {
  list: () => apiFetch<Region[]>('/api/regions'),
}
