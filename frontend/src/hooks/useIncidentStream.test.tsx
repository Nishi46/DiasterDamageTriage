import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest'
import * as authApi from '../api/auth'
import * as incidentsApi from '../api/incidents'
import { STREAM_MAX_FAILURES } from '../api/stream'
import { ApiError } from '../lib/api'
import { DEFAULT_FILTER } from '../lib/incidentFilter'
import { testQueryClient } from '../test/dispatchHarness'
import { FakeEventSource } from '../test/fakeEventSource'
import { listPage, makeIncident, toMapPoint } from '../test/incidentFixtures'
import type { IncidentListResponse } from '../types/incident'
import { sessionKey } from './useSession'
import { INCIDENT_FALLBACK_POLL_MS, useIncidentData } from './useIncidentData'
import { REFRESH_DEBOUNCE_MS, useIncidentStream } from './useIncidentStream'

const A = makeIncident({ id: 'a' })

function Probe({ onChange }: { onChange?: (ids: ReadonlySet<string> | 'all') => void }) {
  const stream = useIncidentStream({ onChange })
  const { list } = useIncidentData(DEFAULT_FILTER, {
    pollMs: stream.state === 'offline' ? INCIDENT_FALLBACK_POLL_MS : false,
  })
  return (
    <div>
      <p data-testid="state">{stream.state}</p>
      <p data-testid="list">{list.status}</p>
      <p data-testid="stats">{stream.queueStats ? JSON.stringify(stream.queueStats) : 'none'}</p>
      <button type="button" onClick={stream.reconnect}>
        reconnect
      </button>
    </div>
  )
}

const flush = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms))
const state = () => screen.getByTestId('state').textContent

async function renderProbe(onChange?: (ids: ReadonlySet<string> | 'all') => void) {
  const client = testQueryClient()
  client.setQueryData(sessionKey, { displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  const result = render(
    <QueryClientProvider client={client}>
      <Probe onChange={onChange} />
    </QueryClientProvider>,
  )
  await flush()
  expect(screen.getByTestId('list')).toHaveTextContent('ready')
  return { ...result, client }
}

let list: MockInstance<typeof incidentsApi.listIncidents>
let map: MockInstance<typeof incidentsApi.mapIncidents>

beforeEach(() => {
  vi.useFakeTimers()
  FakeEventSource.reset()
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.spyOn(authApi, 'me').mockResolvedValue({ displayName: 'Sam', expiresAt: '2026-12-23T06:00:00Z' })
  list = vi.spyOn(incidentsApi, 'listIncidents').mockResolvedValue(listPage([A]))
  map = vi.spyOn(incidentsApi, 'mapIncidents').mockResolvedValue({ items: [toMapPoint(A)], truncated: false })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useIncidentStream', () => {
  it('opens the stream on mount, goes live on open and closes on unmount', async () => {
    const { unmount } = await renderProbe()
    expect(state()).toBe('connecting')

    act(() => FakeEventSource.latest().emitOpen())
    expect(state()).toBe('live')

    unmount()
    expect(FakeEventSource.latest().closed).toBe(true)
  })

  it('several incident.updated within 1 s cause exactly one refetch of each query', async () => {
    await renderProbe()
    act(() => FakeEventSource.latest().emitOpen())
    const listCalls = list.mock.calls.length
    const mapCalls = map.mock.calls.length

    for (const id of ['a', 'b', 'c', 'a', 'd']) {
      act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: id }))
      await flush(150)
    }
    await flush(REFRESH_DEBOUNCE_MS)

    expect(list.mock.calls.length).toBe(listCalls + 1)
    expect(map.mock.calls.length).toBe(mapCalls + 1)
  })

  it('does not poll while the stream is live', async () => {
    await renderProbe()
    act(() => FakeEventSource.latest().emitOpen())
    const listCalls = list.mock.calls.length

    await flush(INCIDENT_FALLBACK_POLL_MS * 3)

    expect(list.mock.calls.length).toBe(listCalls)
  })

  it('a reconnect refetches both queries and reports Live only once they finish', async () => {
    await renderProbe()
    const source = FakeEventSource.latest()
    act(() => source.emitOpen())
    act(() => source.emitError())
    await flush()
    expect(state()).toBe('reconnecting')

    let resolveList: (value: IncidentListResponse) => void = () => {}
    list.mockImplementationOnce(() => new Promise((resolve) => (resolveList = resolve)))
    const mapCalls = map.mock.calls.length
    act(() => source.emitOpen())
    await flush()

    expect(state()).toBe('reconnecting')
    expect(map.mock.calls.length).toBe(mapCalls + 1)

    resolveList(listPage([A]))
    await flush()
    expect(state()).toBe('live')
  })

  it('a reconnect whose refetch fails still returns to Live (the list shows its own error)', async () => {
    await renderProbe()
    const source = FakeEventSource.latest()
    act(() => source.emitOpen())
    act(() => source.emitError())
    list.mockRejectedValueOnce(new ApiError('Something went wrong.', 500))

    act(() => source.emitOpen())
    await flush()

    expect(state()).toBe('live')
  })

  it('passes queue.stats on', async () => {
    await renderProbe()

    act(() =>
      FakeEventSource.latest().emit('queue.stats', {
        pending: 3,
        processing: 1,
        done: 120,
        failed: 2,
        extraction_paused: false,
        reason: null,
        resumes_at: null,
      }),
    )

    expect(JSON.parse(screen.getByTestId('stats').textContent ?? '')).toMatchObject({ pending: 3, failed: 2 })
  })

  it('drops the queue stats when the stream goes offline, so old counts never return', async () => {
    await renderProbe()
    const stats = {
      pending: 3,
      processing: 1,
      done: 120,
      failed: 2,
      extraction_paused: false,
      reason: null,
      resumes_at: null,
    }
    act(() => FakeEventSource.latest().emit('queue.stats', stats))
    expect(screen.getByTestId('stats')).not.toHaveTextContent('none')

    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) act(() => FakeEventSource.latest().emitError())
    await flush()
    expect(state()).toBe('offline')
    expect(screen.getByTestId('stats')).toHaveTextContent('none')

    act(() => screen.getByRole('button', { name: 'reconnect' }).click())
    act(() => FakeEventSource.latest().emitOpen())
    expect(screen.getByTestId('stats')).toHaveTextContent('none')
    act(() => FakeEventSource.latest().emit('queue.stats', { ...stats, pending: 1 }))
    expect(JSON.parse(screen.getByTestId('stats').textContent ?? '')).toMatchObject({ pending: 1 })
  })

  it('offline falls back to polling both queries, and Reconnect stops it once live', async () => {
    await renderProbe()
    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) act(() => FakeEventSource.latest().emitError())
    await flush()
    expect(state()).toBe('offline')
    const listCalls = list.mock.calls.length
    const mapCalls = map.mock.calls.length

    await flush(INCIDENT_FALLBACK_POLL_MS)
    expect(list.mock.calls.length).toBe(listCalls + 1)
    expect(map.mock.calls.length).toBe(mapCalls + 1)

    act(() => screen.getByRole('button', { name: 'reconnect' }).click())
    act(() => FakeEventSource.latest().emitOpen())
    await flush()
    expect(state()).toBe('live')
    const afterReconnect = list.mock.calls.length
    await flush(INCIDENT_FALLBACK_POLL_MS * 2)
    expect(list.mock.calls.length).toBe(afterReconnect)
  })

  it('a signed-out stream re-checks the session, which sends RequireSession to login', async () => {
    const { client } = await renderProbe()
    const me = vi.mocked(authApi.me)
    me.mockRejectedValue(new ApiError('Sign in to continue.', 401, { code: 'UNAUTHENTICATED' }))
    const invalidate = vi.spyOn(client, 'invalidateQueries')

    act(() => FakeEventSource.latest().emitError(FakeEventSource.CLOSED))
    await flush()

    expect(invalidate).toHaveBeenCalledWith({ queryKey: sessionKey })
  })

  it('hands the flushed IDs to onChange once per debounce', async () => {
    const onChange = vi.fn()
    await renderProbe(onChange)
    act(() => FakeEventSource.latest().emitOpen())

    for (const id of ['a', 'b', 'a']) {
      act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: id }))
      await flush(150)
    }
    expect(onChange).not.toHaveBeenCalled()
    await flush(REFRESH_DEBOUNCE_MS)

    expect(onChange).toHaveBeenCalledTimes(1)
    expect(onChange).toHaveBeenCalledWith(new Set(['a', 'b']))
  })

  it("calls onChange with 'all' after a reconnect, since missed events aren't replayed", async () => {
    const onChange = vi.fn()
    await renderProbe(onChange)
    const source = FakeEventSource.latest()
    act(() => source.emitOpen())
    act(() => source.emitError())
    act(() => source.emitOpen())
    await flush()

    expect(onChange).toHaveBeenCalledWith('all')
  })

  it('uses the latest onChange without reopening the stream', async () => {
    const first = vi.fn()
    const second = vi.fn()
    const { rerender, client } = await renderProbe(first)
    rerender(
      <QueryClientProvider client={client}>
        <Probe onChange={second} />
      </QueryClientProvider>,
    )
    expect(FakeEventSource.instances).toHaveLength(1)

    act(() => FakeEventSource.latest().emit('incident.updated', { incident_id: 'a' }))
    await flush(REFRESH_DEBOUNCE_MS)

    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledWith(new Set(['a']))
  })
})
