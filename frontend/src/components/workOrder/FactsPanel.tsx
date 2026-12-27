import { MapPinOff } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { NARROW_QUERY, useMediaQuery } from '../../hooks/useMediaQuery'
import { incidentPath, reportsText, shortId } from '../../lib/evidence'
import { DAMAGE_TYPE_LABEL, STATUS_LABEL, formatClockTime, locationText } from '../../lib/incidentLabels'
import { BAND_LABEL, bandKey, priorityBand } from '../../lib/priority'
import type { Hazards } from '../../types/incident'
import type { IncidentNow, WorkOrder } from '../../types/workOrder'
import { DamageTypeLabel, PriorityBadge } from '../incidents/IncidentBits'
import { PriorityReasons } from '../incidents/PriorityReasons'
import styles from './FactsPanel.module.css'

const COORDINATE_DECIMALS = 4

function hazardWords(hazards: Hazards): string[] {
  const words: string[] = []
  if (hazards.roadBlocked) words.push('Road blocked')
  if (hazards.liveWire) words.push('Live wire')
  if (hazards.structureHit) words.push('Structure hit')
  if (hazards.vehicleInvolved) words.push('Vehicle involved')
  if (hazards.waterDepth === 'shallow') words.push('Shallow water')
  if (hazards.waterDepth === 'deep') words.push('Deep water')
  return words
}

function locationLine(order: WorkOrder, incident: IncidentNow | null): string | null {
  if (!order.location) return null
  const coordinates = `${order.location.lat.toFixed(COORDINATE_DECIMALS)}, ${order.location.lon.toFixed(COORDINATE_DECIMALS)}`
  // The coordinates and radius are the draft's; the source is the incident's now. With no source (incident gone or
  // without a centroid), the drafted radius stands alone rather than "Location unknown" beside coordinates.
  const rest = incident && incident.locationSource !== 'none'
    ? locationText(incident.locationSource, order.radiusM)
    : order.radiusM === null
      ? null
      : `±${Math.round(order.radiusM)} m`
  return rest ? `${coordinates} · ${rest}` : coordinates
}

export interface FactsPanelProps {
  order: WorkOrder
  // Null when the incident is gone (soft-deleted).
  incident: IncidentNow | null
}

// The read-only facts the draft was built from (at drafted_at), and the incident as it is now (design: Facts panel).
// First in the DOM after the title at every width, so the comparison comes before any field. A sticky scroll region
// at wide widths; a collapsed accordion below --bp-tablet.
export function FactsPanel({ order, incident }: FactsPanelProps) {
  const narrow = useMediaQuery(NARROW_QUERY)
  const band = priorityBand(order.priority)
  const hazards = hazardWords(order.hazards)
  const location = locationLine(order, incident)
  const reasonSum = order.priorityReasons.reduce((total, reason) => total + reason.points, 0)
  const countChanged = incident !== null && incident.reportCount !== order.incidentReportCount
  const statusChanged = incident !== null && incident.status !== 'open'
  const mark = (changed: boolean, text: string): ReactNode => (changed ? <strong>{text}</strong> : text)

  const body = (
    <div className={styles.body}>
      <div className={styles.identity}>
        <PriorityBadge priority={order.priority} band={band} />
        <DamageTypeLabel type={order.damageType} />
      </div>
      <div className={styles.grid}>
        <div className={styles.block}>
          <h3 className={styles.label}>Hazards</h3>
          <p className={styles.value}>{hazards.length > 0 ? hazards.join(' · ') : 'No hazards reported'}</p>
        </div>
        <div className={styles.block}>
          <h3 className={styles.label}>Why it ranks here</h3>
          <div className={styles.reasons}>
            <PriorityReasons
              priority={order.priority}
              reasons={order.priorityReasons}
              capped={order.priority !== null && reasonSum > order.priority}
              unrankedText="Not ranked yet — the incident had no damage type."
            />
          </div>
        </div>
        <div className={styles.block}>
          <h3 className={styles.label}>Location</h3>
          {location ? (
            <>
              <p className={`${styles.value} tabular-nums`}>{location}</p>
              <Link className={styles.link} to={`/dispatch?incident=${encodeURIComponent(order.incidentId)}`}>
                Open in map
              </Link>
            </>
          ) : (
            <p className={`${styles.value} ${styles.noLocation}`}>
              <MapPinOff className={styles.icon} aria-hidden="true" focusable="false" />
              Location needs confirming
            </p>
          )}
        </div>
        <div className={styles.block}>
          {incident ? (
            <>
              <p className={`${styles.value} tabular-nums`} data-testid="live-line">
                Incident {shortId(incident.id)} · {mark(statusChanged, STATUS_LABEL[incident.status])} ·{' '}
                {mark(countChanged, reportsText(incident.reportCount))}
              </p>
              <Link className={styles.link} to={incidentPath(incident.id)}>
                Go to incident
              </Link>
            </>
          ) : (
            <p className={styles.value} data-testid="live-line">
              <strong>The incident no longer exists.</strong>
            </p>
          )}
        </div>
        <div className={styles.block}>
          <h3 className={styles.label}>Description written by</h3>
          <p className={styles.secondary}>
            {order.descriptionSource === 'llm' && order.descriptionModel
              ? `${order.descriptionModel}${order.promptVersion ? ` (prompt ${order.promptVersion})` : ''}`
              : 'the fallback template'}
          </p>
        </div>
      </div>
    </div>
  )

  if (narrow) {
    const typeWord = DAMAGE_TYPE_LABEL[order.damageType ?? 'unclassified']
    const rank = order.priority === null ? BAND_LABEL.none : `${order.priority} ${BAND_LABEL[bandKey(band)]}`
    return (
      <section className={styles.panel} aria-label="Facts from the incident">
        <details className={styles.details}>
          <summary className={styles.summary}>
            From the incident ({rank} · {typeWord} · {reportsText(incident?.reportCount ?? order.incidentReportCount)})
          </summary>
          <p className={styles.heading}>From the incident · at {formatClockTime(order.draftedAt)}</p>
          {body}
        </details>
      </section>
    )
  }

  return (
    <section className={`${styles.panel} ${styles.sticky}`} aria-label="Facts from the incident" tabIndex={0}>
      <h2 className={styles.heading}>From the incident · at {formatClockTime(order.draftedAt)}</h2>
      {body}
    </section>
  )
}
