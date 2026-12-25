import type { Extraction, IncidentDetail, IncidentEvent, IncidentReport, MergeEvidence } from '../types/incident'

// The design's example incident: a fallen tree on Main St with three reports, two of them merged in by the system.
// Times are UTC; tests compare against formatClockTime, so they pass in any time zone.

export const T_REPORT_1 = '2026-12-22T14:02:00Z'
export const T_REPORT_2 = '2026-12-22T14:05:00Z'
export const T_REPORT_3 = '2026-12-22T14:09:00Z'

export function succeeded(overrides: Partial<Extract<Extraction, { status: 'succeeded' }>> = {}): Extraction {
  return {
    status: 'succeeded',
    model: 'gemini-3.5-flash-lite',
    damageType: 'fallen_tree',
    severity: 'high',
    hazards: { roadBlocked: true, liveWire: false, structureHit: false, vehicleInvolved: false, waterDepth: 'none' },
    summary: 'Large oak across both lanes of Main St near the school.',
    peopleInDanger: false,
    confidence: 0.86,
    lowConfidence: false,
    ...overrides,
  }
}

export function evidence(overrides: Partial<MergeEvidence> = {}): MergeEvidence {
  return {
    matchedReportId: 'r1',
    matchedReportSubmittedAt: T_REPORT_1,
    distanceM: 34,
    similarity: 0.91,
    timeGapS: 420,
    absorbedIncidentId: null,
    ...overrides,
  }
}

export function makeReport(overrides: Partial<IncidentReport> = {}): IncidentReport {
  return {
    id: 'r1',
    source: 'resident',
    text: 'Huge tree down across Main, can’t get past',
    photoUrl: '/api/v1/report/photo?report_id=r1',
    location: { lat: 37.6624, lon: -121.8747 },
    locationAccuracyM: 12,
    locationSource: 'gps',
    submittedAt: T_REPORT_1,
    receivedAt: T_REPORT_1,
    extraction: succeeded(),
    joinedByEventId: 'e-create',
    mergeEvidence: null,
    ...overrides,
  }
}

export function makeEvent(overrides: Partial<IncidentEvent> = {}): IncidentEvent {
  return {
    id: 'e-create',
    kind: 'create',
    actor: 'system',
    actorName: null,
    createdAt: T_REPORT_1,
    evidence: { reportId: 'r1', reason: 'no_candidate' },
    canUndo: false,
    undoneByEventId: null,
    ...overrides,
  }
}

export const REPORT_1 = makeReport()
export const REPORT_2 = makeReport({
  id: 'r2',
  text: 'There’s a tree blocking Main by the school',
  photoUrl: '/api/v1/report/photo?report_id=r2',
  location: { lat: 37.6627, lon: -121.8749 },
  submittedAt: T_REPORT_2,
  receivedAt: T_REPORT_2,
  joinedByEventId: 'e-merge-2',
  mergeEvidence: evidence({ distanceM: 61, similarity: 0.84, timeGapS: 180 }),
  extraction: succeeded({ summary: 'Tree blocking Main St by the school.' }),
})
export const REPORT_3 = makeReport({
  id: 'r3',
  text: null,
  photoUrl: '/api/v1/report/photo?report_id=r3',
  location: { lat: 37.6626, lon: -121.8746 },
  submittedAt: T_REPORT_3,
  receivedAt: T_REPORT_3,
  joinedByEventId: 'e-merge-3',
  mergeEvidence: evidence(),
  extraction: succeeded({ summary: 'Fallen oak blocking the road.' }),
})

export const EVENT_CREATE = makeEvent()
export const EVENT_MERGE_2 = makeEvent({
  id: 'e-merge-2',
  kind: 'merge',
  createdAt: T_REPORT_2,
  evidence: { reportIds: ['r2'], matchedReportId: 'r1', distanceM: 61, similarity: 0.84, timeGapS: 180, absorbedIncidentId: null },
  canUndo: true,
})
export const EVENT_MERGE_3 = makeEvent({
  id: 'e-merge-3',
  kind: 'merge',
  createdAt: T_REPORT_3,
  evidence: { reportIds: ['r3'], matchedReportId: 'r1', distanceM: 34, similarity: 0.91, timeGapS: 420, absorbedIncidentId: null },
  canUndo: true,
})

export function makeDetail(overrides: Partial<IncidentDetail> = {}): IncidentDetail {
  return {
    id: '6f1c0de0-0000-4000-8000-000000000001',
    redirectedFrom: null,
    status: 'open',
    closedReason: null,
    version: 4,
    damageType: 'fallen_tree',
    priority: 82,
    priorityBand: 'high',
    priorityCapped: false,
    priorityReasons: [
      { code: 'ROAD_BLOCKED', label: 'Road is blocked', points: 30 },
      { code: 'FALLEN_TREE', label: 'Fallen tree', points: 25 },
      { code: 'MULTIPLE_REPORTS', label: '3 reports', points: 15 },
      { code: 'SCHOOL_NEARBY', label: 'School nearby', points: 12 },
    ],
    centroid: { lat: 37.6625, lon: -121.8747 },
    radiusM: 35,
    locationSource: 'gps',
    peopleInDanger: false,
    minConfidence: 0.4,
    updatedAt: T_REPORT_3,
    reports: [REPORT_1, REPORT_2, REPORT_3],
    history: [EVENT_MERGE_3, EVENT_MERGE_2, EVENT_CREATE],
    workOrder: null,
    ...overrides,
  }
}

// The wire shape of makeDetail(), for tests that stub fetch rather than the API module.
export function toWire(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(toWire)
  if (value === null || typeof value !== 'object') return value
  return Object.fromEntries(
    Object.entries(value).map(([key, nested]) => [key.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`), toWire(nested)]),
  )
}
