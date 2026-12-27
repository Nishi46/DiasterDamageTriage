import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import {
  approveWorkOrder,
  getWorkOrder,
  refreshWorkOrder,
  rejectWorkOrder,
  updateWorkOrder,
} from '../api/workOrder'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../lib/api'
import type { RefreshChanges, UpdateWorkOrderRequest, WorkOrderView } from '../types/workOrder'
import { incidentKeys } from './useIncidentData'
import { incidentDetailKey } from './useIncidentDetail'

export const workOrderKey = (id: string) => ['workOrder', id] as const

export type WorkOrderAction = 'save' | 'refresh' | 'approve' | 'reject'

// conflict: someone else saved first (VERSION_CONFLICT); the typed values stay, the banner offers Reload.
// stale: approve found the incident changed; the refetched order carries the reason.
// notOpen: refresh found the incident closed or merged; the refetched order carries the reason.
//   `refetched` is false when that refetch failed, so the order on screen doesn't show why: say `message` instead.
// notDraft: someone already decided it; the refetched order says who.
export type ActionFailure =
  | { ok: false; kind: 'conflict'; message: string }
  | { ok: false; kind: 'stale' | 'notOpen'; message: string; refetched: boolean }
  | { ok: false; kind: 'notDraft'; message: string; decidedBy: string | null }
  | { ok: false; kind: 'error'; message: string }

export type ActionResult<T> = { ok: true; data: T } | ActionFailure

type Variables =
  | { kind: 'save'; request: UpdateWorkOrderRequest }
  | { kind: 'refresh'; version: number }
  | { kind: 'approve'; version: number }
  | { kind: 'reject'; version: number; reason: string }

type MutationData = { view: WorkOrderView; changes: RefreshChanges | null }

// One work order and the dispatcher's four actions on it. Every response is the full read shape, so it goes straight
// into the cache (no refetch); the incident's queries are only marked out of date, for the next time they're shown.
export function useWorkOrder(id: string) {
  const queryClient = useQueryClient()
  const [conflict, setConflict] = useState(false)
  const query = useQuery({
    queryKey: workOrderKey(id),
    queryFn: ({ signal }) => getWorkOrder(id, signal),
  })

  const mutation = useMutation({
    mutationFn: async (variables: Variables): Promise<MutationData> => {
      const base = { id, version: 'version' in variables ? variables.version : variables.request.version }
      switch (variables.kind) {
        case 'save':
          return { view: await updateWorkOrder(variables.request), changes: null }
        case 'refresh': {
          const { changes, ...view } = await refreshWorkOrder(base)
          return { view, changes }
        }
        case 'approve':
          return { view: await approveWorkOrder(base), changes: null }
        case 'reject':
          return { view: await rejectWorkOrder({ ...base, reason: variables.reason }), changes: null }
      }
    },
  })

  // The fresh order, or null when the refetch failed (the cache then still holds the old one).
  const refetchOrder = useCallback(async (): Promise<WorkOrderView | null> => {
    try {
      await queryClient.invalidateQueries({ queryKey: workOrderKey(id) }, { throwOnError: true })
    } catch {
      return null
    }
    return queryClient.getQueryData<WorkOrderView>(workOrderKey(id)) ?? null
  }, [id, queryClient])

  const run = useCallback(
    async (variables: Variables): Promise<ActionResult<MutationData>> => {
      try {
        const data = await mutation.mutateAsync(variables)
        queryClient.setQueryData(workOrderKey(id), data.view)
        void queryClient.invalidateQueries({
          queryKey: incidentDetailKey(data.view.workOrder.incidentId),
          refetchType: 'none',
        })
        void queryClient.invalidateQueries({ queryKey: incidentKeys.all, refetchType: 'none' })
        setConflict(false)
        return { ok: true, data }
      } catch (caught) {
        const message = caught instanceof Error && caught.message ? caught.message : DEFAULT_ERROR_MESSAGE
        const code = caught instanceof ApiError && caught.status === 409 ? caught.code : undefined
        switch (code) {
          case 'VERSION_CONFLICT':
            setConflict(true)
            return { ok: false, kind: 'conflict', message }
          case 'WORK_ORDER_STALE':
            return { ok: false, kind: 'stale', message, refetched: (await refetchOrder()) !== null }
          case 'INCIDENT_NOT_OPEN':
            return { ok: false, kind: 'notOpen', message, refetched: (await refetchOrder()) !== null }
          case 'WORK_ORDER_NOT_DRAFT': {
            const fresh = await refetchOrder()
            return { ok: false, kind: 'notDraft', message, decidedBy: fresh?.workOrder.decidedBy ?? null }
          }
          default:
            return { ok: false, kind: 'error', message }
        }
      }
    },
    [id, mutation, queryClient, refetchOrder],
  )

  // Read at call time, so an action right after a cache write sends the version it now holds.
  const currentVersion = useCallback(
    () => queryClient.getQueryData<WorkOrderView>(workOrderKey(id))?.workOrder.version ?? 0,
    [id, queryClient],
  )

  const save = useCallback(
    async (request: UpdateWorkOrderRequest): Promise<ActionResult<WorkOrderView>> => {
      const result = await run({ kind: 'save', request })
      return result.ok ? { ok: true, data: result.data.view } : result
    },
    [run],
  )
  const refresh = useCallback(async (): Promise<ActionResult<RefreshChanges>> => {
    const result = await run({ kind: 'refresh', version: currentVersion() })
    return result.ok ? { ok: true, data: result.data.changes ?? { updated: [], kept: [] } } : result
  }, [run, currentVersion])
  const approve = useCallback(async (): Promise<ActionResult<WorkOrderView>> => {
    const result = await run({ kind: 'approve', version: currentVersion() })
    return result.ok ? { ok: true, data: result.data.view } : result
  }, [run, currentVersion])
  const reject = useCallback(
    async (reason: string): Promise<ActionResult<WorkOrderView>> => {
      const result = await run({ kind: 'reject', version: currentVersion(), reason })
      return result.ok ? { ok: true, data: result.data.view } : result
    },
    [run, currentVersion],
  )

  return {
    query,
    save,
    refresh,
    approve,
    reject,
    pending: mutation.isPending ? (mutation.variables?.kind ?? null) : null,
    conflict,
    clearConflict: useCallback(() => setConflict(false), []),
  }
}
