import { QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import * as workOrderApi from '../api/workOrder'
import { ApiError } from '../lib/api'
import { testQueryClient } from '../test/dispatchHarness'
import { makeView } from '../test/workOrderFixtures'
import { incidentKeys } from './useIncidentData'
import { incidentDetailKey } from './useIncidentDetail'
import { useWorkOrder, workOrderKey } from './useWorkOrder'

const VIEW = makeView()
const ID = VIEW.workOrder.id
const INCIDENT_ID = VIEW.workOrder.incidentId

function conflict(code: string, message = 'Conflict.') {
  return new ApiError(message, 409, { code })
}

async function setup() {
  const client = testQueryClient()
  const get = vi.spyOn(workOrderApi, 'getWorkOrder').mockResolvedValue(VIEW)
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const hook = renderHook(() => useWorkOrder(ID), { wrapper })
  await waitFor(() => expect(hook.result.current.query.data).toEqual(VIEW))
  get.mockClear()
  invalidate.mockClear()
  return { ...hook, client, get, invalidate }
}

function expectQuietIncidentInvalidation(invalidate: ReturnType<typeof vi.spyOn>) {
  expect(invalidate).toHaveBeenCalledWith({ queryKey: incidentDetailKey(INCIDENT_ID), refetchType: 'none' })
  expect(invalidate).toHaveBeenCalledWith({ queryKey: incidentKeys.all, refetchType: 'none' })
}

describe('useWorkOrder', () => {
  it('loads the order under its key', async () => {
    const { client } = await setup()
    expect(client.getQueryData(workOrderKey(ID))).toEqual(VIEW)
  })

  it('save puts the response straight into the cache, without refetching', async () => {
    const saved = makeView({ version: 3, title: 'Saved title' })
    const update = vi.spyOn(workOrderApi, 'updateWorkOrder').mockResolvedValue(saved)
    const { result, client, get, invalidate } = await setup()

    let outcome
    await act(async () => {
      outcome = await result.current.save({ id: ID, version: 2, title: 'Saved title' })
    })

    expect(update).toHaveBeenCalledWith({ id: ID, version: 2, title: 'Saved title' })
    expect(outcome).toEqual({ ok: true, data: saved })
    expect(client.getQueryData(workOrderKey(ID))).toEqual(saved)
    expect(get).not.toHaveBeenCalled()
    expectQuietIncidentInvalidation(invalidate)
  })

  it('refresh caches the view without its changes and returns them', async () => {
    const refreshed = makeView({ version: 3 })
    vi.spyOn(workOrderApi, 'refreshWorkOrder').mockResolvedValue({
      ...refreshed,
      changes: { updated: ['title'], kept: [] },
    })
    const { result, client, invalidate } = await setup()

    let outcome
    await act(async () => {
      outcome = await result.current.refresh()
    })

    expect(workOrderApi.refreshWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2 })
    expect(outcome).toEqual({ ok: true, data: { updated: ['title'], kept: [] } })
    expect(client.getQueryData(workOrderKey(ID))).toEqual(refreshed)
    expectQuietIncidentInvalidation(invalidate)
  })

  it('approve and reject send the cached version and cache the result', async () => {
    const approved = makeView({ status: 'approved', decidedBy: 'Sam', version: 3 })
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockResolvedValue(approved)
    vi.spyOn(workOrderApi, 'rejectWorkOrder').mockResolvedValue(approved)
    const { result, client } = await setup()

    await act(async () => {
      await result.current.approve()
    })
    expect(workOrderApi.approveWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2 })
    expect(client.getQueryData(workOrderKey(ID))).toEqual(approved)

    client.setQueryData(workOrderKey(ID), VIEW)
    await act(async () => {
      await result.current.reject('Duplicate')
    })
    expect(workOrderApi.rejectWorkOrder).toHaveBeenCalledWith({ id: ID, version: 2, reason: 'Duplicate' })
  })

  it('a version conflict sets conflict and leaves the cache alone', async () => {
    vi.spyOn(workOrderApi, 'updateWorkOrder').mockRejectedValue(conflict('VERSION_CONFLICT'))
    const { result, client, get } = await setup()

    let outcome
    await act(async () => {
      outcome = await result.current.save({ id: ID, version: 2, title: 'Mine' })
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'conflict' })
    expect(result.current.conflict).toBe(true)
    expect(client.getQueryData(workOrderKey(ID))).toEqual(VIEW)
    expect(get).not.toHaveBeenCalled()

    act(() => result.current.clearConflict())
    expect(result.current.conflict).toBe(false)
  })

  it('a stale approve refetches the order', async () => {
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(conflict('WORK_ORDER_STALE'))
    const { result, get } = await setup()
    get.mockResolvedValue(makeView({ isStale: true, staleReason: 'INCIDENT_CHANGED' }))

    let outcome
    await act(async () => {
      outcome = await result.current.approve()
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'stale', refetched: true })
    expect(get).toHaveBeenCalled()
    await waitFor(() => expect(result.current.query.data?.workOrder.isStale).toBe(true))
  })

  it('a stale approve whose refetch fails says so, so the page can show the message', async () => {
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(conflict('WORK_ORDER_STALE'))
    const { result, get } = await setup()
    get.mockRejectedValue(new ApiError('The server had a problem.', 500))

    let outcome
    await act(async () => {
      outcome = await result.current.approve()
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'stale', refetched: false })
    expect(get).toHaveBeenCalled()
  })

  it('a not-open refresh whose refetch fails says so', async () => {
    vi.spyOn(workOrderApi, 'refreshWorkOrder').mockRejectedValue(conflict('INCIDENT_NOT_OPEN'))
    const { result, get } = await setup()
    get.mockRejectedValue(new ApiError('The server had a problem.', 500))

    let outcome
    await act(async () => {
      outcome = await result.current.refresh()
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'notOpen', refetched: false })
  })

  it('not-draft refetches and returns who decided it', async () => {
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockRejectedValue(conflict('WORK_ORDER_NOT_DRAFT'))
    const { result, get } = await setup()
    get.mockResolvedValue(makeView({ status: 'approved', decidedBy: 'Alex' }))

    let outcome
    await act(async () => {
      outcome = await result.current.approve()
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'notDraft', decidedBy: 'Alex' })
    await waitFor(() => expect(result.current.query.data?.workOrder.status).toBe('approved'))
  })

  it('a refresh on a closed or merged incident refetches and reports not open', async () => {
    vi.spyOn(workOrderApi, 'refreshWorkOrder').mockRejectedValue(conflict('INCIDENT_NOT_OPEN'))
    const { result, get } = await setup()

    let outcome
    await act(async () => {
      outcome = await result.current.refresh()
    })

    expect(outcome).toMatchObject({ ok: false, kind: 'notOpen', refetched: true })
    expect(get).toHaveBeenCalled()
  })

  it('any other error returns the server message', async () => {
    vi.spyOn(workOrderApi, 'rejectWorkOrder').mockRejectedValue(new ApiError('The server had a problem.', 500))
    const { result } = await setup()

    let outcome
    await act(async () => {
      outcome = await result.current.reject('x')
    })

    expect(outcome).toEqual({ ok: false, kind: 'error', message: 'The server had a problem.' })
  })

  it('reports which action is running', async () => {
    let finish: (view: typeof VIEW) => void = () => {}
    vi.spyOn(workOrderApi, 'approveWorkOrder').mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const { result } = await setup()

    let running: Promise<unknown> = Promise.resolve()
    act(() => {
      running = result.current.approve()
    })
    await waitFor(() => expect(result.current.pending).toBe('approve'))
    await act(async () => {
      finish(VIEW)
      await running
    })
    expect(result.current.pending).toBeNull()
  })
})
