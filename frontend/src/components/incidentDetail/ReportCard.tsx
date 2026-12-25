import { TriangleAlert } from 'lucide-react'
import type { MouseEvent } from 'react'
import { joinedBecause } from '../../lib/evidence'
import { distanceM } from '../../lib/geo'
import { formatClockTime, locationText } from '../../lib/incidentLabels'
import type { Centroid, Extraction, Hazards, IncidentEvent, IncidentReport } from '../../types/incident'
import { DamageTypeLabel, EmergencyFlag } from '../incidents/IncidentBits'
import { Button } from '../ui/Button'
import { Spinner } from '../ui/Spinner'
import styles from './ReportCard.module.css'
import { ReportPhoto } from './ReportPhoto'

export interface ReportCardProps {
  report: IncidentReport
  // 1-based by arrival, for reading the cards on this page only.
  number: number
  reports: readonly IncidentReport[]
  history: readonly IncidentEvent[]
  centroid: Centroid | null
  minConfidence: number
  // False on a closed incident and when it's the only report (a split could never succeed).
  selectable: boolean
  selected: boolean
  onToggle: (reportId: string) => void
  // The merge that brought this report in, when it can still be undone.
  undoEvent: IncidentEvent | null
  onUndo: (event: IncidentEvent) => void
}

const RECEIVED_LATE_MS = 60_000
const PERCENT = 100
const LABEL_WORDS = 8

const SEVERITY_WORD = { low: 'Low severity', medium: 'Medium severity', high: 'High severity' } as const

function hazardWords(hazards: Partial<Hazards> | null): string[] {
  const words: string[] = []
  if (!hazards) return words
  if (hazards.roadBlocked) words.push('Road blocked')
  if (hazards.liveWire) words.push('Live wire')
  if (hazards.structureHit) words.push('Structure hit')
  if (hazards.vehicleInvolved) words.push('Vehicle involved')
  if (hazards.waterDepth === 'shallow') words.push('Water shallow')
  if (hazards.waterDepth === 'deep') words.push('Water deep')
  return words
}

function summaryOf(extraction: Extraction): string | null {
  return extraction.status === 'succeeded' ? extraction.summary : null
}

function firstWords(text: string | null): string | null {
  if (!text) return null
  const words = text.trim().split(/\s+/)
  return words.length > LABEL_WORDS ? `${words.slice(0, LABEL_WORDS).join(' ')}…` : words.join(' ')
}

const percent = (value: number) => `${Math.round(value * PERCENT)}%`

function ReadAs({ extraction, minConfidence }: { extraction: Extraction; minConfidence: number }) {
  if (extraction.status === 'pending') {
    return (
      <p className={styles.readAs} aria-busy="true">
        <Spinner label="Analysing…" />
      </p>
    )
  }
  if (extraction.status === 'failed') {
    return (
      <p className={`${styles.readAs} ${styles.failed}`}>
        <TriangleAlert className={styles.icon} aria-hidden="true" focusable="false" />
        Couldn’t analyse this report.
      </p>
    )
  }
  const details = [
    extraction.severity ? SEVERITY_WORD[extraction.severity] : null,
    ...hazardWords(extraction.hazards),
    extraction.confidence === null ? null : `${percent(extraction.confidence)} sure`,
  ].filter(Boolean)
  return (
    <>
      <p className={styles.readAs}>
        <span className={styles.readAsLabel}>Read as</span>
        <DamageTypeLabel type={extraction.damageType} />
        <span>{`· ${details.join(' · ')}`}</span>
        {extraction.peopleInDanger && <EmergencyFlag />}
      </p>
      {extraction.lowConfidence && (
        <p className={styles.secondary}>
          Too unsure to classify (below {percent(minConfidence)}) — treated as unclassified.
        </p>
      )}
      {extraction.summary && <p className={styles.secondary}>Model summary: “{extraction.summary}”</p>}
    </>
  )
}

// One report on the incident page (design: Report card). The header is the checkbox's whole hit area.
export function ReportCard({
  report,
  number,
  reports,
  history,
  centroid,
  minConfidence,
  selectable,
  selected,
  onToggle,
  undoEvent,
  onUndo,
}: ReportCardProps) {
  const headingId = `report-${report.id}-heading`
  const sent = formatClockTime(report.submittedAt)
  const late = Date.parse(report.receivedAt) - Date.parse(report.submittedAt) > RECEIVED_LATE_MS
  const summary = summaryOf(report.extraction)
  const joined = joinedBecause(report, reports, history)
  const located = report.location !== null
  const location = [locationText(report.locationSource, report.locationAccuracyM, located)]
  if (report.location && centroid) location.push(`${Math.round(distanceM(report.location, centroid))} m from the incident centre`)

  const toggleFromHeader = (event: MouseEvent<HTMLDivElement>) => {
    if (!selectable || (event.target as HTMLElement).closest('input')) return
    onToggle(report.id)
  }

  return (
    <article
      className={[styles.card, selected ? styles.selected : ''].filter(Boolean).join(' ')}
      aria-labelledby={headingId}
    >
      {/* The checkbox handles keyboard input; the click handler only widens its hit area. */}
      <div className={[styles.header, selectable ? styles.headerSelectable : ''].join(' ')} onClick={toggleFromHeader}>
        {selectable && (
          <input
            type="checkbox"
            className={styles.checkbox}
            checked={selected}
            onChange={() => onToggle(report.id)}
            aria-label={`Select report ${number}: ${summary ?? firstWords(report.text) ?? `sent at ${sent}`}`}
          />
        )}
        <h3 id={headingId} className={styles.heading}>
          Report {number}
        </h3>
        <span className={styles.times}>
          {` · ${sent}`}
          {late && ` · received ${formatClockTime(report.receivedAt)}`}
        </span>
      </div>

      {joined && <p className={styles.joined}>{joined}</p>}
      {undoEvent && (
        <div>
          <Button variant="text" className={styles.undo} onClick={() => onUndo(undoEvent)}>
            Undo this merge ({formatClockTime(undoEvent.createdAt)})
          </Button>
        </div>
      )}

      <div className={[styles.body, report.photoUrl ? styles.withPhoto : ''].filter(Boolean).join(' ')}>
        {report.photoUrl && (
          <ReportPhoto
            url={report.photoUrl}
            alt={`Photo from report ${number}, sent at ${sent}${summary ? `: ${summary}` : ''}`}
          />
        )}
        <div className={styles.text}>
          {report.text ? (
            <p className={styles.words}>“{report.text}”</p>
          ) : (
            <p className={styles.secondary}>No words — photo only.</p>
          )}
          <ReadAs extraction={report.extraction} minConfidence={minConfidence} />
          <p className={styles.secondary}>{location.join(' · ')}</p>
        </div>
      </div>
    </article>
  )
}
