import { CircleCheck, CircleX } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { formatClockTime } from '../../lib/incidentLabels'
import { crewLabel } from '../../lib/workOrderForm'
import type { CrewOption, WorkOrder } from '../../types/workOrder'
import { StatusLine } from '../ui/StatusLine'
import styles from './DecidedSummary.module.css'

function decidedLine(order: WorkOrder): string {
  const by = order.decidedBy ?? 'a dispatcher'
  const at = order.decidedAt ? ` at ${formatClockTime(order.decidedAt)}` : ''
  if (order.status === 'approved') return `Approved by ${by}${at}`
  return `Rejected by ${by}${at}${order.rejectionReason ? `: “${order.rejectionReason}”` : ''}`
}

// The read-only view of an approved or rejected order (design: Decided view). Plain text and numbered lists rather
// than disabled inputs, which are hard to read; no decision bar.
export function DecidedSummary({ order, crewOptions }: { order: WorkOrder; crewOptions: readonly CrewOption[] }) {
  const baseId = useId()
  const approved = order.status === 'approved'

  const item = (label: string, value: ReactNode) => (
    <div className={styles.item}>
      <dt className={styles.label}>{label}</dt>
      <dd className={styles.value}>{value}</dd>
    </div>
  )

  const list = (key: string, label: string, items: string[]) => {
    const labelId = `${baseId}-${key}`
    return (
      <div className={styles.item}>
        <dt id={labelId} className={styles.label}>
          {label}
        </dt>
        <dd className={styles.value}>
          {items.length > 0 ? (
            <ol className={styles.list} aria-labelledby={labelId}>
              {items.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ol>
          ) : (
            <span className={styles.none}>None</span>
          )}
        </dd>
      </div>
    )
  }

  const optional = (value: string | null) => (value ? value : <span className={styles.none}>None</span>)

  return (
    <div className={styles.decided}>
      <StatusLine tone={approved ? 'success' : 'neutral'} icon={approved ? CircleCheck : CircleX}>
        <p className={styles.lead}>{decidedLine(order)}</p>
        {approved && (
          <p className={styles.sub}>
            This order is final. To change the job, reopen or split the incident and draft again.
          </p>
        )}
      </StatusLine>
      <dl className={styles.fields}>
        {item('Description', <p className={styles.description}>{order.description}</p>)}
        {item('Location note', optional(order.locationNote))}
        {item('Crew', crewLabel(order.crewType, crewOptions))}
        {list('equipment', 'Equipment', order.equipment)}
        {list('safety', 'Safety notes', order.safetyNotes)}
        {item('Notes for the crew', optional(order.dispatcherNotes))}
      </dl>
    </div>
  )
}
