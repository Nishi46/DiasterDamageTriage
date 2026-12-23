import { X } from 'lucide-react'
import type { ReactNode } from 'react'
import { formatClockTime, locationText } from '../../lib/incidentLabels'
import type { IncidentListItem, IncidentMapPoint } from '../../types/incident'
import { DamageTypeLabel, EmergencyFlag, PriorityBadge } from './IncidentBits'
import styles from './IncidentPreview.module.css'

// 'point': a pin whose row isn't in the loaded list pages, so only the map's fields are known.
// 'gone': the selected incident left this view on a refresh (merged, closed or filtered out). Feature 7's
// GET /incident upgrades this to the merged-away card (task 58).
export type PreviewContent =
  | { kind: 'item'; item: IncidentListItem }
  | { kind: 'point'; point: IncidentMapPoint }
  | { kind: 'gone' }

export interface IncidentPreviewProps {
  content: PreviewContent
  onClose: () => void
}

function reportsText(count: number): string {
  return count === 1 ? '1 report' : `${count} reports`
}

function Reasons({ item }: { item: IncidentListItem }) {
  if (item.priority === null) return <p className={styles.unranked}>Not ranked yet.</p>
  const sum = item.priorityReasons.reduce((total, reason) => total + reason.points, 0)
  return (
    <table className={styles.reasons}>
      <tbody>
        {item.priorityReasons.map((reason) => (
          <tr key={reason.code}>
            <th scope="row" className={styles.reasonLabel}>
              {reason.label}
            </th>
            <td className={styles.points}>{`+${reason.points}`}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr className={styles.totalRow}>
          <th scope="row" className={styles.reasonLabel}>
            Priority
          </th>
          <td className={styles.points}>
            {item.priorityCapped ? `${item.priority} (capped from ${sum})` : String(item.priority)}
          </td>
        </tr>
      </tfoot>
    </table>
  )
}

// Floating card at the bottom left of the map (W1: at every width; the sheet and docked strip come later).
// The design's "Open incident" primary arrives with the incident page in Feature 7 (task 58): a link to a route
// that doesn't exist yet would land on Not Found.
export function IncidentPreview({ content, onClose }: IncidentPreviewProps) {

  let body: ReactNode
  if (content.kind === 'gone') {
    body = (
      <p className={styles.gone}>
        This incident is no longer in this view.
      </p>
    )
  } else if (content.kind === 'point') {
    const { point } = content
    const meta = [point.radiusM === null ? null : `±${Math.round(point.radiusM)} m`, reportsText(point.reportCount)]
    body = (
      <>
        <div className={styles.head}>
          <PriorityBadge priority={point.priority} band={point.priorityBand} />
          <div className={styles.headText}>
            <DamageTypeLabel type={point.damageType} className={styles.type} />
          </div>
        </div>
        <p className={styles.meta}>{meta.filter(Boolean).join(' · ')}</p>
      </>
    )
  } else {
    const { item } = content
    const meta = [
      locationText(item.locationSource, item.radiusM, item.centroid !== null),
      reportsText(item.reportCount),
      `updated ${formatClockTime(item.updatedAt)}`,
    ]
    body = (
      <>
        <div className={styles.head}>
          <PriorityBadge priority={item.priority} band={item.priorityBand} />
          <div className={styles.headText}>
            {item.status === 'closed' && <span className={styles.closed}>Closed</span>}
            <DamageTypeLabel type={item.damageType} className={styles.type} />
            {item.peopleInDanger && <EmergencyFlag />}
          </div>
        </div>
        {item.peopleInDanger && (
          <p className={styles.provenance}>
            A report mentions people at risk. A model read this from the report text; it doesn't change the rank.
          </p>
        )}
        {item.summary && <p className={styles.summary}>{item.summary}</p>}
        <h3 className={styles.reasonsTitle}>Why it ranks here</h3>
        <Reasons item={item} />
        <p className={styles.meta}>{meta.join(' · ')}</p>
      </>
    )
  }

  return (
    <section aria-label="Incident preview" className={styles.card}>
      <button type="button" className={styles.close} aria-label="Close preview" onClick={onClose}>
        <X className={styles.closeIcon} aria-hidden="true" focusable="false" />
      </button>
      {body}
    </section>
  )
}
