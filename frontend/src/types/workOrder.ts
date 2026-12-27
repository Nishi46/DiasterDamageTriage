// Feature 8: work orders (POST /api/v1/work-order/* and GET /api/v1/work-order). Keys are camelCase; the shared
// client converts the wire's snake_case. Field names inside `editedFields` and `changes` are values, so they stay
// snake_case ('location_note').

import type { Centroid, DamageType, Hazards, IncidentStatus, LocationSource, PriorityReason } from './incident'
import type { WorkOrderStatus } from './incident'

export type { WorkOrderStatus }
export type DescriptionSource = 'llm' | 'template'
export type StaleReason = 'INCIDENT_CHANGED' | 'INCIDENT_MERGED' | 'INCIDENT_CLOSED'

// The fields a dispatcher can edit, as the server names them.
export type EditableField =
  | 'title'
  | 'description'
  | 'location_note'
  | 'crew_type'
  | 'equipment'
  | 'safety_notes'
  | 'dispatcher_notes'

export interface WorkOrder {
  id: string
  incidentId: string
  // The incident version the facts were read at; it differs from the incident's now when the draft is stale.
  incidentVersion: number
  status: WorkOrderStatus
  version: number
  title: string
  description: string
  descriptionSource: DescriptionSource
  descriptionModel: string | null
  promptVersion: string | null
  // The drafted copy of the incident's facts (design change 8).
  damageType: DamageType | null
  priority: number | null
  priorityReasons: PriorityReason[]
  hazards: Hazards
  location: Centroid | null
  radiusM: number | null
  incidentReportCount: number
  locationNote: string | null
  crewType: string
  equipment: string[]
  safetyNotes: string[]
  dispatcherNotes: string | null
  editedFields: string[]
  decidedBy: string | null
  decidedAt: string | null
  rejectionReason: string | null
  isStale: boolean
  staleReason: StaleReason | null
  // Set only when staleReason is INCIDENT_MERGED.
  mergedIntoId: string | null
  draftedAt: string
  createdAt: string
  updatedAt: string
}

// The incident as it is now, for the facts panel's live line and the stale banner.
export interface IncidentNow {
  id: string
  status: IncidentStatus
  version: number
  mergedIntoId: string | null
  reportCount: number
  priority: number | null
  hazards: Hazards
  location: Centroid | null
  peopleInDanger: boolean
  // The most precise active report's source, as on the incident list; 'none' when the incident has no centroid.
  locationSource: LocationSource
}

export interface CrewOption {
  value: string
  label: string
}

export interface WorkOrderView {
  workOrder: WorkOrder
  // Null when the incident is gone (soft-deleted); the order then reads as INCIDENT_CLOSED.
  incident: IncidentNow | null
  crewOptions: CrewOption[]
}

export interface DraftWorkOrderResponse extends WorkOrderView {
  created: boolean
}

export interface RefreshChanges {
  updated: string[]
  kept: string[]
}

export interface RefreshWorkOrderResponse extends WorkOrderView {
  changes: RefreshChanges
}

export interface WorkOrderFieldChanges {
  title?: string
  description?: string
  // null clears it.
  locationNote?: string | null
  crewType?: string
  equipment?: string[]
  safetyNotes?: string[]
  dispatcherNotes?: string | null
}

export interface UpdateWorkOrderRequest extends WorkOrderFieldChanges {
  id: string
  version: number
}

export interface WorkOrderVersionRequest {
  id: string
  version: number
}

export interface RejectWorkOrderRequest extends WorkOrderVersionRequest {
  reason: string
}
