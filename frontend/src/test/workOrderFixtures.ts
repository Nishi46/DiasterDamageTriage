import type { IncidentNow, WorkOrder, WorkOrderView } from '../types/workOrder'

// The design's example order: a fallen tree on Main St, drafted at 14:12 from 3 reports. Times are UTC; tests
// compare against formatClockTime, so they pass in any time zone.

export const T_DRAFTED = '2026-12-22T14:12:00Z'
export const T_DECIDED = '2026-12-22T14:20:00Z'

export function makeWorkOrder(overrides: Partial<WorkOrder> = {}): WorkOrder {
  return {
    id: 'w1',
    incidentId: 'inc-6f1',
    incidentVersion: 5,
    status: 'draft',
    version: 2,
    title: 'Fallen tree — Main St near the school (3 reports)',
    description: 'A large oak is down across both lanes of Main St near the school, blocking traffic.',
    descriptionSource: 'llm',
    descriptionModel: 'gemini-3.5-flash-lite',
    promptVersion: 'wo-v1',
    damageType: 'fallen_tree',
    priority: 82,
    priorityReasons: [
      { code: 'ROAD_BLOCKED', label: 'Road is blocked', points: 30 },
      { code: 'TYPE_FALLEN_TREE', label: 'Fallen tree', points: 25 },
    ],
    hazards: { roadBlocked: true, liveWire: false, structureHit: false, vehicleInvolved: false, waterDepth: 'none' },
    location: { lat: 37.66241, lon: -121.87472 },
    radiusM: 35,
    incidentReportCount: 3,
    locationNote: 'Main St near the school',
    crewType: 'tree_crew',
    equipment: ['Chainsaw', 'Chipper', 'Cones'],
    safetyNotes: ['Check for wires tangled in branches before cutting.'],
    dispatcherNotes: null,
    editedFields: [],
    decidedBy: null,
    decidedAt: null,
    rejectionReason: null,
    isStale: false,
    staleReason: null,
    mergedIntoId: null,
    draftedAt: T_DRAFTED,
    createdAt: T_DRAFTED,
    updatedAt: T_DRAFTED,
    ...overrides,
  }
}

export function makeIncidentNow(overrides: Partial<IncidentNow> = {}): IncidentNow {
  return {
    id: 'inc-6f1',
    status: 'open',
    version: 5,
    mergedIntoId: null,
    reportCount: 3,
    priority: 82,
    hazards: { roadBlocked: true, liveWire: false, structureHit: false, vehicleInvolved: false, waterDepth: 'none' },
    location: { lat: 37.66241, lon: -121.87472 },
    peopleInDanger: false,
    locationSource: 'gps',
    ...overrides,
  }
}

export const CREW_OPTIONS = [
  { value: 'tree_crew', label: 'Tree crew' },
  { value: 'road_crew', label: 'Road crew' },
  { value: 'flood_response', label: 'Flood response' },
  { value: 'utility_liaison', label: 'Utility liaison' },
]

export function makeView(
  order: Partial<WorkOrder> = {},
  incident: Partial<IncidentNow> = {},
): WorkOrderView {
  return { workOrder: makeWorkOrder(order), incident: makeIncidentNow(incident), crewOptions: CREW_OPTIONS }
}

// A stale view: the incident gained a report after drafting.
export function staleView(order: Partial<WorkOrder> = {}, incident: Partial<IncidentNow> = {}): WorkOrderView {
  return makeView(
    { isStale: true, staleReason: 'INCIDENT_CHANGED', ...order },
    { version: 6, reportCount: 4, ...incident },
  )
}

// The same order as the server sends it (snake_case), for API client tests.
export const WIRE_VIEW = {
  work_order: {
    id: 'w1',
    incident_id: 'inc-6f1',
    incident_version: 5,
    status: 'draft',
    version: 2,
    title: 'Fallen tree — Main St near the school (3 reports)',
    description: 'A large oak is down.',
    description_source: 'llm',
    description_model: 'gemini-3.5-flash-lite',
    prompt_version: 'wo-v1',
    damage_type: 'fallen_tree',
    priority: 82,
    priority_reasons: [{ code: 'ROAD_BLOCKED', label: 'Road is blocked', points: 30 }],
    hazards: { road_blocked: true, live_wire: false, structure_hit: false, vehicle_involved: false, water_depth: 'none' },
    location: { lat: 37.6624, lon: -121.8747 },
    radius_m: 35,
    incident_report_count: 3,
    location_note: 'Main St near the school',
    crew_type: 'tree_crew',
    equipment: ['Chainsaw'],
    safety_notes: ['Stay back'],
    dispatcher_notes: null,
    edited_fields: ['location_note'],
    decided_by: null,
    decided_at: null,
    rejection_reason: null,
    is_stale: false,
    stale_reason: null,
    merged_into_id: null,
    drafted_at: T_DRAFTED,
    created_at: T_DRAFTED,
    updated_at: T_DRAFTED,
  },
  incident: {
    id: 'inc-6f1',
    status: 'open',
    version: 5,
    merged_into_id: null,
    report_count: 3,
    priority: 82,
    hazards: { road_blocked: true, live_wire: false, structure_hit: false, vehicle_involved: false, water_depth: 'none' },
    location: { lat: 37.6624, lon: -121.8747 },
    people_in_danger: false,
    location_source: 'gps',
  },
  crew_options: [{ value: 'tree_crew', label: 'Tree crew' }],
}
