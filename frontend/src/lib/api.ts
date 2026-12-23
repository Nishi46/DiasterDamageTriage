import { keysToCamel, keysToSnake } from './caseConvert'

export const DEFAULT_ERROR_MESSAGE = 'Something went wrong. Please try again.'

interface ErrorEnvelope {
  error?: { code?: string; message?: string }
}

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  // The camelCase response body, for endpoints such as /health that return data with a non-2xx status.
  readonly body?: unknown

  constructor(message: string, status: number, code?: string, body?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.body = body
  }
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text()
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
    response = await fetch(url, init)
  } catch {
    throw new ApiError(DEFAULT_ERROR_MESSAGE, 0)
  }

  const body = keysToCamel<unknown>(await readJson(response))
  if (!response.ok) {
    const envelope = body as ErrorEnvelope | undefined
    throw new ApiError(
      envelope?.error?.message || DEFAULT_ERROR_MESSAGE,
      response.status,
      envelope?.error?.code,
      body,
    )
  }
  return body as T
}

export function getJson<T>(url: string): Promise<T> {
  return request<T>(url, { method: 'GET', headers: { Accept: 'application/json' } })
}

export function postJson<T>(url: string, payload: unknown): Promise<T> {
  return request<T>(url, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(keysToSnake(payload)),
  })
}
