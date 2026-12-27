import { useId, useRef } from 'react'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'
import styles from './DecisionBar.module.css'

export interface DecisionBarProps {
  // The first reason from the design's ordered table, or null when Approve may run.
  approveReason: string | null
  saveReason: string | null
  saving: boolean
  approving: boolean
  // True while a text input has focus: below --bp-tablet the bar stops being fixed, so it never covers the field.
  staticPosition: boolean
  onSave: () => void
  onApprove: () => void
  onReject: () => void
}

// Save · Approve · Reject… (design: Decision bar). Approve is the page's one primary and is aria-disabled, never
// disabled, so keyboard and screen-reader users can reach it and hear why; activating it then moves focus to the
// reason. Only one reason shows at a time, so the line never grows.
export function DecisionBar({
  approveReason,
  saveReason,
  saving,
  approving,
  staticPosition,
  onSave,
  onApprove,
  onReject,
}: DecisionBarProps) {
  const reasonId = useId()
  const saveReasonId = useId()
  const reasonRef = useRef<HTMLParagraphElement>(null)

  return (
    <div className={[styles.bar, staticPosition ? styles.static : ''].join(' ')}>
      <div role="status">
        {approveReason && (
          <p id={reasonId} ref={reasonRef} className={styles.reason} tabIndex={-1}>
            {approveReason}
          </p>
        )}
      </div>
      <div className={styles.buttons}>
        <Button
          variant="secondary"
          className={styles.save}
          ariaDisabled={saveReason !== null || saving}
          busy={saving}
          aria-describedby={saveReason ? saveReasonId : undefined}
          onClick={onSave}
        >
          {saving ? <Spinner label="Saving…" /> : 'Save changes'}
        </Button>
        {saveReason && (
          <span id={saveReasonId} className="visually-hidden">
            {saveReason}
          </span>
        )}
        <Button
          variant="primary"
          className={styles.approve}
          ariaDisabled={approveReason !== null || approving}
          busy={approving}
          aria-describedby={approveReason ? reasonId : undefined}
          onBlockedClick={() => {
            if (approveReason) reasonRef.current?.focus()
          }}
          onClick={onApprove}
        >
          {approving ? <Spinner label="Approving…" /> : 'Approve'}
        </Button>
        <Button variant="danger-text" className={styles.reject} onClick={onReject}>
          Reject…
        </Button>
      </div>
    </div>
  )
}
