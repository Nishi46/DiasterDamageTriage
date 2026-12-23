import type { DamageType, IncidentStatus, LocationSource } from '../types/incident'

export const DAMAGE_TYPE_LABEL: Record<DamageType | 'unclassified', string> = {
  fallen_tree: 'Fallen tree',
  flooding: 'Flooding',
  road_damage: 'Road damage',
  downed_line: 'Downed line or pole',
  unclassified: 'Unclassified',
}

export const STATUS_LABEL: Record<IncidentStatus, string> = {
  open: 'Open',
  closed: 'Closed',
  merged: 'Merged',
}

// The same ±35 m means different things depending on where it came from, so the source is always shown.
const SOURCE_TEXT: Record<Exclude<LocationSource, 'none'>, string> = {
  gps: 'GPS',
  exif: 'from photo',
  manual: 'pin placed',
  landmark: 'landmark',
}

const SOURCE_SPOKEN: Record<Exclude<LocationSource, 'none'>, string> = {
  gps: 'from GPS',
  exif: 'from photo',
  manual: 'from a placed pin',
  landmark: 'from a landmark',
}

export const LOCATION_UNKNOWN = 'Location unknown'

// `located` is false when the incident has no centroid, whatever the stored source says.
export function locationText(source: LocationSource, radiusM: number | null, located = true): string {
  if (source === 'none' || !located) return LOCATION_UNKNOWN
  const label = SOURCE_TEXT[source]
  return radiusM === null ? label : `±${Math.round(radiusM)} m · ${label}`
}

export function locationSpoken(source: LocationSource, radiusM: number | null, located = true): string {
  if (source === 'none' || !located) return 'location unknown'
  const label = SOURCE_SPOKEN[source]
  return radiusM === null ? label : `plus or minus ${Math.round(radiusM)} metres ${label}`
}

const MINUTE_MS = 60_000
const HOUR_MS = 60 * MINUTE_MS
const DAY_MS = 24 * HOUR_MS

// Compact age for line 3 of a row: "now", "4m", "2h", "3d".
export function formatAge(iso: string, now: number = Date.now()): string {
  const elapsed = Math.max(0, now - Date.parse(iso))
  if (elapsed < MINUTE_MS) return 'now'
  if (elapsed < HOUR_MS) return `${Math.floor(elapsed / MINUTE_MS)}m`
  if (elapsed < DAY_MS) return `${Math.floor(elapsed / HOUR_MS)}h`
  return `${Math.floor(elapsed / DAY_MS)}d`
}

// Local wall-clock time, "14:09". The server sends UTC; converting for display is the client's job.
export function formatClockTime(iso: string | number | Date): string {
  const date = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`
}
