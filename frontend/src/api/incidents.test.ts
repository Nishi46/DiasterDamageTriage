import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../lib/api'
import { login, logout, me } from './auth'
import {
  closeIncident,
  getIncident,
  listIncidents,
  mapIncidents,
  reopenIncident,
  splitIncident,
  undoMerge,
} from './incidents'

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(body === undefined ? '' : JSON.stringify(body), { status, headers })
}

function mockFetch(response: Response) {
  const fetchMock = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function sentBody(fetchMock: ReturnType<typeof vi.fn>): unknown {
  const init = fetchMock.mock.calls[0][1] as RequestInit
  return JSON.parse(init.body as string)
}

const WIRE_ITEM = {
  id: 'i-1',
  status: 'open',
  damage_type: null,
  priority: null,
  priority_band: null,
  priority_reasons: [],
  priority_capped: false,
  location_source: 'gps',
  summary: 'Large oak across Main St.',
  centroid: { lat: 37.66, lon: -121.87 },
  radius_m: 12,
  report_count: 1,
  people_in_danger: false,
  version: 1,
  created_at: '2026-12-22T14:02:11Z',
  updated_at: '2026-12-22T14:09:40Z',
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('incidents API', () => {
  it('sends the list request in snake_case and returns camelCase', async () => {
    const fetchMock = mockFetch(jsonResponse({ items: [WIRE_ITEM], total: 1, offset: 0, limit: 50, has_more: false }))

    const result = await listIncidents({
      filter: { damageTypes: ['unclassified', 'flooding'], minPriority: 40, includeUnranked: true, statuses: ['open'] },
      offset: 0,
      limit: 50,
    })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incidents/list')
    expect(sentBody(fetchMock)).toEqual({
      filter: { damage_types: ['unclassified', 'flooding'], min_priority: 40, include_unranked: true, statuses: ['open'] },
      offset: 0,
      limit: 50,
    })
    expect(result.hasMore).toBe(false)
    expect(result.items[0]).toMatchObject({ radiusM: 12, reportCount: 1, locationSource: 'gps', priority: null })
    expect(result.counts).toBeUndefined()
  })

  it('sends the map request with the filter only', async () => {
    const fetchMock = mockFetch(
      jsonResponse({
        items: [{ id: 'i-1', lat: 1, lon: 2, radius_m: null, priority: 82, priority_band: 'high', damage_type: 'fallen_tree', report_count: 3 }],
        truncated: true,
      }),
    )

    const result = await mapIncidents({ filter: { statuses: ['open'] } })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incidents/map')
    expect(sentBody(fetchMock)).toEqual({ filter: { statuses: ['open'] } })
    expect(result).toEqual({
      items: [{ id: 'i-1', lat: 1, lon: 2, radiusM: null, priority: 82, priorityBand: 'high', damageType: 'fallen_tree', reportCount: 3 }],
      truncated: true,
    })
  })

  it('surfaces a 401 as an ApiError', async () => {
    mockFetch(
      jsonResponse({ error: { code: 'UNAUTHENTICATED', message: 'Sign in to continue.', status: 401, details: [] } }, 401),
    )

    await expect(listIncidents({ filter: {}, offset: 0, limit: 50 })).rejects.toMatchObject({
      status: 401,
      code: 'UNAUTHENTICATED',
      message: 'Sign in to continue.',
    })
  })
})

describe('incident detail API', () => {
  const SIDE = { id: 's', version: 5, report_count: 2, priority: 70 }

  it('gets one incident with the ID encoded and returns camelCase', async () => {
    const fetchMock = mockFetch(
      jsonResponse({ id: 'a/b', redirected_from: null, priority_capped: false, min_confidence: 0.4, reports: [], history: [] }),
    )

    const result = await getIncident('a/b c')

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incident?id=a%2Fb%20c')
    expect((fetchMock.mock.calls[0][1] as RequestInit).method).toBe('GET')
    expect(result).toMatchObject({ redirectedFrom: null, priorityCapped: false, minConfidence: 0.4 })
  })

  it('splits with a snake_case body', async () => {
    const fetchMock = mockFetch(jsonResponse({ source: SIDE, created: { ...SIDE, id: 'n', version: 1 }, merge_blocks_created: 2 }))

    const result = await splitIncident({ incidentId: 'i', reportIds: ['r1', 'r2'], expectedVersion: 4 })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incident/split')
    expect((fetchMock.mock.calls[0][1] as RequestInit).method).toBe('POST')
    expect(sentBody(fetchMock)).toEqual({ incident_id: 'i', report_ids: ['r1', 'r2'], expected_version: 4 })
    expect(result).toMatchObject({ created: { id: 'n', reportCount: 2 }, mergeBlocksCreated: 2 })
  })

  it('undoes a merge with a snake_case body', async () => {
    const fetchMock = mockFetch(
      jsonResponse({
        source: SIDE,
        target: { ...SIDE, id: 't', restored: true },
        report_ids_moved: ['r1'],
        report_ids_skipped: [],
        merge_blocks_created: 1,
      }),
    )

    const result = await undoMerge({ incidentId: 'i', eventId: 'e', expectedVersion: 4 })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incident/undo-merge')
    expect(sentBody(fetchMock)).toEqual({ incident_id: 'i', event_id: 'e', expected_version: 4 })
    expect(result).toMatchObject({ target: { restored: true }, reportIdsMoved: ['r1'] })
  })

  it('closes and reopens with snake_case bodies', async () => {
    const fetchMock = mockFetch(jsonResponse({ id: 'i', status: 'closed', closed_reason: 'not_actionable', version: 5 }))

    const closed = await closeIncident({ incidentId: 'i', expectedVersion: 4, reason: 'not_actionable', note: 'Gone' })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/incident/close')
    expect(sentBody(fetchMock)).toEqual({ incident_id: 'i', expected_version: 4, reason: 'not_actionable', note: 'Gone' })
    expect(closed).toEqual({ id: 'i', status: 'closed', closedReason: 'not_actionable', version: 5 })

    const reopenMock = mockFetch(jsonResponse({ id: 'i', status: 'open', closed_reason: null, version: 6 }))
    await reopenIncident({ incidentId: 'i', expectedVersion: 5 })
    expect(reopenMock.mock.calls[0][0]).toBe('/api/v1/incident/reopen')
    expect(sentBody(reopenMock)).toEqual({ incident_id: 'i', expected_version: 5 })
  })

  it('turns an error body into an ApiError with its code', async () => {
    mockFetch(
      jsonResponse(
        { error: { code: 'VERSION_CONFLICT', message: 'This incident changed.', status: 409, details: [] } },
        409,
      ),
    )

    await expect(splitIncident({ incidentId: 'i', reportIds: ['r'], expectedVersion: 1 })).rejects.toMatchObject({
      status: 409,
      code: 'VERSION_CONFLICT',
      message: 'This incident changed.',
    })
  })
})

describe('auth API', () => {
  it('logs in with a snake_case body and returns the session', async () => {
    const fetchMock = mockFetch(jsonResponse({ display_name: 'Sam', expires_at: '2026-12-23T06:00:00Z' }))

    const session = await login({ password: 'pw', displayName: 'Sam' })

    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/auth/login')
    expect(sentBody(fetchMock)).toEqual({ password: 'pw', display_name: 'Sam' })
    expect(session).toEqual({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  })

  it('surfaces 429 with Retry-After seconds', async () => {
    mockFetch(
      jsonResponse(
        { error: { code: 'RATE_LIMITED', message: 'Too many attempts. Try again in a minute.', status: 429, details: [] } },
        429,
        { 'Retry-After': '42' },
      ),
    )

    const error = await login({ password: 'pw', displayName: 'Sam' }).catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 429, code: 'RATE_LIMITED', retryAfterS: 42 })
  })

  it('logs out with an empty 204', async () => {
    const fetchMock = mockFetch(new Response(null, { status: 204 }))

    await expect(logout()).resolves.toBeUndefined()
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/auth/logout')
  })

  it('reads the current session', async () => {
    const fetchMock = mockFetch(jsonResponse({ display_name: 'Sam', expires_at: '2026-12-23T06:00:00Z' }))

    await expect(me()).resolves.toEqual({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/auth/me')
  })
})
