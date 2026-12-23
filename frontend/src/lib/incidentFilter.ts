import type { IncidentFilter } from '../types/incident'
import { BAND_HIGH_MIN, BAND_MEDIUM_MIN } from './priority'
import { DAMAGE_TYPE_LABEL, STATUS_LABEL } from './incidentLabels'

// The one filter week 1 uses. Task 34 adds URL parsing (`parseFilter`, `toSearch`) here, and task 43 the
// controls that change it.
export const DEFAULT_FILTER: IncidentFilter = { statuses: ['open'] }

function describeTypes(filter: IncidentFilter): string {
  const types = filter.damageTypes ?? []
  return types.length === 0 ? 'All types' : types.map((type) => DAMAGE_TYPE_LABEL[type]).join(', ')
}

function describeStatuses(filter: IncidentFilter): string {
  const statuses = filter.statuses ?? ['open']
  if (statuses.includes('open') && statuses.includes('closed')) return 'Open and closed'
  return statuses.map((status) => STATUS_LABEL[status]).join(', ')
}

function describePriority(filter: IncidentFilter): string {
  const min = filter.minPriority ?? 0
  if (min >= BAND_HIGH_MIN) return 'High only'
  if (min >= BAND_MEDIUM_MIN) return 'Medium and up'
  return 'All priorities'
}

// The collapsed filters line: "All types · Open · All priorities".
export function describeFilter(filter: IncidentFilter): string {
  return [describeTypes(filter), describeStatuses(filter), describePriority(filter)].join(' · ')
}
