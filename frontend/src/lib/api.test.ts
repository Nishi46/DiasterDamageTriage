import { describe, expect, it, vi } from 'vitest'
import { ApiError, DEFAULT_ERROR_MESSAGE, getJson, postJson } from './api'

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
})
