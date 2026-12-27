import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CircleCheck, RefreshCw } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { draftWorkOrder } from '../../api/workOrder'
import { incidentKeys } from '../../hooks/useIncidentData'
import { incidentDetailKey } from '../../hooks/useIncidentDetail'
import { workOrderKey } from '../../hooks/useWorkOrder'
import { ApiError, DEFAULT_ERROR_MESSAGE } from '../../lib/api'
import { workOrderPath } from '../../lib/evidence'
import { formatClockTime } from '../../lib/incidentLabels'
import type { IncidentDetail, WorkOrderSummary } from '../../types/incident'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'
import { StatusLine } from '../ui/StatusLine'
import styles from './WorkOrderSlot.module.css'

export interface WorkOrderSlotProps {
  incident: IncidentDetail
  // True while the incident page's split toolbar shows: the main button drops to secondary, so the page keeps one
  // primary.
  primaryDemoted: boolean
}

const SOURCE_WORD = { llm: 'AI-drafted', template: 'template' } as const

function decided(order: WorkOrderSummary): string {
  const by = order.decidedBy ?? 'a dispatcher'
  const at = order.decidedAt ? ` at ${formatClockTime(order.decidedAt)}` : ''
  if (order.status === 'approved') return `Approved by ${by}${at}`
  return `Rejected by ${by}${at}${order.rejectionReason ? `: “${order.rejectionReason}”` : ''}`
}

// The top of the incident page's right column (design: Work order slot). Its main button is the incident page's one
// primary action. Drafting navigates to the new order's page.
export function WorkOrderSlot({ incident, primaryDemoted }: WorkOrderSlotProps) {
  const headingId = useId()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const order = incident.workOrder
  const mainVariant = primaryDemoted ? 'secondary' : 'primary'

  const draft = useMutation({
    mutationFn: () => draftWorkOrder(incident.id),
    onSuccess: (response) => {
      const view = { workOrder: response.workOrder, incident: response.incident, crewOptions: response.crewOptions }
      queryClient.setQueryData(workOrderKey(view.workOrder.id), view)
      void queryClient.invalidateQueries({ queryKey: incidentDetailKey(incident.id), refetchType: 'none' })
      void queryClient.invalidateQueries({ queryKey: incidentKeys.all, refetchType: 'none' })
      void navigate(workOrderPath(view.workOrder.id))
    },
    onError: (error) => {
      // A 409 means the slot is out of date (closed, already approved): fetch the incident so it catches up.
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: incidentDetailKey(incident.id) })
      }
    },
  })

  if (incident.status === 'merged' && !order) return null

  const failed = draft.isError
  const errorMessage = failed ? draft.error.message || DEFAULT_ERROR_MESSAGE : null

  const draftButton = (
    <Button
      variant={mainVariant}
      ariaDisabled={draft.isPending}
      busy={draft.isPending}
      onClick={() => draft.mutate()}
    >
      {draft.isPending ? 'Drafting…' : failed ? 'Try again' : 'Draft work order'}
    </Button>
  )

  const linkClass = (primary: boolean) =>
    `${styles.linkButton} ${primary && !primaryDemoted ? styles.linkPrimary : styles.linkSecondary}`
  const orderLink = (label: string, primary: boolean) =>
    order && (
      <Link className={linkClass(primary)} to={workOrderPath(order.id)}>
        {label}
      </Link>
    )

  let status: ReactNode
  let actions: ReactNode
  const open = incident.status === 'open'
  const canDraft = open && (order ? order.canDraft : true)

  if (!open) {
    status = incident.status === 'closed' && <p className={styles.text}>Reopen the incident to draft a work order.</p>
    actions = orderLink('View work order', false)
  } else if (!order) {
    status = <p className={styles.text}>No work order yet.</p>
    actions = draftButton
  } else if (order.status === 'draft') {
    status = (
      <>
        <p className={styles.text}>
          Draft · started {formatClockTime(order.draftedAt)} · {SOURCE_WORD[order.descriptionSource]}
        </p>
        {order.isStale && (
          <StatusLine tone="warning" icon={RefreshCw}>
            Draft out of date — the incident changed since {formatClockTime(order.draftedAt)}
          </StatusLine>
        )}
      </>
    )
    actions = orderLink('Open draft', true)
  } else if (order.status === 'approved') {
    status = (
      <StatusLine tone="success" icon={CircleCheck}>
        {decided(order)}
      </StatusLine>
    )
    actions = (
      <>
        {orderLink('View work order', false)}
        {canDraft && draftButton}
      </>
    )
  } else {
    status = <p className={styles.text}>{decided(order)}</p>
    actions = canDraft && draftButton
  }

  return (
    <section className={styles.slot} aria-labelledby={headingId}>
      <h2 id={headingId} className={styles.heading}>
        Work order
      </h2>
      {status}
      {/* Always mounted, so "Drafting…" and a failure are announced. */}
      <div aria-live="polite" className={styles.live}>
        {draft.isPending && <Spinner className={styles.drafting} label="Drafting… usually under 10 seconds" />}
        {errorMessage && <StatusLine tone="danger">{errorMessage}</StatusLine>}
      </div>
      {actions && <div className={styles.actions}>{actions}</div>}
    </section>
  )
}
