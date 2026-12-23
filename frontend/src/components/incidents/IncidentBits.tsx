import { CircleHelp, Construction, MapPinOff, Siren, TreeDeciduous, Waves, Zap, type LucideIcon } from 'lucide-react'
import { DAMAGE_TYPE_LABEL, locationText } from '../../lib/incidentLabels'
import { BAND_ICON, BAND_LABEL, bandKey } from '../../lib/priority'
import type { DamageType, LocationSource, PriorityBand } from '../../types/incident'
import styles from './IncidentBits.module.css'

// Number over word, fixed width so every row's text lines up. "(capped)" never goes here (design, Screen D).
export function PriorityBadge({ priority, band }: { priority: number | null; band: PriorityBand | null }) {
  const key = bandKey(band)
  const Icon = band ? BAND_ICON[band] : null
  return (
    <span className={`${styles.badge} ${styles[`band-${key}`]}`}>
      <span className={styles.badgeNumber}>{priority === null ? '…' : priority}</span>
      <span className={styles.badgeWord}>
        {Icon && <Icon className={styles.badgeIcon} aria-hidden="true" focusable="false" />}
        {BAND_LABEL[key]}
      </span>
    </span>
  )
}

const TYPE_ICON: Record<DamageType | 'unclassified', LucideIcon> = {
  fallen_tree: TreeDeciduous,
  flooding: Waves,
  road_damage: Construction,
  downed_line: Zap,
  unclassified: CircleHelp,
}

export function DamageTypeLabel({ type, className }: { type: DamageType | null; className?: string }) {
  const key = type ?? 'unclassified'
  const Icon = TYPE_ICON[key]
  return (
    <span className={[styles.typeLabel, className].filter(Boolean).join(' ')}>
      <Icon className={styles.typeIcon} aria-hidden="true" focusable="false" />
      <span>{DAMAGE_TYPE_LABEL[key]}</span>
    </span>
  )
}

// An outlined chip, lighter than the badge, so it never reads as a rank (D7: it changes no priority).
export function EmergencyFlag() {
  return (
    <span className={styles.flag}>
      <Siren className={styles.flagIcon} aria-hidden="true" focusable="false" />
      May be an emergency
    </span>
  )
}

export function LocationText({
  source,
  radiusM,
  located,
}: {
  source: LocationSource
  radiusM: number | null
  located: boolean
}) {
  const text = locationText(source, radiusM, located)
  if (source === 'none' || !located) {
    return (
      <span className={styles.location}>
        <MapPinOff className={styles.locationIcon} aria-hidden="true" focusable="false" />
        {text}
      </span>
    )
  }
  return <span className={styles.location}>{text}</span>
}
