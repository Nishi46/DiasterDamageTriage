import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as incidentsApi from '../api/incidents'
import { ApiError } from '../lib/api'
import { DEFAULT_FILTER } from '../lib/incidentFilter'
import { listPage, makeIncident, toMapPoint } from '../test/incidentFixtures'
import { INCIDENT_FALLBACK_POLL_MS, useIncidentData } from './useIncidentData'

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const A = makeIncident({ id: 'a' })
const B = makeIncident({ id: 'b' })
const C = makeIncident({ id: 'c' })

beforeEach(() => {
  vi.spyOn(incidentsApi, 'mapIncidents').mockResolvedValue({ items: [toMapPoint(A)], truncated: false })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useIncidentData', () => {
  it('loads the first list page and the map with the filter', async () => {
    const list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([A, B], { total: 2 }))

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER), { wrapper: wrapper() })

    await waitFor(() => expect(result.current.list.status).toBe('ready'))
    expect(list).toHaveBeenCalledWith({ filter: DEFAULT_FILTER, offset: 0, limit: 50 }, expect.anything())
    expect(incidentsApi.mapIncidents).toHaveBeenCalledWith({ filter: DEFAULT_FILTER }, expect.anything())
    expect(result.current.list.items.map((i) => i.id)).toEqual(['a', 'b'])
    expect(result.current.list.total).toBe(2)
    await waitFor(() => expect(result.current.map.points).toHaveLength(1))
  })

  it('pages with offset and shows an id that appears on two pages once', async () => {
    vi.spyOn(incidentsApi, 'listIncidents').mockImplementation(async ({ offset }) =>
      offset === 0
        ? listPage([A, B], { offset: 0, limit: 50, total: 3 })
        : // Rows shifted between requests: B is on both pages.
          listPage([B, C], { offset: 50, limit: 50, total: 3 }),
    )

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.list.hasMore).toBe(true))

    act(() => result.current.list.showMore())

    await waitFor(() => expect(result.current.list.items.map((i) => i.id)).toEqual(['a', 'b', 'c']))
    expect(incidentsApi.listIncidents).toHaveBeenLastCalledWith(
      { filter: DEFAULT_FILTER, offset: 50, limit: 50 },
      expect.anything(),
    )
  })

  it(`polls list and map every ${INCIDENT_FALLBACK_POLL_MS} ms when asked (the stream is offline)`, async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([A]))

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER, { pollMs: INCIDENT_FALLBACK_POLL_MS }), {
      wrapper: wrapper(),
    })
    await waitFor(() => expect(result.current.list.status).toBe('ready'))
    const listCalls = list.mock.calls.length
    const mapCalls = vi.mocked(incidentsApi.mapIncidents).mock.calls.length

    await act(async () => {
      await vi.advanceTimersByTimeAsync(INCIDENT_FALLBACK_POLL_MS)
    })

    expect(list.mock.calls.length).toBe(listCalls + 1)
    expect(vi.mocked(incidentsApi.mapIncidents).mock.calls.length).toBe(mapCalls + 1)
  })

  it('keeps the last rows and reports an error when a refetch fails', async () => {
    const list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValueOnce(listPage([A]))

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.list.status).toBe('ready'))
    const firstSuccess = result.current.list.lastSuccessAt

    list.mockRejectedValue(new ApiError('Something went wrong.', 500))
    act(() => result.current.list.retry())

    await waitFor(() => expect(result.current.list.status).toBe('error'))
    expect(result.current.list.errorMessage).toBe('Something went wrong.')
    expect(result.current.list.items.map((i) => i.id)).toEqual(['a'])
    expect(result.current.list.lastSuccessAt).toBe(firstSuccess)
  })

  it('keeps the last pins and reports an error when a map refetch fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([A]))
    const map = vi.mocked(incidentsApi.mapIncidents)

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER, { pollMs: INCIDENT_FALLBACK_POLL_MS }), {
      wrapper: wrapper(),
    })
    await waitFor(() => expect(result.current.map.status).toBe('ready'))

    map.mockRejectedValue(new ApiError('Something went wrong.', 500))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(INCIDENT_FALLBACK_POLL_MS)
    })

    await waitFor(() => expect(result.current.map.status).toBe('error'))
    expect(result.current.map.points.map((p) => p.id)).toEqual(['a'])
    expect(result.current.list.status).toBe('ready')
  })

  it('does not poll by default: the stream drives refreshes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([A]))

    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.list.status).toBe('ready'))
    const listCalls = list.mock.calls.length

    await act(async () => {
      await vi.advanceTimersByTimeAsync(INCIDENT_FALLBACK_POLL_MS * 3)
    })

    expect(list.mock.calls.length).toBe(listCalls)
  })

  it('counts loaded pages', async () => {
    vi.spyOn(incidentsApi, 'listIncidents').mockImplementation(async ({ offset }) =>
      listPage(offset === 0 ? [A, B] : [C], { offset, limit: 50, total: 3 }),
    )
    const { result } = renderHook(() => useIncidentData(DEFAULT_FILTER), { wrapper: wrapper() })
    await waitFor(() => expect(result.current.list.pageCount).toBe(1))

    act(() => result.current.list.showMore())

    await waitFor(() => expect(result.current.list.pageCount).toBe(2))
  })
})
