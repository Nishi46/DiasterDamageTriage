import { describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  DEFAULT_ERROR_MESSAGE,
  getJson,
  isAbortError,
  isNetworkError,
  parseRetryAfter,
  postJson,
} from './api'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('getJson', () => {
  it('returns the body with camelCase keys', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ queue_stats: { failed_jobs: 0 } }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getJson('/api/v1/thing')).resolves.toEqual({ queueStats: { failedJobs: 0 } })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/thing', expect.objectContaining({ method: 'GET' }))
  })

  it("throws an ApiError carrying the backend's error.message", async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse({ error: { code: 'NOT_FOUND', message: 'Incident not found', status: 404, details: [] } }, 404),
      ),
    )

    const error = await getJson('/api/v1/incident').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).message).toBe('Incident not found')
    expect((error as ApiError).status).toBe(404)
    expect((error as ApiError).code).toBe('NOT_FOUND')
  })

  it('falls back to a default message when error.message is missing', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ unexpected: true }, 500)))

    await expect(getJson('/api/v1/thing')).rejects.toMatchObject({
      message: DEFAULT_ERROR_MESSAGE,
      status: 500,
    })
  })

  it('falls back to a default message when the body is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('Bad Gateway', { status: 502 })))

    await expect(getJson('/api/v1/thing')).rejects.toMatchObject({ message: DEFAULT_ERROR_MESSAGE, status: 502 })
  })

  it('keeps the camelCase body of an error response for callers that need it', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse({ status: 'degraded', database: 'down' }, 503)))

    const error = (await getJson('/api/v1/health').catch((e: unknown) => e)) as ApiError
    expect(error.body).toEqual({ status: 'degraded', database: 'down' })
  })

  it('throws an ApiError with the fallback message when the network fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    await expect(getJson('/api/v1/thing')).rejects.toMatchObject({ message: DEFAULT_ERROR_MESSAGE, status: 0 })
  })
})

describe('postJson', () => {
  it('sends snake_case JSON and returns camelCase', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ incident_id: 'i1' }))
    vi.stubGlobal('fetch', fetchMock)

    await expect(postJson('/api/v1/report', { damageType: 'flood', expectedVersion: 1 })).resolves.toEqual({
      incidentId: 'i1',
    })
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ damage_type: 'flood', expected_version: 1 })
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })

  // The backend answers 415 to any dispatcher POST that isn't application/json (its CSRF guard).
  it("keeps application/json even when a caller passes another Content-Type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}))
    vi.stubGlobal('fetch', fetchMock)

    await postJson('/api/v1/incident/close', {}, { headers: { 'Content-Type': 'text/plain' } })

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })
})

describe('request options', () => {
  it('sends extra headers, the abort signal and same-origin credentials', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}))
    vi.stubGlobal('fetch', fetchMock)
    const controller = new AbortController()

    await getJson('/api/v1/intake/check', { headers: { 'X-Intake-Passcode': 'abc' }, signal: controller.signal })

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    const headers = new Headers(init.headers)
    expect(headers.get('X-Intake-Passcode')).toBe('abc')
    expect(headers.get('Accept')).toBe('application/json')
    expect(init.signal).toBe(controller.signal)
    expect(init.credentials).toBe('same-origin')
  })

  it('passes headers and credentials on postJson too', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({}))
    vi.stubGlobal('fetch', fetchMock)

    await postJson('/api/v1/auth/login', { password: 'x' }, { headers: { 'X-Test': '1' } })

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(new Headers(init.headers).get('X-Test')).toBe('1')
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
    expect(init.credentials).toBe('same-origin')
  })

  it('resolves to undefined for a 204 with no body', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })))

    await expect(getJson('/api/v1/intake/check')).resolves.toBeUndefined()
  })
})

describe('ApiError details', () => {
  it('reads field details as camelCase', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse(
          {
            error: {
              code: 'VALIDATION_ERROR',
              message: 'Check the form',
              status: 422,
              details: [{ field: 'client_submission_id', message: 'is required' }, { nonsense: true }],
            },
          },
          422,
        ),
      ),
    )

    const error = (await postJson('/api/v1/reports', {}).catch((e: unknown) => e)) as ApiError
    expect(error.details).toEqual([{ field: 'client_submission_id', message: 'is required' }])
  })

  it('gives empty details when the body has none', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('oops', { status: 500 })))

    const error = (await getJson('/x').catch((e: unknown) => e)) as ApiError
    expect(error.details).toEqual([])
    expect(error.retryAfterS).toBeUndefined()
  })

  it('reads retryAfterS from a Retry-After header in seconds', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ error: { code: 'RATE_LIMITED', message: 'Too many reports' } }), {
          status: 429,
          headers: { 'Content-Type': 'application/json', 'Retry-After': '42' },
        }),
      ),
    )

    const error = (await postJson('/api/v1/reports', {}).catch((e: unknown) => e)) as ApiError
    expect(error.status).toBe(429)
    expect(error.code).toBe('RATE_LIMITED')
    expect(error.retryAfterS).toBe(42)
  })
})

describe('parseRetryAfter', () => {
  it('reads seconds, HTTP dates and rejects junk', () => {
    const now = Date.parse('2026-12-22T10:00:00Z')
    expect(parseRetryAfter('7', now)).toBe(7)
    expect(parseRetryAfter('Tue, 22 Dec 2026 10:01:30 GMT', now)).toBe(90)
    expect(parseRetryAfter('Tue, 22 Dec 2026 09:00:00 GMT', now)).toBe(0)
    expect(parseRetryAfter('soon', now)).toBeUndefined()
    expect(parseRetryAfter(null, now)).toBeUndefined()
    expect(parseRetryAfter('-3', now)).toBeUndefined()
  })
})

describe('network failures and abort', () => {
  it('marks a network failure with isNetworkError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))

    const error = await getJson('/x').catch((e: unknown) => e)
    expect(isNetworkError(error)).toBe(true)
    expect(isNetworkError(new ApiError('nope', 500))).toBe(false)
    expect(isNetworkError(new Error('x'))).toBe(false)
  })

  it('rejects with the AbortError itself, not an ApiError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new DOMException('The operation was aborted.', 'AbortError')),
    )

    const error = await getJson('/x', { signal: new AbortController().signal }).catch((e: unknown) => e)
    expect(error).not.toBeInstanceOf(ApiError)
    expect((error as DOMException).name).toBe('AbortError')
    expect(isAbortError(error)).toBe(true)
  })
})
