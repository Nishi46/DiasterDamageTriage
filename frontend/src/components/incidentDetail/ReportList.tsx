import { useId } from 'react'
import type { IncidentDetail, IncidentEvent } from '../../types/incident'
import { Button } from '../ui/Button'
import { ReportCard } from './ReportCard'
import styles from './ReportList.module.css'

export interface ReportListProps {
  detail: IncidentDetail
  selected: ReadonlySet<string>
  // Selected reports that left the incident on the last Reload (design: Banners).
  droppedCount: number
  onToggle: (reportId: string) => void
  onClear: () => void
  onSplit: () => void
  onUndo: (event: IncidentEvent) => void
}

// "Reports (N)" with the cards in arrival order and the selection toolbar (design: Report card, Selection toolbar).
export function ReportList({ detail, selected, droppedCount, onToggle, onClear, onSplit, onUndo }: ReportListProps) {
  const allSelectedId = useId()
  const open = detail.status === 'open'
  const total = detail.reports.length
  const selectable = open && total > 1
  const count = [...selected].filter((id) => detail.reports.some((r) => r.id === id)).length
  const allSelected = count > 0 && count === total

  let helper: string | null = null
  if (open && total === 1) helper = 'One report — nothing to split.'
  else if (selectable) helper = 'Select reports to split'

  return (
    <section className={styles.section} aria-labelledby={`${allSelectedId}-heading`}>
      <div className={styles.heading}>
        <h2 id={`${allSelectedId}-heading`} className={styles.title}>
          Reports ({total})
        </h2>
        {helper && <p className={styles.helper}>{helper}</p>}
      </div>

      {total === 0 ? (
        <p className={styles.empty}>No active reports — all were split or moved.</p>
      ) : (
        <ol className={styles.cards}>
          {detail.reports.map((report, index) => {
            const undoEvent = open
              ? (detail.history.find((e) => e.id === report.joinedByEventId && e.canUndo) ?? null)
              : null
            return (
              <li key={report.id}>
                <ReportCard
                  report={report}
                  number={index + 1}
                  reports={detail.reports}
                  history={detail.history}
                  centroid={detail.centroid}
                  minConfidence={detail.minConfidence}
                  selectable={selectable}
                  selected={selectable && selected.has(report.id)}
                  onToggle={onToggle}
                  undoEvent={undoEvent}
                  onUndo={onUndo}
                />
              </li>
            )
          })}
        </ol>
      )}

      {droppedCount > 0 && (
        <p className={styles.dropped}>
          {droppedCount === 1
            ? '1 selected report moved to another incident and was unselected.'
            : `${droppedCount} selected reports moved to another incident and were unselected.`}
        </p>
      )}

      {selectable && count > 0 && (
        <div className={styles.toolbar} role="toolbar" aria-label="Selected reports">
          <p className={styles.count}>
            {count} of {total} reports selected
          </p>
          {allSelected && (
            <p id={allSelectedId} className={styles.reason}>
              Leave at least one report in this incident.
            </p>
          )}
          <div className={styles.buttons}>
            <Button variant="text" onClick={onClear}>
              Clear
            </Button>
            <Button
              variant="primary"
              onClick={onSplit}
              ariaDisabled={allSelected}
              aria-describedby={allSelected ? allSelectedId : undefined}
            >
              Split into new incident
            </Button>
          </div>
        </div>
      )}
    </section>
  )
}
