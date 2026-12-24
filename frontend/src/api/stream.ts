import { ApiError } from '../lib/api'
import { keysToCamel } from '../lib/caseConvert'
import type { ExtractionPauseReason, QueueStats, StreamState } from '../types/incident'
import { me } from './auth'

export const STREAM_URL = '/api/v1/stream'
// Failures in a row (no successful open between them) before the client stops and shows Offline (spec, States).
export const STREAM_MAX_FAILURES = 3
// Matches the server's `retry: 3000`. Used only when the browser gives up by itself (an HTTP error answer).
export const STREAM_RETRY_MS = 3_000

// The part of EventSource this module uses, so tests can pass a fake.
export interface EventSourceLike {
  readonly readyState: number
  onopen: ((event: Event) => void) | null
  onerror: ((event: Event) => void) | null
  addEventListener(name: string, listener: (event: MessageEvent) => void): void
  close(): void
}

export interface StreamHandlers {
  onIncidentUpdated: (incidentId: string) => void
  onQueueStats: (stats: QueueStats) => void
  onStateChange: (state: StreamState) => void
  // Every open after the first: events were missed in between, so the caller refetches (spec, Reconnecting).
  onReconnected: () => void
  // The session ended. The stream is closed and won't retry.
  onUnauthenticated: () => void
}

export interface StreamConnection {
  // Opens a fresh connection, for the Offline state's Reconnect button.
  reconnect: () => void
  close: () => void
}

export interface OpenStreamOptions {
  url?: string
  // null means the browser has no EventSource: the stream is Offline from the start and the caller polls.
  createEventSource?: ((url: string) => EventSourceLike) | null
  // Asked after each error, because EventSource never exposes the HTTP status: a 401 here means signed out.
  checkSession?: () => Promise<unknown>
}

const EVENT_SOURCE_CLOSED = 2

function defaultCreateEventSource(): ((url: string) => EventSourceLike) | null {
  if (typeof globalThis.EventSource !== 'function') return null
  // Same origin, so the session cookie goes with the request without withCredentials.
  return (url) => new EventSource(url)
}

function parseJson(data: unknown): unknown {
  if (typeof data !== 'string') return undefined
  try {
    return JSON.parse(data)
  } catch {
    return undefined
  }
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function parseIncidentId(data: unknown): string | null {
  const body = parseJson(data) as { incident_id?: unknown } | undefined
  return typeof body?.incident_id === 'string' ? body.incident_id : null
}

// The four counts are required; the paused fields default to "not paused" so an older payload still works.
export function parseQueueStats(data: unknown): QueueStats | null {
  const body = keysToCamel<Record<string, unknown> | undefined>(parseJson(data))
  if (typeof body !== 'object' || body === null) return null
  const { pending, processing, done, failed } = body
  if (!isCount(pending) || !isCount(processing) || !isCount(done) || !isCount(failed)) return null
  return {
    pending,
    processing,
    done,
    failed,
    extractionPaused: body.extractionPaused === true,
    reason: typeof body.reason === 'string' ? (body.reason as ExtractionPauseReason) : null,
    resumesAt: typeof body.resumesAt === 'string' ? body.resumesAt : null,
  }
}

// Wraps the dispatcher's server-sent events stream and reports its connection state.
// connecting → live; an error → reconnecting (the browser retries after the server's `retry`);
// STREAM_MAX_FAILURES errors in a row → closed and offline until reconnect().
export function openStream(handlers: StreamHandlers, options: OpenStreamOptions = {}): StreamConnection {
  const url = options.url ?? STREAM_URL
  const createEventSource =
    options.createEventSource === undefined ? defaultCreateEventSource() : options.createEventSource
  const checkSession = options.checkSession ?? (() => me())

  let source: EventSourceLike | null = null
  let state: StreamState | null = null
  let failures = 0
  let hasOpened = false
  let stopped = false
  let retryTimer: ReturnType<typeof setTimeout> | null = null
  // Bumped on each connect, so a slow session check can't act on a connection that was replaced.
  let generation = 0

  const setState = (next: StreamState) => {
    if (stopped || next === state) return
    state = next
    handlers.onStateChange(next)
  }

  const clearRetry = () => {
    if (retryTimer !== null) clearTimeout(retryTimer)
    retryTimer = null
  }

  const closeSource = () => {
    clearRetry()
    source?.close()
    source = null
  }

  const verifySession = (from: number) => {
    checkSession().catch((error: unknown) => {
      // Still acts after going offline (the source is closed but not replaced).
      if (stopped || generation !== from) return
      if (error instanceof ApiError && error.status === 401) {
        closeSource()
        stopped = true
        handlers.onUnauthenticated()
      }
    })
  }

  const connect = (initial: StreamState) => {
    closeSource()
    generation += 1
    if (!createEventSource) {
      setState('offline')
      return
    }
    const current = createEventSource(url)
    const currentGeneration = generation
    source = current
    setState(initial)

    current.onopen = () => {
      if (stopped || source !== current) return
      failures = 0
      const reconnected = hasOpened
      hasOpened = true
      setState('live')
      if (reconnected) handlers.onReconnected()
    }

    current.onerror = () => {
      if (stopped || source !== current) return
      failures += 1
      verifySession(currentGeneration)
      if (failures >= STREAM_MAX_FAILURES) {
        closeSource()
        setState('offline')
        return
      }
      setState('reconnecting')
      // An HTTP error answer (a 502 during a restart, say) closes the EventSource for good: retry by hand.
      if (current.readyState === EVENT_SOURCE_CLOSED && retryTimer === null) {
        retryTimer = setTimeout(() => {
          retryTimer = null
          if (!stopped && source === current) connect('reconnecting')
        }, STREAM_RETRY_MS)
      }
    }

    current.addEventListener('incident.updated', (event) => {
      if (stopped || source !== current) return
      const id = parseIncidentId(event.data)
      if (id === null) console.warn('Ignoring a malformed incident.updated event')
      else handlers.onIncidentUpdated(id)
    })

    current.addEventListener('queue.stats', (event) => {
      if (stopped || source !== current) return
      const stats = parseQueueStats(event.data)
      if (stats === null) console.warn('Ignoring a malformed queue.stats event')
      else handlers.onQueueStats(stats)
    })
  }

  connect('connecting')

  return {
    reconnect: () => {
      if (stopped) return
      failures = 0
      connect('reconnecting')
    },
    close: () => {
      closeSource()
      stopped = true
    },
  }
}
