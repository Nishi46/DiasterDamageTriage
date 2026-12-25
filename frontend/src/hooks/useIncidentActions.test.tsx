import { QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../components/ui/Toast'
import { testQueryClient } from '../test/dispatchHarness'
import { makeDetail, toWire } from '../test/incidentDetailFixtures'
import { useIncidentActions } from './useIncidentActions'

const DETAIL = makeDetail()
const SIDE = { id: DETAIL.id, version: 5, report_count: 1, priority: 70 }

function respond(body: unknown, status = 200) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function errorBody(code: string, message: string, status: number) {
  return { error: { code, message, status, details: [] } }
}

function setup() {
  const client = testQueryClient()
  client.setQueryData(['incident', DETAIL.id], DETAIL)
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  const onConflict = vi.fn()
  const onSuccess = vi.fn()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ToastProvider>{children}</ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>
  )
  const hook = renderHook(() => useIncidentActions({ detail: DETAIL, onConflict, onSuccess }), { wrapper })
  return { ...hook, invalidate, onConflict, onSuccess }
}


afterEach(() => {
  vi.useRealTimers()
})

describe('useIncidentActions', () => {
  it('splits with the shown version, toasts with a link, refetches and reports success', async () => {
    const fetchMock = respond({ source: SIDE, created: { ...SIDE, id: 'new-1', version: 1 }, merge_blocks_created: 2 })
    const { result, invalidate, onSuccess } = setup()

    await act(() => result.current.split(['r2', 'r3']))

    expect(JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string)).toEqual({
      incident_id: DETAIL.id,
      report_ids: ['r2', 'r3'],
      expected_version: 4,
    })
    expect(screen.getByText('Split 2 reports into a new incident')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open new incident' })).toHaveAttribute('href', '/dispatch/incident?id=new-1')
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['incident', DETAIL.id] })
    expect(onSuccess).toHaveBeenCalledWith('split')
    expect(result.current.error).toBeNull()
  })

  it('undoes into a new incident and counts skipped reports', async () => {
    respond({
      source: SIDE,
      target: { ...SIDE, id: 'new-2', restored: false },
      report_ids_moved: ['r3'],
      report_ids_skipped: ['r9'],
      merge_blocks_created: 1,
    })
    const { result } = setup()

    await act(() => result.current.undo('e-merge-3'))

    expect(screen.getByText('Moved 1 report to a new incident. 1 report was already split off.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open incident new-2' })).toHaveTextContent('Open')
  })

  it('names a restored incident', async () => {
    respond({
      source: SIDE,
      target: { ...SIDE, id: '77d00000', restored: true },
      report_ids_moved: ['r2', 'r3'],
      report_ids_skipped: [],
      merge_blocks_created: 1,
    })
    const { result } = setup()

    await act(() => result.current.undo('e-abs'))

    expect(screen.getByText('Restored incident 77d…')).toBeInTheDocument()
  })

  it('closes and reopens with toasts', async () => {
    const fetchMock = respond({ id: DETAIL.id, status: 'closed', closed_reason: 'resolved', version: 5 })
    const { result, onSuccess } = setup()

    await act(() => result.current.close({ reason: 'resolved', note: 'Crew cleared it' }))
    expect(JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string)).toEqual({
      incident_id: DETAIL.id,
      expected_version: 4,
      reason: 'resolved',
      note: 'Crew cleared it',
    })
    expect(screen.getByText('Incident closed')).toBeInTheDocument()
    expect(onSuccess).toHaveBeenCalledWith('close')

    respond({ id: DETAIL.id, status: 'open', closed_reason: null, version: 6 })
    await act(() => result.current.reopen())
    expect(screen.getByText('Incident reopened')).toBeInTheDocument()
  })

  it.each([
    ['VERSION_CONFLICT'],
    ['INCIDENT_CLOSED'],
    ['INCIDENT_NOT_OPEN'],
    ['ALREADY_UNDONE'],
    ['NOTHING_TO_UNDO'],
    ['INVALID_STATUS_TRANSITION'],
  ])('treats a 409 %s as a conflict, with no dialog error', async (code) => {
    respond(errorBody(code, 'Out of date.', 409), 409)
    const { result, onConflict, onSuccess } = setup()

    await act(() => result.current.split(['r2']))

    expect(onConflict).toHaveBeenCalled()
    expect(onSuccess).not.toHaveBeenCalled()
    expect(result.current.error).toBeNull()
  })

  it('keeps a 400 or 422 message for the dialog', async () => {
    respond(errorBody('SPLIT_WOULD_EMPTY_INCIDENT', 'At least one report has to stay in the incident.', 400), 400)
    const { result, onConflict } = setup()

    await act(() => result.current.split(['r1', 'r2', 'r3']))
    expect(result.current.error).toBe('At least one report has to stay in the incident.')
    expect(onConflict).not.toHaveBeenCalled()

    respond(errorBody('VALIDATION_ERROR', 'The note can be at most 500 characters.', 422), 422)
    await act(() => result.current.close({ reason: 'resolved', note: 'x' }))
    expect(result.current.error).toBe('The note can be at most 500 characters.')

    act(() => result.current.clearError())
    expect(result.current.error).toBeNull()
  })

  it('reports which action is sending', async () => {
    let resolve: (response: Response) => void = () => {}
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((r) => (resolve = r))))
    const { result } = setup()

    let done: Promise<void> = Promise.resolve()
    act(() => {
      done = result.current.reopen()
    })
    await waitFor(() => expect(result.current.pending).toBe('reopen'))

    resolve(new Response(JSON.stringify(toWire({ id: DETAIL.id, status: 'open', closedReason: null, version: 5 }))))
    await act(() => done)
    await waitFor(() => expect(result.current.pending).toBeNull())
  })
})
