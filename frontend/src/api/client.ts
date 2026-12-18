import type { ApiErrorBody } from './models'

const API_URL = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')
const API_KEY = import.meta.env.VITE_API_KEY?.trim()

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly scanId?: string

  constructor(status: number, error: ApiErrorBody['error']) {
    super(error.message)
    this.name = 'ApiError'
    this.status = status
    this.code = error.code
    this.scanId = error.scan_id ?? undefined
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  if (init.body) headers.set('Content-Type', 'application/json')
  if (API_KEY) headers.set('X-API-Key', API_KEY)

  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers })
  } catch {
    throw new Error('Could not reach the API. Check the backend URL and CORS settings.')
  }

  const text = await response.text()
  let payload: unknown = undefined
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      throw new Error(`The API returned an unreadable response (HTTP ${response.status}).`)
    }
  }

  if (!response.ok) {
    const body = payload as Partial<ApiErrorBody> | undefined
    const error = body?.error
    throw new ApiError(
      response.status,
      error?.code && error.message
        ? error
        : { code: 'http_error', message: `Request failed (HTTP ${response.status}).` },
    )
  }
  return payload as T
}
