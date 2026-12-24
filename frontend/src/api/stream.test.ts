import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../lib/api'
import { FakeEventSource } from '../test/fakeEventSource'
import type { QueueStats, StreamState } from '../types/incident'
import { STREAM_MAX_FAILURES, STREAM_URL, openStream, type StreamHandlers } from './stream'

const UNAUTHENTICATED = new ApiError('Sign in to continue.', 401, { code: 'UNAUTHENTICATED' })

function handlers() {
  const states: StreamState[] = []
  return {
    states,
    onIncidentUpdated: vi.fn<(id: string) => void>(),
    onQueueStats: vi.fn<(stats: QueueStats) => void>(),
    onStateChange: vi.fn((state: StreamState) => {
      states.push(state)
    }),
    onReconnected: vi.fn<() => void>(),
    onUnauthenticated: vi.fn<() => void>(),
  } satisfies StreamHandlers & { states: StreamState[] }
}

function open(h: ReturnType<typeof handlers>, checkSession = vi.fn().mockResolvedValue({ displayName: 'Sam' })) {
  const connection = openStream(h, {
    createEventSource: (url) => new FakeEventSource(url),
    checkSession,
  })
  return { connection, checkSession }
}

// Lets the session check's promise settle.
const settle = () => vi.advanceTimersByTimeAsync(0)

beforeEach(() => {
  vi.useFakeTimers()
  FakeEventSource.reset()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('openStream', () => {
  it('connects to the stream URL and goes connecting → live on open', () => {
    const h = handlers()
    open(h)

    expect(FakeEventSource.latest().url).toBe(STREAM_URL)
    expect(h.states).toEqual(['connecting'])
    FakeEventSource.latest().emitOpen()
    expect(h.states).toEqual(['connecting', 'live'])
    expect(h.onReconnected).not.toHaveBeenCalled()
  })

  it('passes each incident.updated id on', () => {
    const h = handlers()
    open(h)
    FakeEventSource.latest().emitOpen()

    FakeEventSource.latest().emit('incident.updated', { incident_id: 'inc-7' })

    expect(h.onIncidentUpdated).toHaveBeenCalledWith('inc-7')
  })

  it('parses queue.stats into camelCase', () => {
    const h = handlers()
    open(h)

    FakeEventSource.latest().emit('queue.stats', {
      pending: 3,
      processing: 1,
      done: 120,
      failed: 2,
      extraction_paused: true,
      reason: 'daily_budget',
      resumes_at: '2026-12-24T17:00:00Z',
    })

    expect(h.onQueueStats).toHaveBeenCalledWith({
      pending: 3,
      processing: 1,
      done: 120,
      failed: 2,
      extractionPaused: true,
      reason: 'daily_budget',
      resumesAt: '2026-12-24T17:00:00Z',
    })
  })

  it('fills the paused fields when a queue.stats payload leaves them out', () => {
    const h = handlers()
    open(h)

    FakeEventSource.latest().emit('queue.stats', { pending: 0, processing: 0, done: 4, failed: 0 })

    expect(h.onQueueStats).toHaveBeenCalledWith({
      pending: 0,
      processing: 0,
      done: 4,
      failed: 0,
      extractionPaused: false,
      reason: null,
      resumesAt: null,
    })
  })

  it('ignores a malformed payload instead of throwing', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const h = handlers()
    open(h)

    FakeEventSource.latest().emit('incident.updated', 'not json')
    FakeEventSource.latest().emit('incident.updated', { other: 1 })
    FakeEventSource.latest().emit('queue.stats', '{"pending": "lots"}')

    expect(h.onIncidentUpdated).not.toHaveBeenCalled()
    expect(h.onQueueStats).not.toHaveBeenCalled()
  })

  it('an error moves to reconnecting and leaves the retry to the browser', async () => {
    const h = handlers()
    const { checkSession } = open(h)
    FakeEventSource.latest().emitOpen()

    FakeEventSource.latest().emitError()
    await settle()

    expect(h.states).toEqual(['connecting', 'live', 'reconnecting'])
    expect(checkSession).toHaveBeenCalledTimes(1)
    expect(FakeEventSource.instances).toHaveLength(1)
    expect(FakeEventSource.latest().closed).toBe(false)
  })

  it(`after ${STREAM_MAX_FAILURES} failures in a row it closes and goes offline`, async () => {
    const h = handlers()
    open(h)
    const source = FakeEventSource.latest()

    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) {
      source.emitError()
      await settle()
    }

    expect(h.states).toEqual(['connecting', 'reconnecting', 'offline'])
    expect(source.closed).toBe(true)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeEventSource.instances).toHaveLength(1)
  })

  it('an open in between resets the failure count', async () => {
    const h = handlers()
    open(h)
    const source = FakeEventSource.latest()

    source.emitError()
    source.emitError()
    source.emitOpen()
    source.emitError()
    source.emitError()
    await settle()

    expect(h.states.at(-1)).toBe('reconnecting')
    expect(source.closed).toBe(false)
  })

  it('fires onReconnected on the second open, not the first', async () => {
    const h = handlers()
    open(h)
    const source = FakeEventSource.latest()

    source.emitOpen()
    expect(h.onReconnected).not.toHaveBeenCalled()
    source.emitError()
    await settle()
    source.emitOpen()

    expect(h.onReconnected).toHaveBeenCalledTimes(1)
    expect(h.states).toEqual(['connecting', 'live', 'reconnecting', 'live'])
  })

  it('reconnect() after offline opens a new connection and reports reconnecting', async () => {
    const h = handlers()
    const { connection } = open(h)
    FakeEventSource.latest().emitOpen()
    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) FakeEventSource.latest().emitError()
    await settle()
    expect(h.states.at(-1)).toBe('offline')

    connection.reconnect()

    expect(FakeEventSource.instances).toHaveLength(2)
    expect(h.states.at(-1)).toBe('reconnecting')
    FakeEventSource.latest().emitOpen()
    expect(h.states.at(-1)).toBe('live')
    expect(h.onReconnected).toHaveBeenCalledTimes(1)
  })

  it('reopens by itself after the retry delay when the browser gives up on an error answer', async () => {
    const h = handlers()
    open(h)
    const first = FakeEventSource.latest()
    first.emitOpen()

    // A 502 while Render restarts: the browser closes the EventSource and won't retry.
    first.emitError(FakeEventSource.CLOSED)
    await settle()
    expect(FakeEventSource.instances).toHaveLength(1)

    await vi.advanceTimersByTimeAsync(3_000)

    expect(FakeEventSource.instances).toHaveLength(2)
    expect(h.states.at(-1)).toBe('reconnecting')
  })

  it('a 401 from the session check reports unauthenticated and stops retrying', async () => {
    const h = handlers()
    open(h, vi.fn().mockRejectedValue(UNAUTHENTICATED))
    const source = FakeEventSource.latest()
    source.emitOpen()

    source.emitError(FakeEventSource.CLOSED)
    await settle()

    expect(h.onUnauthenticated).toHaveBeenCalledTimes(1)
    expect(source.closed).toBe(true)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeEventSource.instances).toHaveLength(1)
  })

  it('a 401 found on the failure that goes offline still reports unauthenticated', async () => {
    const h = handlers()
    open(h, vi.fn().mockRejectedValue(UNAUTHENTICATED))

    for (let i = 0; i < STREAM_MAX_FAILURES; i += 1) FakeEventSource.latest().emitError()
    await settle()

    expect(h.onUnauthenticated).toHaveBeenCalled()
  })

  it('a network failure of the session check is not a sign-out', async () => {
    const h = handlers()
    open(h, vi.fn().mockRejectedValue(new ApiError('offline', 0)))

    FakeEventSource.latest().emitError()
    await settle()

    expect(h.onUnauthenticated).not.toHaveBeenCalled()
    expect(h.states.at(-1)).toBe('reconnecting')
  })

  it('close() closes the source and silences every handler', async () => {
    const h = handlers()
    const { connection } = open(h)
    const source = FakeEventSource.latest()

    connection.close()
    source.emitOpen()
    source.emit('incident.updated', { incident_id: 'x' })
    source.emitError(FakeEventSource.CLOSED)
    await vi.advanceTimersByTimeAsync(60_000)

    expect(source.closed).toBe(true)
    expect(h.states).toEqual(['connecting'])
    expect(h.onIncidentUpdated).not.toHaveBeenCalled()
    expect(FakeEventSource.instances).toHaveLength(1)
  })

  it('goes straight to offline when the browser has no EventSource', () => {
    const h = handlers()
    openStream(h, { createEventSource: null })

    expect(h.states).toEqual(['offline'])
  })
})
