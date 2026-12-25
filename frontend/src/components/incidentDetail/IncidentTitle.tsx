import { CLOSED_REASON_WORD, reportsText } from '../../lib/evidence'
import { STATUS_LABEL, formatClockTime, locationText } from '../../lib/incidentLabels'
import type { Ref } from 'react'
import type { IncidentDetail } from '../../types/incident'
import { DamageTypeLabel, PriorityBadge } from '../incidents/IncidentBits'
import { Button } from '../ui/Button'
import styles from './IncidentTitle.module.css'

export interface IncidentTitleProps {
  detail: IncidentDetail
  onCloseIncident: () => void
  onReopen: () => void
  // Close incident or Reopen, whichever shows, and the h1: the page focuses one after a close or reopen.
  statusButtonRef?: Ref<HTMLButtonElement>
  headingRef?: Ref<HTMLHeadingElement>
}

function statusWord(detail: IncidentDetail): string {
  if (detail.status === 'closed' && detail.closedReason) return `Closed — ${CLOSED_REASON_WORD[detail.closedReason]}`
  return STATUS_LABEL[detail.status]
}

// The title row: badge, the type as the page's h1, line 2, and Close incident / Reopen (secondary: the page's one
// primary belongs to the work order or the split toolbar). The emergency chip doesn't repeat here.
export function IncidentTitle({ detail, onCloseIncident, onReopen, statusButtonRef, headingRef }: IncidentTitleProps) {
  const line2 = [
    statusWord(detail),
    reportsText(detail.reports.length),
    locationText(detail.locationSource, detail.radiusM, detail.centroid !== null),
    `updated ${formatClockTime(detail.updatedAt)}`,
  ].join(' · ')

  return (
    <div className={styles.row}>
      <PriorityBadge priority={detail.priority} band={detail.priorityBand} />
      <div className={styles.text}>
        <h1 ref={headingRef} className={styles.heading} tabIndex={-1}>
          <DamageTypeLabel type={detail.damageType} className={styles.type} />
        </h1>
        <p className={styles.line2}>{line2}</p>
      </div>
      <div className={styles.action}>
        {detail.status === 'closed' ? (
          <Button ref={statusButtonRef} variant="secondary" onClick={onReopen}>
            Reopen
          </Button>
        ) : (
          <Button ref={statusButtonRef} variant="secondary" onClick={onCloseIncident}>
            Close incident
          </Button>
        )}
      </div>
    </div>
  )
}
