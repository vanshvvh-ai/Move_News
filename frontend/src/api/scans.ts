import { apiFetch } from './client'
import type { ScanResponse, ScanStartResponse, ScanStopResponse } from './models'

export const scansApi = {
  start: (regions: string[]) =>
    apiFetch<ScanStartResponse>('/api/scans', {
      method: 'POST',
      body: JSON.stringify({ regions }),
    }),
  latest: () => apiFetch<ScanResponse | null>('/api/scans/latest'),
  get: (scanId: string) => apiFetch<ScanResponse>(`/api/scans/${encodeURIComponent(scanId)}`),
  stop: (scanId: string) =>
    apiFetch<ScanStopResponse>(`/api/scans/${encodeURIComponent(scanId)}/stop`, {
      method: 'POST',
    }),
  extract: (scanId: string, mode: 'movements') =>
    apiFetch<ScanStartResponse>(`/api/scans/${encodeURIComponent(scanId)}/extract`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),
}
