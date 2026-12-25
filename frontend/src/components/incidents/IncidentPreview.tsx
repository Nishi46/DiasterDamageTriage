import { useQuery } from '@tanstack/react-query'
import { X } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { getIncident } from '../../api/incidents'
import { incidentDetailKey } from '../../hooks/useIncidentDetail'
import { incidentPath } from '../../lib/evidence'
import { formatClockTime, locationText } from '../../lib/incidentLabels'
import type { IncidentListItem, IncidentMapPoint } from '../../types/incident'
import { DamageTypeLabel, EmergencyFlag, PriorityBadge } from './IncidentBits'
import { PriorityReasons } from './PriorityReasons'
import styles from './IncidentPreview.module.css'

// 'point': a pin whose row isn't in the loaded list pages, so only the map's fields are known.
// 'gone': the selected incident left this view on a refresh (merged, closed or filtered out); GET /incident says
// which (live-map task 58).
export type PreviewContent =
  | { kind: 'item'; item: IncidentListItem }
  | { kind: 'point'; point: IncidentMapPoint }
  | { kind: 'gone'; id: string }

export interface IncidentPreviewProps {
  content: PreviewContent
  onClose: () => void
}

function reportsText(count: number): string {
  return count === 1 ? '1 report' : `${count} reports`
}

function OpenIncident({ id }: { id: string }) {
  return (
    <Link className={styles.open} to={incidentPath(id)}>
      Open incident
    </Link>
  )
}

// GET /incident follows merged_into_id: a different ID back means it was merged. A 404 or an error keeps the
// fallback line, which is still true.
function Gone({ id }: { id: string }) {
  const query = useQuery({ queryKey: incidentDetailKey(id), queryFn: ({ signal }) => getIncident(id, signal), retry: false })
  const detail = query.data
  if (detail && detail.id !== id) {
    return (
      <>
        <p className={styles.gone}>This incident was merged into another one.</p>
        <Link className={styles.open} to={incidentPath(detail.id)}>
          View the merged incident
        </Link>
      </>
    )
  }
  if (detail?.status === 'closed') {
    return (
      <>
        <div className={styles.head}>
          <PriorityBadge priority={detail.priority} band={detail.priorityBand} />
          <div className={styles.headText}>
            <span className={styles.closed}>Closed</span>
            <DamageTypeLabel type={detail.damageType} className={styles.type} />
          </div>
        </div>
        <OpenIncident id={detail.id} />
      </>
    )
  }
  return <p className={styles.gone}>This incident is no longer in this view.</p>
}

// Floating card at the bottom left of the map (W1: at every width; the sheet and docked strip come later).
// Open incident is its only primary.
export function IncidentPreview({ content, onClose }: IncidentPreviewProps) {
  let body: ReactNode
  if (content.kind === 'gone') {
    body = <Gone id={content.id} />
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
        <OpenIncident id={point.id} />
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
        <PriorityReasons priority={item.priority} reasons={item.priorityReasons} capped={item.priorityCapped} />
        <p className={styles.meta}>{meta.join(' · ')}</p>
        <OpenIncident id={item.id} />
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
