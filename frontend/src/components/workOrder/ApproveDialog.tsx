import { Sparkles, TriangleAlert } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { reportsText } from '../../lib/evidence'
import { formatClockTime } from '../../lib/incidentLabels'
import type { StaleReason, WorkOrder } from '../../types/workOrder'
import { Button } from '../ui/Button'
import { Dialog, type DialogProps } from '../ui/Dialog'
import { ErrorSummary } from '../ui/ErrorSummary'
import { Spinner } from '../ui/Spinner'
import styles from './WorkOrderDialogs.module.css'

export interface ApproveDialogProps {
  order: WorkOrder
  crewLabel: string
  // Live: the stream (or a 409 WORK_ORDER_STALE) can make the draft stale while the dialog is open.
  staleReason: StaleReason | null
  sending: boolean
  error: string | null
  onConfirm: () => void
  onCancel: () => void
  opener: DialogProps['opener']
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

// Approval asks once more, showing what the order is based on (design: Dialogs, Approve).
export function ApproveDialog({ order, crewLabel, staleReason, sending, error, onConfirm, onCancel, opener }: ApproveDialogProps) {
  const staleRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (staleReason) staleRef.current?.focus()
  }, [staleReason])

  const aiUnedited = order.descriptionSource === 'llm' && !order.editedFields.includes('description')
  const staleText =
    staleReason === 'INCIDENT_CHANGED'
      ? 'The incident changed while this was open. Close this and refresh the draft.'
      : "The incident was merged or closed while this was open. This draft can't be approved — close this and reject it."

  return (
    <Dialog
      title="Approve this work order?"
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={
        <>
          <Button variant="secondary" ariaDisabled={sending} onClick={onCancel}>
            Cancel
          </Button>
          <Button variant="primary" ariaDisabled={sending || staleReason !== null} busy={sending} onClick={onConfirm}>
            {sending ? <Spinner label="Approving…" /> : 'Approve'}
          </Button>
        </>
      }
    >
      <ErrorSummary items={error ? [{ fieldId: '', message: error }] : []} focusKey={error} />
      {staleReason && (
        <p ref={staleRef} className={styles.staleLine} tabIndex={-1}>
          <TriangleAlert className={styles.icon} aria-hidden="true" focusable="false" />
          {staleText}
        </p>
      )}
      <div className={styles.summary}>
        <p className={styles.title}>{order.title}</p>
        <p className={styles.line}>
          Based on {reportsText(order.incidentReportCount)}, as of {formatClockTime(order.draftedAt)}
        </p>
        <p className={styles.line}>
          {[
            crewLabel,
            count(order.equipment.length, 'item of equipment', 'items of equipment'),
            count(order.safetyNotes.length, 'safety note', 'safety notes'),
          ].join(' · ')}
        </p>
        {aiUnedited && (
          <p className={styles.aiLine}>
            <Sparkles className={styles.icon} aria-hidden="true" focusable="false" />
            The description is AI-drafted and you haven&apos;t edited it.
          </p>
        )}
      </div>
      <p className={styles.hint}>
        Approving marks this order as approved for dispatch. This demo doesn&apos;t contact any crew. The order can&apos;t
        be edited afterwards.
      </p>
    </Dialog>
  )
}
