import { CircleAlert, Inbox } from 'lucide-react'
import type { QueueStats } from '../../types/incident'
import styles from './QueueBadge.module.css'

export interface QueueBadgeProps {
  // null until the stream's first queue.stats, and while it's offline (old counts would read as current).
  stats: QueueStats | null
  offline?: boolean
}

function waitingText({ pending, processing, failed }: QueueStats): string {
  if (pending > 0) return `${pending} waiting`
  // "All reports processed" would be untrue while one is still being worked on.
  return failed > 0 || processing > 0 ? 'Nothing waiting' : 'All reports processed'
}

// "3 waiting · 2 failed" in the header (design, Screen B). Text only for now: the queue panel it would open
// (Screen H) is a nice-to-have that isn't built, and a button that opens nothing would mislead.
export function QueueBadge({ stats, offline = false }: QueueBadgeProps) {
  if (stats === null) {
    const label = offline ? 'Queue: counts unavailable while offline' : 'Queue: waiting for the first counts'
    return (
      <p className={styles.badge} data-testid="queue-badge" aria-label={label}>
        <Inbox className={styles.icon} aria-hidden="true" focusable="false" />
        <span aria-hidden="true">…</span>
      </p>
    )
  }

  return (
    <p className={styles.badge} data-testid="queue-badge">
      <Inbox className={styles.icon} aria-hidden="true" focusable="false" />
      <span>{waitingText(stats)}</span>
      {stats.failed > 0 && (
        <>
          <span aria-hidden="true">{' · '}</span>
          <span className={styles.failed}>
            <CircleAlert className={styles.icon} aria-hidden="true" focusable="false" />
            <span data-tone="danger">{`${stats.failed} failed`}</span>
          </span>
        </>
      )}
    </p>
  )
}
