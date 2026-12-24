import type { IncidentListItem, PriorityBand } from '../types/incident'
import { BAND_LABEL, bandKey } from './priority'

// A move of at least this many places is worth a tag (design, Live updates).
export const MOVE_TAG_MIN_PLACES = 3
// More meaningful changes than this in one refresh show one collapsed message instead of row tags.
export const COLLAPSE_ABOVE = 5

export type ListTag =
  | { kind: 'new' }
  | {
      kind: 'band'
      priority: number | null
      band: PriorityBand | null
      previousPriority: number | null
      previousBand: PriorityBand | null
    }
  | { kind: 'moved'; direction: 'up' | 'down'; places: number }

export interface ListDiff {
  tags: Map<string, ListTag>
  // The number of meaningful changes when there are too many to tag one by one; null otherwise.
  collapsed: number | null
  newHigh: number
}

// Compares two orderings of the list. Meaningful: a new incident, a band change, or a move of 3 or more places.
export function diffForTags(prevItems: IncidentListItem[], nextItems: IncidentListItem[]): ListDiff {
  const previous = new Map(prevItems.map((item, index) => [item.id, { item, index }]))
  const tags = new Map<string, ListTag>()
  let newHigh = 0

  nextItems.forEach((item, index) => {
    const before = previous.get(item.id)
    if (!before) {
      tags.set(item.id, { kind: 'new' })
      if (item.priorityBand === 'high') newHigh += 1
      return
    }
    if (bandKey(before.item.priorityBand) !== bandKey(item.priorityBand)) {
      tags.set(item.id, {
        kind: 'band',
        priority: item.priority,
        band: item.priorityBand,
        previousPriority: before.item.priority,
        previousBand: before.item.priorityBand,
      })
      return
    }
    const places = before.index - index
    if (Math.abs(places) >= MOVE_TAG_MIN_PLACES) {
      tags.set(item.id, { kind: 'moved', direction: places > 0 ? 'up' : 'down', places: Math.abs(places) })
    }
  })

  if (tags.size > COLLAPSE_ABOVE) return { tags: new Map(), collapsed: tags.size, newHigh }
  return { tags, collapsed: null, newHigh }
}

function rank(priority: number | null, band: PriorityBand | null): string {
  if (priority === null) return BAND_LABEL.none
  return `${priority} ${BAND_LABEL[bandKey(band)]}`
}

export function describeTag(tag: ListTag): string {
  switch (tag.kind) {
    case 'new':
      return 'Updated: new'
    case 'band':
      return `Updated: now ${rank(tag.priority, tag.band)} (was ${rank(tag.previousPriority, tag.previousBand)})`
    case 'moved':
      return `Updated: moved ${tag.direction} ${tag.places}`
  }
}
