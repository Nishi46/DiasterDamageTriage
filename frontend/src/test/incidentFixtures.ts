import type { IncidentListItem, IncidentListResponse, IncidentMapPoint } from '../types/incident'

// A week-1 incident: unranked (priority NULL until Feature 6, contracts R12), located by GPS.
export function makeIncident(overrides: Partial<IncidentListItem> = {}): IncidentListItem {
  return {
    id: 'inc-1',
    status: 'open',
    damageType: 'fallen_tree',
    priority: null,
    priorityBand: null,
    priorityReasons: [],
    priorityCapped: false,
    locationSource: 'gps',
    summary: 'Large oak across both lanes of Main St.',
    centroid: { lat: 37.6624, lon: -121.8747 },
    radiusM: 35,
    reportCount: 1,
    peopleInDanger: false,
    version: 1,
    createdAt: '2026-12-22T14:02:11Z',
    updatedAt: '2026-12-22T14:09:40Z',
    ...overrides,
  }
}

export function makeRanked(overrides: Partial<IncidentListItem> = {}): IncidentListItem {
  return makeIncident({
    priority: 82,
    priorityBand: 'high',
    priorityReasons: [
      { code: 'ROAD_BLOCKED', label: 'Road is blocked', points: 30 },
      { code: 'FALLEN_TREE', label: 'Fallen tree', points: 25 },
      { code: 'MULTIPLE_REPORTS', label: '3 reports', points: 15 },
      { code: 'SCHOOL_NEARBY', label: 'School nearby', points: 12 },
    ],
    reportCount: 3,
    ...overrides,
  })
}

export function toMapPoint(item: IncidentListItem): IncidentMapPoint {
  if (!item.centroid) throw new Error(`incident ${item.id} has no centroid`)
  return {
    id: item.id,
    lat: item.centroid.lat,
    lon: item.centroid.lon,
    radiusM: item.radiusM,
    priority: item.priority,
    priorityBand: item.priorityBand,
    damageType: item.damageType,
    reportCount: item.reportCount,
  }
}

export function listPage(
  items: IncidentListItem[],
  { offset = 0, limit = 50, total = items.length }: { offset?: number; limit?: number; total?: number } = {},
): IncidentListResponse {
  return { items, total, offset, limit, hasMore: offset + items.length < total }
}
