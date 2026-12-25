import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { openStream, type StreamConnection } from '../api/stream'
import { createRefreshScheduler } from '../lib/refreshScheduler'
import type { QueueStats, StreamState } from '../types/incident'
import { incidentKeys } from './useIncidentData'
import { sessionKey } from './useSession'

// The list and map refresh at most once a second however many incidents change (spec: REFRESH_DEBOUNCE_MS).
export const REFRESH_DEBOUNCE_MS = 1_000

export interface IncidentStream {
  state: StreamState
  // null until the first queue.stats, and again from going offline until the next one.
  queueStats: QueueStats | null
  reconnect: () => void
}

export interface IncidentStreamOptions {
  // Called with the IDs of each flushed batch, and with 'all' after a reconnect. The incident page uses it to
  // refresh (or hold) its own query, which isn't under the list's key.
  onChange?: (ids: ReadonlySet<string> | 'all') => void
}

// Wires GET /api/v1/stream to TanStack Query: changed incidents are collected and both incident queries refetched
// at most once a second; after a reconnect both are refetched before "Live" shows again (missed events aren't
// replayed). A signed-out stream re-checks the session, and RequireSession then sends the dispatcher to login.
export function useIncidentStream({ onChange }: IncidentStreamOptions = {}): IncidentStream {
  const queryClient = useQueryClient()
  const [state, setState] = useState<StreamState>('connecting')
  const [syncing, setSyncing] = useState(false)
  const [queueStats, setQueueStats] = useState<QueueStats | null>(null)
  const connection = useRef<StreamConnection | null>(null)
  // The latest callback, so a new function each render doesn't reopen the stream.
  const onChangeRef = useRef(onChange)
  useEffect(() => {
    onChangeRef.current = onChange
  }, [onChange])

  useEffect(() => {
    let active = true
    const refetchIncidents = () => queryClient.invalidateQueries({ queryKey: incidentKeys.all })
    const scheduler = createRefreshScheduler({
      intervalMs: REFRESH_DEBOUNCE_MS,
      onFlush: (ids) => {
        void refetchIncidents()
        onChangeRef.current?.(ids)
      },
    })

    connection.current = openStream({
      onIncidentUpdated: (id) => scheduler.add(id),
      onQueueStats: setQueueStats,
      onStateChange: (next) => {
        // Counts from before going offline would read as current; the next queue.stats (sent first on every
        // connect) replaces them.
        if (next === 'offline') setQueueStats(null)
        setState(next)
      },
      onReconnected: () => {
        setSyncing(true)
        onChangeRef.current?.('all')
        // A failed refetch shows its own error in the list; the stream itself is live again either way.
        void refetchIncidents().finally(() => {
          if (active) setSyncing(false)
        })
      },
      onUnauthenticated: () => void queryClient.invalidateQueries({ queryKey: sessionKey }),
    })

    return () => {
      active = false
      scheduler.dispose()
      connection.current?.close()
      connection.current = null
    }
  }, [queryClient])

  return {
    state: syncing && state === 'live' ? 'reconnecting' : state,
    queueStats,
    reconnect: () => connection.current?.reconnect(),
  }
}
