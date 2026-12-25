import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback } from 'react'
import { getIncident } from '../api/incidents'
import type { IncidentDetail } from '../types/incident'
import { REFRESH_DEBOUNCE_MS } from './useIncidentStream'

export const incidentDetailKey = (id: string) => ['incident', id] as const

export interface IncidentDetailOptions {
  // True while reports are selected or a dialog is open: nothing may swap the data underneath the dispatcher.
  held: boolean
  // Poll on this interval (the page passes one while the stream is offline); false leaves refreshes to the stream.
  pollMs?: number | false
}

// 'same': the change didn't touch membership (a rescore, a work order event) and is now in the cache.
// 'conflict': the version moved or the incident was merged away; the caller shows the conflict banner.
export type HeldChange = 'same' | 'conflict'

export function useIncidentDetail(id: string, { held, pollMs = false }: IncidentDetailOptions) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: incidentDetailKey(id),
    queryFn: ({ signal }) => getIncident(id, signal),
    // Fresh for one stream interval, so the redirect's seeded answer isn't fetched again the moment the URL changes.
    // Stream changes invalidate it explicitly, so this never delays a real update.
    staleTime: REFRESH_DEBOUNCE_MS,
    refetchOnWindowFocus: !held,
    refetchInterval: held ? false : pollMs,
  })

  // A stream change while held: fetch outside the cache and compare versions. A same-version copy can't
  // invalidate the selection, so it goes straight in; this also hides the echo of the dispatcher's own action,
  // whose refetch has already landed by the time the stream reports it.
  const checkHeldChange = useCallback(async (): Promise<HeldChange> => {
    const current = queryClient.getQueryData<IncidentDetail>(incidentDetailKey(id))
    const fresh = await getIncident(id)
    if (!current || fresh.id !== current.id || fresh.version !== current.version) return 'conflict'
    queryClient.setQueryData(incidentDetailKey(id), fresh)
    return 'same'
  }, [id, queryClient])

  return { query, checkHeldChange }
}
