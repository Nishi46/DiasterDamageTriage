import { useId, useState, type FormEvent } from 'react'
import type { ClosedReason } from '../../types/incident'
import { Button } from '../ui/Button'
import { Dialog, type DialogProps } from '../ui/Dialog'
import { ErrorSummary } from '../ui/ErrorSummary'
import { Spinner } from '../ui/Spinner'
import styles from './CloseDialog.module.css'

// The server's limit (CloseRequest.note). The counter warns past it; the server's 422 is the real check.
export const NOTE_MAX = 500

const REASONS: { value: ClosedReason; label: string }[] = [
  { value: 'resolved', label: 'Resolved — the damage has been dealt with' },
  { value: 'duplicate', label: 'Duplicate — another incident covers it' },
  { value: 'not_actionable', label: 'Not actionable — nothing for a crew to do' },
  { value: 'invalid', label: 'Invalid — not real damage' },
]

export interface CloseChoice {
  reason: ClosedReason
  note?: string
}

interface StatusDialogProps {
  sending: boolean
  error: string | null
  onCancel: () => void
  // The button that opened it, for focus on close (see Dialog).
  opener?: DialogProps['opener']
}

function Footer({ sending, label, sendingLabel, onCancel, form }: {
  sending: boolean
  label: string
  sendingLabel: string
  onCancel: () => void
  form?: string
}) {
  return (
    <>
      <Button variant="secondary" ariaDisabled={sending} onClick={onCancel}>
        Cancel
      </Button>
      <Button variant="primary" type="submit" form={form} ariaDisabled={sending} busy={sending}>
        {sending ? <Spinner label={sendingLabel} /> : label}
      </Button>
    </>
  )
}

// Close with a required reason (radio buttons, so every option and its meaning shows) and an optional note.
export function CloseDialog({ sending, error, onConfirm, onCancel, opener }: StatusDialogProps & { onConfirm: (choice: CloseChoice) => void }) {
  const formId = useId()
  const groupId = useId()
  const noteId = useId()
  const [reason, setReason] = useState<ClosedReason | null>(null)
  const [note, setNote] = useState('')
  const [missingReason, setMissingReason] = useState(false)
  const [attempt, setAttempt] = useState(0)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (sending) return
    setAttempt((value) => value + 1)
    if (!reason) {
      setMissingReason(true)
      return
    }
    const trimmed = note.trim()
    onConfirm(trimmed ? { reason, note: trimmed } : { reason })
  }

  const firstRadioId = `${groupId}-${REASONS[0].value}`
  const items = [
    ...(missingReason && !reason ? [{ fieldId: firstRadioId, message: 'Choose a reason' }] : []),
    ...(error ? [{ fieldId: '', message: error }] : []),
  ]

  return (
    <Dialog
      title="Close this incident?"
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={<Footer sending={sending} label="Close incident" sendingLabel="Closing…" onCancel={onCancel} form={formId} />}
    >
      <ErrorSummary items={items} focusKey={`${attempt}|${error}`} />
      <form id={formId} className={styles.form} onSubmit={submit} noValidate>
        <fieldset
          className={styles.group}
          role="radiogroup"
          aria-labelledby={`${groupId}-legend`}
          aria-invalid={missingReason && !reason ? true : undefined}
        >
          <legend id={`${groupId}-legend`} className={styles.legend}>
            Reason (required)
          </legend>
          {REASONS.map((option) => (
            <label key={option.value} className={styles.option} htmlFor={`${groupId}-${option.value}`}>
              <input
                id={`${groupId}-${option.value}`}
                type="radio"
                name={groupId}
                value={option.value}
                checked={reason === option.value}
                onChange={() => setReason(option.value)}
              />
              {option.label}
            </label>
          ))}
        </fieldset>
        <div className={styles.note}>
          <label htmlFor={noteId} className={styles.legend}>
            Note (optional)
          </label>
          <textarea
            id={noteId}
            className={styles.textarea}
            value={note}
            rows={3}
            aria-describedby={`${noteId}-count`}
            onChange={(event) => setNote(event.target.value)}
          />
          <p id={`${noteId}-count`} className={[styles.counter, note.length > NOTE_MAX ? styles.over : ''].join(' ')}>
            {note.length} / {NOTE_MAX}
          </p>
        </div>
        <p className={styles.hint}>Closed incidents can’t be split or undone until you reopen them.</p>
      </form>
    </Dialog>
  )
}

export function ReopenDialog({ sending, error, onConfirm, onCancel, opener }: StatusDialogProps & { onConfirm: () => void }) {
  const formId = useId()
  return (
    <Dialog
      title="Reopen this incident?"
      onClose={onCancel}
      opener={opener}
      closeDisabled={sending}
      footer={<Footer sending={sending} label="Reopen" sendingLabel="Reopening…" onCancel={onCancel} form={formId} />}
    >
      <ErrorSummary items={error ? [{ fieldId: '', message: error }] : []} focusKey={error} />
      <form
        id={formId}
        onSubmit={(event) => {
          event.preventDefault()
          if (!sending) onConfirm()
        }}
      >
        <p className={styles.hint}>It can receive new reports again.</p>
      </form>
    </Dialog>
  )
}
