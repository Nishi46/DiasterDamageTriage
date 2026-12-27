import { CircleSlash, GitMerge, RefreshCw } from 'lucide-react'
import { useId } from 'react'
import { Link } from 'react-router'
import { incidentPath, shortId } from '../../lib/evidence'
import { staleKind, staleSummary } from '../../lib/workOrderStale'
import type { IncidentNow, WorkOrder } from '../../types/workOrder'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'
import { StatusLine } from '../ui/StatusLine'
import styles from './WorkOrderBanners.module.css'

export interface StaleBannerProps {
  order: WorkOrder
  // Null when the incident is gone; the order then reads as INCIDENT_CLOSED.
  incident: IncidentNow | null
  // Set while there are unsaved changes: Refresh stays focusable but does nothing, and says why.
  refreshBlockedReason: string | null
  refreshing: boolean
  onRefresh: () => void
  onReject: () => void
}

// The three stale kinds (design: Banners). Always mounted as a status region, so the banner is announced when the
// stream makes the draft stale. Merged and closed have no Refresh: it would only answer INCIDENT_NOT_OPEN.
export function StaleBanner({ order, incident, refreshBlockedReason, refreshing, onRefresh, onReject }: StaleBannerProps) {
  const reasonId = useId()
  const kind = staleKind(order)

  let content = null
  if (kind === 'INCIDENT_CHANGED') {
    content = (
      <StatusLine
        tone="warning"
        icon={RefreshCw}
        className={styles.banner}
        action={
          <div className={styles.actionColumn}>
            <Button
              variant="secondary"
              ariaDisabled={refreshBlockedReason !== null || refreshing}
              busy={refreshing}
              aria-describedby={refreshBlockedReason ? reasonId : undefined}
              onClick={onRefresh}
            >
              {refreshing ? <Spinner label="Refreshing…" /> : 'Refresh draft'}
            </Button>
            {refreshBlockedReason && (
              <p id={reasonId} className={styles.reason}>
                {refreshBlockedReason}
              </p>
            )}
          </div>
        }
      >
        {staleSummary(order, incident)} Refresh it before approving. Fields you edited are kept.
      </StatusLine>
    )
  } else if (kind === 'INCIDENT_MERGED') {
    const survivor = order.mergedIntoId ?? incident?.mergedIntoId ?? null
    content = (
      <StatusLine
        tone="warning"
        icon={GitMerge}
        className={styles.banner}
        action={
          <>
            {survivor && (
              <Link className={styles.linkButton} to={incidentPath(survivor)}>
                Go to merged incident
              </Link>
            )}
            <Button variant="danger-text" onClick={onReject}>
              Reject…
            </Button>
          </>
        }
      >
        This incident was merged into incident {survivor ? shortId(survivor) : 'another'}. Reject this draft and draft
        one from the merged incident.
      </StatusLine>
    )
  } else if (kind === 'INCIDENT_CLOSED') {
    content = (
      <StatusLine
        tone="warning"
        icon={CircleSlash}
        className={styles.banner}
        action={
          <Link className={styles.linkButton} to={incidentPath(order.incidentId)}>
            Go to incident
          </Link>
        }
      >
        The incident is closed. Reject this draft, or reopen the incident to keep it.
      </StatusLine>
    )
  }

  return <div role="status">{content}</div>
}
