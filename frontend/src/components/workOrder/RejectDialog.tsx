import { useId, useState, type FormEvent } from 'react'
import { Button } from '../ui/Button'
import { Dialog, type DialogProps } from '../ui/Dialog'
import { ErrorSummary } from '../ui/ErrorSummary'
import { Spinner } from '../ui/Spinner'
import type { StaleReason } from '../../types/workOrder'
import styles from './WorkOrderDialogs.module.css'

// The server's limit on a rejection reason (1–500). Its 422 is the real check.
export const REASON_MAX = 500

export interface RejectDialogProps {
  sending: boolean
  error: string | null
  // Why the draft is stale, if it is: the line under the reason must not promise an open incident that isn't.
  staleReason?: StaleReason | null
  onConfirm: (reason: string) => void
  onCancel: () => void
  opener: DialogProps['opener']
}

// Reject with a required reason (design: Dialogs, Reject). The confirm uses the emergency colour pair: a destructive
// action, so it isn't styled as the teal primary.
const AFTER_REJECT: Record<StaleReason | 'OPEN', string> = {
  OPEN: 'The incident stays open, and you can draft a new order later.',
  INCIDENT_CHANGED: 'The incident stays open, and you can draft a new order later.',
  INCIDENT_CLOSED: 'The incident stays closed. Reopen it to draft a new order.',
  INCIDENT_MERGED: 'The incident was merged into another. Draft a new order from that one.',
}

export function RejectDialog({ sending, error, staleReason = null, onConfirm, onCancel, opener }: RejectDialogProps) {
  const formId = useId()
  const fieldId = useId()
  const [reason, setReason] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (sending) return
    setAttempt((value) => value + 1)
    const trimmed = reason.trim()
    if (!trimmed) {
      setProblem('Give a reason for rejecting')
      return
    }
    if (trimmed.length > REASON_MAX) {
      setProblem(`Keep the reason to ${REASON_MAX} characters or fewer.`)
      return
    }
    setProblem(null)
    onConfirm(trimmed)
  }

  const items = [
    ...(problem ? [{ fieldId, message: problem }] : []),
    ...(error ? [{ fieldId: '', message: error }] : []),
  ]

  return (
    <Dialog
      title="Reject this work order?"
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={
        <>
          <Button variant="secondary" ariaDisabled={sending} onClick={onCancel}>
            Cancel
          </Button>
          <Button
            variant="primary"
            className={styles.emergency}
            type="submit"
            form={formId}
            ariaDisabled={sending}
            busy={sending}
          >
            {sending ? <Spinner label="Rejecting…" /> : 'Reject work order'}
          </Button>
        </>
      }
    >
      <ErrorSummary items={items} focusKey={`${attempt}|${error}`} />
      <form id={formId} className={styles.form} onSubmit={submit} noValidate>
        <label htmlFor={fieldId} className={styles.label}>
          Reason (required)
        </label>
        <textarea
          id={fieldId}
          className={styles.textarea}
          rows={3}
          value={reason}
          aria-invalid={problem ? true : undefined}
          aria-describedby={`${fieldId}-count`}
          onChange={(event) => setReason(event.target.value)}
        />
        <p id={`${fieldId}-count`} className={[styles.counter, reason.length > REASON_MAX ? styles.over : ''].join(' ')}>
          {reason.length} / {REASON_MAX}
        </p>
        <p className={styles.hint}>{AFTER_REJECT[staleReason ?? 'OPEN']}</p>
      </form>
    </Dialog>
  )
}
