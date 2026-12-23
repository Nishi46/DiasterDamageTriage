import { CircleAlert } from 'lucide-react'
import { useState, type ChangeEvent, type Ref } from 'react'
import styles from './DescriptionField.module.css'

export const DESCRIPTION_FIELD_ID = 'report-text'
// The counter appears this many characters before the limit (design: 1,800 of 2,000).
const COUNTER_LEAD = 200

export interface DescriptionFieldProps {
  value: string
  onChange: (value: string) => void
  maxLength: number
  error?: string
  locked?: boolean
  textareaRef?: Ref<HTMLTextAreaElement>
}

const formatCount = (n: number) => n.toLocaleString('en-US')

// 0 below the counter, 1 while counting, 2 at the limit. Announcements happen only when this goes up.
function band(length: number, maxLength: number): 0 | 1 | 2 {
  if (length >= maxLength) return 2
  return length >= maxLength - COUNTER_LEAD ? 1 : 0
}

export function DescriptionField({ value, onChange, maxLength, error, locked = false, textareaRef }: DescriptionFieldProps) {
  const [announcement, setAnnouncement] = useState('')
  const current = band(value.length, maxLength)
  const counterId = `${DESCRIPTION_FIELD_ID}-counter`
  const errorId = `${DESCRIPTION_FIELD_ID}-error`

  const handleChange = (event: ChangeEvent<HTMLTextAreaElement>) => {
    if (locked) return
    const next = event.target.value
    const nextBand = band(next.length, maxLength)
    if (nextBand > current) {
      setAnnouncement(
        nextBand === 2
          ? "That's the limit."
          : `${formatCount(next.length)} of ${formatCount(maxLength)} characters used.`,
      )
    }
    onChange(next)
  }

  const describedBy = [current > 0 ? counterId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined

  return (
    <div className={styles.field}>
      <label htmlFor={DESCRIPTION_FIELD_ID} className={styles.label}>
        What&apos;s damaged? <span className={styles.optional}>(optional)</span>
      </label>
      <textarea
        ref={textareaRef}
        id={DESCRIPTION_FIELD_ID}
        className={[styles.textarea, error ? styles.invalid : ''].filter(Boolean).join(' ')}
        value={value}
        onChange={handleChange}
        maxLength={maxLength}
        rows={4}
        placeholder="e.g. Big tree down across Maple St near the school"
        readOnly={locked}
        aria-disabled={locked || undefined}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
      />
      {current === 1 && (
        <p id={counterId} className={`${styles.counter} tabular-nums`}>
          {formatCount(value.length)} / {formatCount(maxLength)}
        </p>
      )}
      {current === 2 && (
        <p id={counterId} className={`${styles.counter} ${styles.limit}`}>
          <CircleAlert className={styles.icon} aria-hidden="true" focusable="false" />
          That&apos;s the limit.
        </p>
      )}
      {error && (
        <p id={errorId} className={styles.error}>
          <CircleAlert className={styles.icon} aria-hidden="true" focusable="false" />
          {error}
        </p>
      )}
      <p className="visually-hidden" role="status" aria-live="polite">
        {announcement}
      </p>
    </div>
  )
}
