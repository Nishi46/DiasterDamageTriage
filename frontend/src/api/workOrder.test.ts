import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../lib/api'
import { WIRE_VIEW } from '../test/workOrderFixtures'
import {
  approveWorkOrder,
  draftWorkOrder,
  getWorkOrder,
  refreshWorkOrder,
  rejectWorkOrder,
  updateWorkOrder,
} from './workOrder'

function stubFetch(status: number, body: unknown) {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function sent(fetchMock: ReturnType<typeof stubFetch>) {
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
  return { url, init, body: init.body ? JSON.parse(String(init.body)) : undefined }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('work order API client', () => {
  it('reads one order by query string and returns camelCase', async () => {
    const fetchMock = stubFetch(200, WIRE_VIEW)
    const view = await getWorkOrder('w 1')

    expect(sent(fetchMock).url).toBe('/api/v1/work-order?id=w%201')
    expect(sent(fetchMock).init.method).toBe('GET')
    expect(view.workOrder.incidentReportCount).toBe(3)
    expect(view.workOrder.editedFields).toEqual(['location_note'])
    expect(view.incident?.reportCount).toBe(3)
    expect(view.incident?.locationSource).toBe('gps')
    expect(view.crewOptions[0]).toEqual({ value: 'tree_crew', label: 'Tree crew' })
  })

  it('drafts with the incident ID in snake_case', async () => {
    const fetchMock = stubFetch(200, { ...WIRE_VIEW, created: true })
    const result = await draftWorkOrder('inc-1')

    expect(sent(fetchMock).url).toBe('/api/v1/work-order/draft')
    expect(sent(fetchMock).body).toEqual({ incident_id: 'inc-1' })
    expect(result.created).toBe(true)
  })

  it('sends only the given update fields, snake_case', async () => {
    const fetchMock = stubFetch(200, WIRE_VIEW)
    await updateWorkOrder({ id: 'w1', version: 2, locationNote: null, safetyNotes: ['Stay back'] })

    expect(sent(fetchMock).url).toBe('/api/v1/work-order/update')
    expect(sent(fetchMock).body).toEqual({ id: 'w1', version: 2, location_note: null, safety_notes: ['Stay back'] })
  })

  it('refreshes, and defaults a missing changes object to empty lists', async () => {
    const fetchMock = stubFetch(200, WIRE_VIEW)
    const result = await refreshWorkOrder({ id: 'w1', version: 2 })

    expect(sent(fetchMock).url).toBe('/api/v1/work-order/refresh')
    expect(sent(fetchMock).body).toEqual({ id: 'w1', version: 2 })
    expect(result.changes).toEqual({ updated: [], kept: [] })
  })

  it('keeps the refresh changes as sent', async () => {
    stubFetch(200, { ...WIRE_VIEW, changes: { updated: ['description', 'location_note'], kept: ['equipment'] } })
    const result = await refreshWorkOrder({ id: 'w1', version: 2 })
    expect(result.changes).toEqual({ updated: ['description', 'location_note'], kept: ['equipment'] })
  })

  it('approves and rejects', async () => {
    let fetchMock = stubFetch(200, WIRE_VIEW)
    await approveWorkOrder({ id: 'w1', version: 3 })
    expect(sent(fetchMock).url).toBe('/api/v1/work-order/approve')
    expect(sent(fetchMock).body).toEqual({ id: 'w1', version: 3 })

    fetchMock = stubFetch(200, WIRE_VIEW)
    await rejectWorkOrder({ id: 'w1', version: 3, reason: 'Duplicate' })
    expect(sent(fetchMock).url).toBe('/api/v1/work-order/reject')
    expect(sent(fetchMock).body).toEqual({ id: 'w1', version: 3, reason: 'Duplicate' })
  })

  it('surfaces a 409 code and its details', async () => {
    stubFetch(409, {
      error: {
        code: 'WORK_ORDER_STALE',
        message: 'The incident changed.',
        details: [{ field: 'stale_reason', message: 'INCIDENT_CHANGED' }],
      },
    })
    const error = await approveWorkOrder({ id: 'w1', version: 3 }).catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(409)
    expect((error as ApiError).code).toBe('WORK_ORDER_STALE')
    expect((error as ApiError).details).toEqual([{ field: 'stale_reason', message: 'INCIDENT_CHANGED' }])
  })
})
