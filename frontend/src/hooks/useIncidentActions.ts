import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { closeIncident, reopenIncident, splitIncident, undoMerge } from '../api/incidents'
import type { CloseChoice } from '../components/incidentDetail/CloseDialog'
import { useToast } from '../components/ui/useToast'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../lib/api'
import { incidentPath, reportsText, shortId } from '../lib/evidence'
import type { IncidentDetail } from '../types/incident'
import { incidentKeys } from './useIncidentData'
import { incidentDetailKey } from './useIncidentDetail'

export type IncidentAction = 'split' | 'undo' | 'close' | 'reopen'

type Variables =
  | { kind: 'split'; reportIds: string[] }
  | { kind: 'undo'; eventId: string }
  | { kind: 'close'; choice: CloseChoice }
  | { kind: 'reopen' }

export interface IncidentActionsOptions {
  detail: IncidentDetail
  // Any 409: the page is out of date (plan departure 6). The page closes the dialog and shows the banner.
  onConflict: () => void
  // The action worked: the page closes its dialog and clears the selection.
  onSuccess: (action: IncidentAction) => void
}

// The four dispatcher actions. Each sends the version on screen; on success a toast and a refetch, on a 409 the
// conflict state, on anything else the server's message for the open dialog.
export function useIncidentActions({ detail, onConflict, onSuccess }: IncidentActionsOptions) {
  const queryClient = useQueryClient()
  const { show } = useToast()
  const [error, setError] = useState<string | null>(null)
  const base = { incidentId: detail.id, expectedVersion: detail.version }

  const mutation = useMutation({
    mutationFn: async (variables: Variables) => {
      switch (variables.kind) {
        case 'split': {
          const result = await splitIncident({ ...base, reportIds: variables.reportIds })
          show({
            message: `Split ${reportsText(variables.reportIds.length)} into a new incident`,
            link: { to: incidentPath(result.created.id), label: 'Open new incident' },
          })
          return
        }
        case 'undo': {
          const result = await undoMerge({ ...base, eventId: variables.eventId })
          const skipped = result.reportIdsSkipped.length
          const lead = result.target.restored
            ? `Restored incident ${shortId(result.target.id)}`
            : `Moved ${reportsText(result.reportIdsMoved.length)} to a new incident`
          const tail = skipped > 0 ? `. ${reportsText(skipped)} ${skipped === 1 ? 'was' : 'were'} already split off.` : ''
          show({
            message: `${lead}${tail}`,
            link: { to: incidentPath(result.target.id), label: 'Open', ariaLabel: `Open incident ${result.target.id}` },
          })
          return
        }
        case 'close':
          await closeIncident({ ...base, ...variables.choice })
          show({ message: 'Incident closed' })
          return
        case 'reopen':
          await reopenIncident(base)
          show({ message: 'Incident reopened' })
      }
    },
  })

  const run = useCallback(
    async (variables: Variables) => {
      setError(null)
      try {
        await mutation.mutateAsync(variables)
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 409) onConflict()
        else setError(caught instanceof Error && caught.message ? caught.message : DEFAULT_ERROR_MESSAGE)
        return
      }
      onSuccess(variables.kind)
      void queryClient.invalidateQueries({ queryKey: incidentDetailKey(detail.id) })
      void queryClient.invalidateQueries({ queryKey: incidentKeys.all })
    },
    [mutation, onConflict, onSuccess, queryClient, detail.id],
  )

  return {
    split: (reportIds: string[]) => run({ kind: 'split', reportIds }),
    undo: (eventId: string) => run({ kind: 'undo', eventId }),
    close: (choice: CloseChoice) => run({ kind: 'close', choice }),
    reopen: () => run({ kind: 'reopen' }),
    pending: mutation.isPending ? (mutation.variables?.kind ?? null) : null,
    error,
    clearError: () => setError(null),
  }
}
