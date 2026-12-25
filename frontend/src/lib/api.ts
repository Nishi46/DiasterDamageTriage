import { keysToCamel, keysToSnake } from './caseConvert'

export const DEFAULT_ERROR_MESSAGE = 'Something went wrong. Please try again.'

export interface ApiErrorDetail {
  field: string
  message: string
}

export interface ApiErrorInit {
  code?: string
  // The camelCase response body, for endpoints such as /health that return data with a non-2xx status.
  body?: unknown
  details?: ApiErrorDetail[]
  // From the Retry-After header (429), in whole seconds.
  retryAfterS?: number
}

export interface RequestOptions {
  headers?: Record<string, string>
  signal?: AbortSignal
}

interface ErrorEnvelope {
  error?: { code?: unknown; message?: unknown; details?: unknown }
}

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly body?: unknown
  readonly details: ApiErrorDetail[]
  readonly retryAfterS?: number

  constructor(message: string, status: number, init: ApiErrorInit = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = init.code
    this.body = init.body
    this.details = init.details ?? []
    this.retryAfterS = init.retryAfterS
  }
}

// Status 0 means the request never got an HTTP answer (offline, DNS, CORS, timeout).
export function isNetworkError(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 0
}

export function isAbortError(error: unknown): boolean {
  return typeof error === 'object' && error !== null && (error as { name?: unknown }).name === 'AbortError'
}

// Retry-After is either whole seconds or an HTTP date.
export function parseRetryAfter(value: string | null | undefined, now: number = Date.now()): number | undefined {
  if (value == null) return undefined
  const trimmed = value.trim()
  if (/^\d+$/.test(trimmed)) return Number(trimmed)
  if (!/[a-z]/i.test(trimmed)) return undefined
  const date = Date.parse(trimmed)
  if (Number.isNaN(date)) return undefined
  return Math.max(0, Math.ceil((date - now) / 1000))
}

function readDetails(raw: unknown): ApiErrorDetail[] {
  if (!Array.isArray(raw)) return []
  return raw.flatMap((item: unknown) => {
    const detail = item as { field?: unknown; message?: unknown } | null
    return typeof detail?.field === 'string' && typeof detail.message === 'string'
      ? [{ field: detail.field, message: detail.message }]
      : []
  })
}

// Shared with upload.ts so fetch and XHR failures look the same to callers. `body` is already camelCase.
export function apiErrorFromResponse(status: number, body: unknown, retryAfter: string | null): ApiError {
  const error = (body as ErrorEnvelope | undefined)?.error
  const message = typeof error?.message === 'string' && error.message ? error.message : DEFAULT_ERROR_MESSAGE
  return new ApiError(message, status, {
    code: typeof error?.code === 'string' ? error.code : undefined,
    body,
    details: readDetails(error?.details),
    retryAfterS: parseRetryAfter(retryAfter),
  })
}

export function parseJsonText(text: string): unknown {
  if (!text) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}

async function request<T>(url: string, init: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, { ...init, credentials: 'same-origin' })
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ApiError(DEFAULT_ERROR_MESSAGE, 0)
  }

  const body = keysToCamel<unknown>(parseJsonText(await response.text()))
  if (!response.ok) {
    throw apiErrorFromResponse(response.status, body, response.headers.get('Retry-After'))
  }
  return body as T
}

export function getJson<T>(url: string, options: RequestOptions = {}): Promise<T> {
  return request<T>(url, {
    method: 'GET',
    headers: { Accept: 'application/json', ...options.headers },
    signal: options.signal,
  })
}

export function postJson<T>(url: string, payload: unknown, options: RequestOptions = {}): Promise<T> {
  return request<T>(url, {
    method: 'POST',
    // Content-Type last: the backend rejects a dispatcher POST that isn't JSON (415, its CSRF guard).
    headers: { Accept: 'application/json', ...options.headers, 'Content-Type': 'application/json' },
    body: JSON.stringify(keysToSnake(payload)),
    signal: options.signal,
  })
}
