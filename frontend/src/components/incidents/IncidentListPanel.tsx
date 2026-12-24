import { CircleCheck } from 'lucide-react'
import { useEffect, useState, type ReactNode, type Ref } from 'react'
import { formatClockTime } from '../../lib/incidentLabels'
import type { IncidentListItem } from '../../types/incident'
import { Button } from '../ui/Button'
import { StatusLine } from '../ui/StatusLine'
import { IncidentList, type SelectionOrigin } from './IncidentList'
import styles from './IncidentListPanel.module.css'

// Render's free tier sleeps; after this long the first load says so (spec edge case 3).
export const WAKING_AFTER_MS = 5_000
export const LIST_PAGE_SIZE = 50
const SKELETON_ROWS = 8

export interface IncidentListPanelProps {
  // 'loading' is the first load only; refetches keep the previous rows on screen.
  status: 'loading' | 'ready' | 'error'
  items: IncidentListItem[]
  total: number
  hasMore: boolean
  loadingMore: boolean
  onShowMore: () => void
  errorMessage: string | null
  onRetry: () => void
  lastSuccessAt: number | null
  selectedId: string | null
  selectionOrigin: SelectionOrigin | null
  onSelect: (id: string) => void
  now?: number
  listRef?: Ref<HTMLDivElement>
  // Updated tags by incident id, in words.
  tags?: ReadonlyMap<string, string>
  // The held-updates pill or the quiet "N incidents updated" line: above the rows, outside the listbox.
  listTop?: ReactNode
}

function FirstLoad() {
  const [waking, setWaking] = useState(false)
  useEffect(() => {
    const timer = setTimeout(() => setWaking(true), WAKING_AFTER_MS)
    return () => clearTimeout(timer)
  }, [])

  return (
    <div className={styles.firstLoad}>
      <div data-testid="list-skeleton" aria-busy="true" className={styles.skeleton}>
        <span className="visually-hidden">Loading incidents…</span>
        {Array.from({ length: SKELETON_ROWS }, (_, index) => (
          <div key={index} data-skeleton-row className={styles.skeletonRow} aria-hidden="true">
            <span className={styles.skeletonBadge} />
            <span className={styles.skeletonLines}>
              <span className={styles.skeletonLine} />
              <span className={styles.skeletonLine} />
              <span className={styles.skeletonLineShort} />
            </span>
          </div>
        ))}
      </div>
      <div role="status" aria-live="polite">
        {waking && (
          <StatusLine tone="neutral" className={styles.notice}>
            The demo server is waking up. This can take up to a minute.
          </StatusLine>
        )}
      </div>
    </div>
  )
}

// The list column below the filters line. The listbox holds only rows; every notice and button sits outside it.
export function IncidentListPanel({
  status,
  items,
  total,
  hasMore,
  loadingMore,
  onShowMore,
  errorMessage,
  onRetry,
  lastSuccessAt,
  selectedId,
  selectionOrigin,
  onSelect,
  now,
  listRef,
  tags,
  listTop,
}: IncidentListPanelProps) {
  if (status === 'loading') return <FirstLoad />

  const error = status === 'error' && (
    <StatusLine
      tone="danger"
      className={styles.notice}
      action={
        <Button variant="secondary" onClick={onRetry}>
          Retry
        </Button>
      }
    >
      <p className={styles.noticeText}>{errorMessage}</p>
      {items.length > 0 && lastSuccessAt !== null && (
        <p className={styles.noticeText}>Showing data from {formatClockTime(lastSuccessAt)}</p>
      )}
    </StatusLine>
  )

  if (items.length === 0) {
    if (error) return <div className={styles.panel}>{error}</div>
    return (
      <div className={styles.panel}>
        <div className={styles.empty}>
          <CircleCheck className={styles.emptyIcon} aria-hidden="true" focusable="false" />
          <p className={styles.emptyText}>No open incidents. New reports will appear here automatically.</p>
          <a href="/report" className={styles.emptyLink}>
            Open the resident form
          </a>
        </div>
      </div>
    )
  }

  const left = Math.max(0, total - items.length)
  return (
    <div className={styles.panel}>
      {error}
      {listTop}
      <div className={status === 'error' ? styles.stale : undefined}>
        <IncidentList
          ref={listRef}
          tags={tags}
          items={items}
          selectedId={selectedId}
          selectionOrigin={selectionOrigin}
          onSelect={onSelect}
          now={now}
        />
      </div>
      <div className={styles.footer}>
        {hasMore && left > 0 ? (
          <Button variant="secondary" busy={loadingMore} onClick={onShowMore}>
            {`Show ${Math.min(LIST_PAGE_SIZE, left)} more (${left} left)`}
          </Button>
        ) : (
          <p className={styles.end}>{total === 1 ? "That's the only incident." : `That's all ${total} incidents.`}</p>
        )}
      </div>
    </div>
  )
}
