import { Fragment, type MouseEvent, type ReactNode } from 'react'
import { formatAge } from '../../lib/incidentLabels'
import type { IncidentListItem } from '../../types/incident'
import { DamageTypeLabel, EmergencyFlag, LocationText, PriorityBadge } from './IncidentBits'
import styles from './IncidentRow.module.css'
import { rowAccessibleName } from './rowAccessibleName'

export interface IncidentRowProps {
  item: IncidentListItem
  optionId: string
  selected: boolean
  // Draws the keyboard cursor (aria-activedescendant), which is not the selection. True only while the list has focus.
  active: boolean
  now?: number
  // "Updated: …" in words, for a meaningful change (design, Screen D). Also read out as part of the row's name.
  tag?: string
  onClick: (event: MouseEvent<HTMLDivElement>) => void
}

export function IncidentRow({ item, optionId, selected, active, now, tag, onClick }: IncidentRowProps) {
  const located = item.centroid !== null
  const unranked = item.priority === null

  // Line 3 order (design): flag, first reason, +N more, location, (capped), age. Unranked starts "Not ranked yet".
  const line3: ReactNode[] = []
  if (unranked) line3.push('Not ranked yet')
  if (item.peopleInDanger) line3.push(<EmergencyFlag />)
  const [first, ...rest] = item.priorityReasons
  if (!unranked && first) {
    line3.push(first.label)
    if (rest.length > 0) line3.push(`+${rest.length} more`)
  }
  line3.push(<LocationText source={item.locationSource} radiusM={item.radiusM} located={located} />)
  if (item.priorityCapped) line3.push('(capped)')
  line3.push(formatAge(item.createdAt, now))

  const classes = [
    styles.row,
    tag ? styles.updated : undefined,
    selected ? styles.selected : undefined,
    active ? styles.active : undefined,
  ]
    .filter(Boolean)
    .join(' ')

  return (
    <div
      id={optionId}
      role="option"
      aria-selected={selected}
      aria-label={tag ? `${rowAccessibleName(item)}, ${tag.charAt(0).toLowerCase()}${tag.slice(1)}` : rowAccessibleName(item)}
      data-incident-id={item.id}
      data-updated={tag ? true : undefined}
      className={classes}
      onClick={onClick}
    >
      <span data-part="badge" className={styles.badge}>
        <PriorityBadge priority={item.priority} band={item.priorityBand} />
      </span>
      <span className={styles.text}>
        <span className={styles.line1}>
          <DamageTypeLabel type={item.damageType} />
          {item.status === 'closed' && <span className={styles.closed}>Closed</span>}
          {tag && (
            <span className={styles.tag} aria-hidden="true">
              {tag}
            </span>
          )}
        </span>
        <span className={styles.line2}>{item.summary ?? 'No summary yet'}</span>
        <span className={styles.line3} data-line="3">
          {line3.map((part, index) => (
            <Fragment key={index}>
              {index > 0 && ' · '}
              {part}
            </Fragment>
          ))}
        </span>
      </span>
    </div>
  )
}
