import { DAMAGE_TYPE_LABEL, locationSpoken } from '../../lib/incidentLabels'
import { BAND_LABEL } from '../../lib/priority'
import type { IncidentListItem } from '../../types/incident'

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1)
}

// "High priority 82, Fallen tree, may be an emergency, Large oak…, road is blocked and 2 more reasons,
// plus or minus 35 metres from GPS" (design, Screen D keyboard section).
export function rowAccessibleName(item: IncidentListItem): string {
  const parts: string[] = []
  parts.push(
    item.priority === null || item.priorityBand === null
      ? 'Not ranked yet'
      : `${BAND_LABEL[item.priorityBand]} priority ${item.priority}`,
  )
  parts.push(DAMAGE_TYPE_LABEL[item.damageType ?? 'unclassified'])
  if (item.peopleInDanger) parts.push('may be an emergency')
  if (item.summary) parts.push(item.summary.trim().replace(/[.\s]+$/, ''))

  const [first, ...rest] = item.priorityReasons
  if (first) {
    const more = rest.length === 0 ? '' : ` and ${rest.length} more ${rest.length === 1 ? 'reason' : 'reasons'}`
    parts.push(`${lowerFirst(first.label)}${more}`)
  }
  parts.push(locationSpoken(item.locationSource, item.radiusM, item.centroid !== null))
  if (item.priorityCapped) parts.push('priority capped')
  if (item.status === 'closed') parts.push('closed')
  return parts.join(', ')
}
