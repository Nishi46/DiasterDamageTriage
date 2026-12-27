import { useQueryClient } from '@tanstack/react-query'
import { useIncidentStream, type IncidentStream } from './useIncidentStream'
import { workOrderKey } from './useWorkOrder'

// The work order page's live updates: an order goes stale when its incident changes, so a change to that incident
// (or a reconnect, which may have missed one) refetches the order, and the stale banner appears without a reload.
// Mounted per page, like the incident page's stream. `incidentId` is null until the order has loaded.
export function useWorkOrderStream(workOrderId: string, incidentId: string | null): IncidentStream {
  const queryClient = useQueryClient()
  return useIncidentStream({
    onChange: (ids) => {
      if (incidentId === null) return
      if (ids !== 'all' && !ids.has(incidentId)) return
      void queryClient.invalidateQueries({ queryKey: workOrderKey(workOrderId) })
    },
  })
}
