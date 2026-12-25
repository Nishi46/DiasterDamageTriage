import { QueryClientProvider, QueryObserver, useMutation } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as authApi from '../api/auth'
import * as incidentsApi from '../api/incidents'
import { ApiError } from '../lib/api'
import { createDispatchQueryClient } from '../routes/dispatch/queryClient'
import { testQueryClient } from '../test/dispatchHarness'
import { makeDetail } from '../test/incidentDetailFixtures'
import { incidentDetailKey, useIncidentDetail } from './useIncidentDetail'
import { sessionKey } from './useSession'

const ID = 'inc-1'
const UNAUTHENTICATED = new ApiError('Sign in to continue.', 401, { code: 'UNAUTHENTICATED' })

function wrapperFor(client = testQueryClient()) {
  return {
    client,
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  }
}

beforeEach(() => {
  vi.spyOn(incidentsApi, 'getIncident').mockResolvedValue(makeDetail({ id: ID }))
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useIncidentDetail', () => {
  it("reads the incident under ['incident', id]", async () => {
    const { client, wrapper } = wrapperFor()
    const { result } = renderHook(() => useIncidentDetail(ID, { held: false }), { wrapper })

    await waitFor(() => expect(result.current.query.data?.id).toBe(ID))
    expect(incidentDetailKey(ID)).toEqual(['incident', ID])
    expect(client.getQueryData(['incident', ID])).toMatchObject({ id: ID, version: 4 })
  })

  it('does not refetch on window focus or on the poll interval while held', async () => {
    const { wrapper } = wrapperFor()
    const get = vi.mocked(incidentsApi.getIncident)
    const { result, rerender } = renderHook(({ held }) => useIncidentDetail(ID, { held, pollMs: 50 }), {
      wrapper,
      initialProps: { held: true },
    })
    await waitFor(() => expect(result.current.query.isSuccess).toBe(true))
    const calls = get.mock.calls.length

    act(() => {
      window.dispatchEvent(new Event('visibilitychange'))
      window.dispatchEvent(new Event('focus'))
    })
    await new Promise((resolve) => setTimeout(resolve, 150))
    expect(get.mock.calls.length).toBe(calls)

    rerender({ held: false })
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
  })

  it('checkHeldChange writes a same-version copy to the cache', async () => {
    const { client, wrapper } = wrapperFor()
    const { result } = renderHook(() => useIncidentDetail(ID, { held: true }), { wrapper })
    await waitFor(() => expect(result.current.query.isSuccess).toBe(true))

    vi.mocked(incidentsApi.getIncident).mockResolvedValueOnce(makeDetail({ id: ID, priority: 90 }))
    let outcome: string | undefined
    await act(async () => {
      outcome = await result.current.checkHeldChange()
    })

    expect(outcome).toBe('same')
    expect(client.getQueryData<{ priority: number }>(['incident', ID])?.priority).toBe(90)
  })

  it('checkHeldChange reports a conflict for a new version and keeps the old data', async () => {
    const { client, wrapper } = wrapperFor()
    const { result } = renderHook(() => useIncidentDetail(ID, { held: true }), { wrapper })
    await waitFor(() => expect(result.current.query.isSuccess).toBe(true))

    vi.mocked(incidentsApi.getIncident).mockResolvedValueOnce(makeDetail({ id: ID, version: 5 }))
    let outcome: string | undefined
    await act(async () => {
      outcome = await result.current.checkHeldChange()
    })

    expect(outcome).toBe('conflict')
    expect(client.getQueryData<{ version: number }>(['incident', ID])?.version).toBe(4)
  })

  it('checkHeldChange reports a conflict when the incident was merged away', async () => {
    const { wrapper } = wrapperFor()
    const { result } = renderHook(() => useIncidentDetail(ID, { held: true }), { wrapper })
    await waitFor(() => expect(result.current.query.isSuccess).toBe(true))

    vi.mocked(incidentsApi.getIncident).mockResolvedValueOnce(makeDetail({ id: 'other', redirectedFrom: ID }))
    let outcome: string | undefined
    await act(async () => {
      outcome = await result.current.checkHeldChange()
    })

    expect(outcome).toBe('conflict')
  })
})

describe('the dispatch query client', () => {
  it('re-checks the session when a mutation gets a 401', async () => {
    const client = createDispatchQueryClient()
    const me = vi.spyOn(authApi, 'me').mockRejectedValue(UNAUTHENTICATED)
    client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
    const unsubscribe = new QueryObserver(client, {
      queryKey: sessionKey,
      queryFn: () => authApi.me(),
      staleTime: Infinity,
    }).subscribe(() => {})
    const { wrapper } = wrapperFor(client)
    vi.spyOn(incidentsApi, 'splitIncident').mockRejectedValue(UNAUTHENTICATED)

    const { result } = renderHook(
      () => useMutation({ mutationFn: () => incidentsApi.splitIncident({ incidentId: ID, reportIds: ['r'], expectedVersion: 1 }) }),
      { wrapper },
    )
    act(() => result.current.mutate())

    await waitFor(() => expect(me).toHaveBeenCalled())
    unsubscribe()
  })
})
