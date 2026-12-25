import { CircleCheck, Info, RefreshCw } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { CLOSED_REASON_WORD } from '../../lib/evidence'
import { formatClockTime } from '../../lib/incidentLabels'
import type { IncidentDetail } from '../../types/incident'
import { EmergencyNotice } from '../dispatch/EmergencyNotice'
import { Button } from '../ui/Button'
import { StatusLine } from '../ui/StatusLine'
import styles from './PageBanners.module.css'

export interface PageBannersProps {
  detail: IncidentDetail
  conflict: boolean
  redirected: boolean
  // Bumped after a 409: focus moves to Reload (design: Banners).
  focusReloadKey: number
  onReload: () => void
  onReopen: () => void
}

// "Closed — resolved · by Sam at 15:02: “Crew cleared it”", from the newest close event.
function closedText(detail: IncidentDetail): string {
  const event = detail.history.find((e) => e.kind === 'status_change' && e.evidence.to === 'closed')
  const reason = detail.closedReason ? ` — ${CLOSED_REASON_WORD[detail.closedReason]}` : ''
  if (!event) return `Closed${reason}`
  const name = event.actorName ?? event.evidence.actorName
  const by = name ? ` · by ${name} at ${formatClockTime(event.createdAt)}` : ` · at ${formatClockTime(event.createdAt)}`
  const note = event.evidence.note ? `: “${event.evidence.note}”` : ''
  return `Closed${reason}${by}${note}`
}

// The banners under "Back to map", in the design's order: 911, conflict, redirected, closed.
export function PageBanners({ detail, conflict, redirected, focusReloadKey, onReload, onReopen }: PageBannersProps) {
  const reloadRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (focusReloadKey > 0) reloadRef.current?.focus()
  }, [focusReloadKey])

  return (
    <div className={styles.banners}>
      {detail.peopleInDanger && (
        <div data-banner="emergency">
          <EmergencyNotice />
        </div>
      )}
      {/* Always mounted, so the conflict text is announced when it appears. */}
      <div role="status">
        {conflict && (
          <div data-banner="conflict">
            <StatusLine
              tone="warning"
              icon={RefreshCw}
              action={
                <Button variant="secondary" ref={reloadRef} onClick={onReload}>
                  Reload
                </Button>
              }
            >
              This incident changed while you were looking. Reload to see the latest — your selection stays until you
              do.
            </StatusLine>
          </div>
        )}
      </div>
      {redirected && (
        <div data-banner="redirected">
          <StatusLine tone="neutral" icon={Info}>
            The incident you opened was merged into this one.
          </StatusLine>
        </div>
      )}
      {detail.status === 'closed' && (
        <div data-banner="closed">
          <StatusLine
            tone="neutral"
            icon={CircleCheck}
            action={
              <Button variant="secondary" onClick={onReopen}>
                Reopen
              </Button>
            }
          >
            {closedText(detail)}
          </StatusLine>
        </div>
      )}
    </div>
  )
}
