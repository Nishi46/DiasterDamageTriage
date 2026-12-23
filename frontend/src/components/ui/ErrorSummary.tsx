import { CircleAlert } from 'lucide-react'
import { useEffect, useId, useRef, type MouseEvent } from 'react'
import styles from './ErrorSummary.module.css'

export interface ErrorSummaryItem {
  // The id of the field to focus. Use '' for an error that belongs to no field.
  fieldId: string
  message: string
}

export interface ErrorSummaryProps {
  items: ErrorSummaryItem[]
  title?: string
  // Change it (for example on each send attempt) to move focus back to the summary.
  focusKey?: unknown
}

// The GOV.UK error summary. It takes focus when it appears, which is what announces it, so it has no role="alert".
export function ErrorSummary({ items, title = 'There is a problem', focusKey }: ErrorSummaryProps) {
  const ref = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const hasItems = items.length > 0

  useEffect(() => {
    if (hasItems) ref.current?.focus()
  }, [hasItems, focusKey])

  if (!hasItems) return null

  const focusField = (event: MouseEvent<HTMLAnchorElement>, fieldId: string) => {
    const field = document.getElementById(fieldId)
    if (!field) return
    event.preventDefault()
    field.scrollIntoView?.({ block: 'center' })
    field.focus()
  }

  return (
    <div ref={ref} className={styles.summary} role="region" aria-labelledby={titleId} tabIndex={-1}>
      <h2 id={titleId} className={styles.title}>
        <CircleAlert className={styles.icon} aria-hidden="true" focusable="false" />
        {title}
      </h2>
      <ul className={styles.list}>
        {items.map((item) => (
          <li key={`${item.fieldId}:${item.message}`}>
            {item.fieldId ? (
              <a href={`#${item.fieldId}`} className={styles.link} onClick={(event) => focusField(event, item.fieldId)}>
                {item.message}
              </a>
            ) : (
              item.message
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
