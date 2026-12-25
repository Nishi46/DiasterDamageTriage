// Types for the dispatcher screens (Feature 4). Keys are camelCase; the shared client converts the wire's snake_case.

export type DamageType = 'fallen_tree' | 'flooding' | 'road_damage' | 'downed_line'
// 'unclassified' asks for incidents whose damage type is null.
export type DamageTypeFilter = DamageType | 'unclassified'
export type IncidentStatus = 'open' | 'merged' | 'closed'
export type PriorityBand = 'high' | 'medium' | 'low'
export type LocationSource = 'gps' | 'exif' | 'manual' | 'landmark' | 'none'

export interface PriorityReason {
  code: string
  label: string
  points: number
}

export interface Centroid {
  lat: number
  lon: number
}

export interface IncidentListItem {
  id: string
  status: IncidentStatus
  damageType: DamageType | null
  // Null means "Not ranked yet" (contracts R12); 0 is a real Low score.
  priority: number | null
  priorityBand: PriorityBand | null
  priorityReasons: PriorityReason[]
  priorityCapped: boolean
  locationSource: LocationSource
  summary: string | null
  centroid: Centroid | null
  radiusM: number | null
  reportCount: number
  peopleInDanger: boolean
  version: number
  createdAt: string
  updatedAt: string
}

export interface IncidentMapPoint {
  id: string
  lat: number
  lon: number
  radiusM: number | null
  priority: number | null
  priorityBand: PriorityBand | null
  damageType: DamageType | null
  reportCount: number
}

export interface IncidentFilter {
  // Empty or missing means every type, unclassified included.
  damageTypes?: DamageTypeFilter[]
  statuses?: IncidentStatus[]
  minPriority?: number
  includeUnranked?: boolean
}

export type SortDirection = 'asc' | 'desc'
export type IncidentSort = { priority: SortDirection } | { updatedAt: SortDirection } | { createdAt: SortDirection }

export interface IncidentCounts {
  total: number
  high: number
  medium: number
  low: number
  notRanked: number
  notRankedHidden: number
  mayBeEmergency: number
}

export interface IncidentListResponse {
  items: IncidentListItem[]
  // Arrives with task 11 (week 2); the week-1 server leaves it out.
  counts?: IncidentCounts
  total: number
  offset: number
  limit: number
  hasMore: boolean
}

export interface IncidentMapResponse {
  items: IncidentMapPoint[]
  truncated: boolean
}

export type ExtractionPauseReason = 'daily_budget' | 'rate_limit'

export interface QueueStats {
  pending: number
  processing: number
  done: number
  failed: number
  extractionPaused: boolean
  reason: ExtractionPauseReason | null
  resumesAt: string | null
}

export type StreamState = 'connecting' | 'live' | 'reconnecting' | 'offline'

export interface FailedJob {
  jobId: string
  reportId: string | null
  attempts: number
  lastError: string | null
  updatedAt: string
}

export interface DispatcherSession {
  displayName: string
  expiresAt: string
}

// Feature 7: the incident page (GET /api/v1/incident and its four actions).

export type ClosedReason = 'resolved' | 'duplicate' | 'not_actionable' | 'invalid'
export type Severity = 'low' | 'medium' | 'high'
export type WaterDepth = 'none' | 'shallow' | 'deep'
export type ReportSource = 'resident' | 'simulator' | 'eval'
export type EventKind =
  | 'create'
  | 'merge'
  | 'split'
  | 'undo'
  | 'status_change'
  | 'work_order_drafted'
  | 'work_order_approved'
  | 'work_order_rejected'
export type EventActor = 'system' | 'dispatcher'

export interface Hazards {
  roadBlocked: boolean
  liveWire: boolean
  structureHit: boolean
  vehicleInvolved: boolean
  waterDepth: WaterDepth
}

export type Extraction =
  | { status: 'pending' }
  | { status: 'failed' }
  | {
      status: 'succeeded'
      model: string | null
      damageType: DamageType | null
      severity: Severity | null
      // The stored object as-is: real extractions have every key, but read each one defensively.
      hazards: Partial<Hazards> | null
      summary: string | null
      peopleInDanger: boolean
      confidence: number | null
      // Below min_confidence (D9): placed as unclassified and never merged by type.
      lowConfidence: boolean
    }

// Built from the event that added the report, when that is a merge on this incident. Missing values are null.
export interface MergeEvidence {
  matchedReportId: string | null
  matchedReportSubmittedAt: string | null
  distanceM: number | null
  similarity: number | null
  timeGapS: number | null
  absorbedIncidentId: string | null
}

export interface IncidentReport {
  id: string
  source: ReportSource
  text: string | null
  photoUrl: string | null
  location: Centroid | null
  locationAccuracyM: number | null
  locationSource: LocationSource
  submittedAt: string
  receivedAt: string
  extraction: Extraction
  joinedByEventId: string
  mergeEvidence: MergeEvidence | null
}

// The evidence object varies by kind (see the merge manager); keys arrive camelCase.
export interface EventEvidence {
  reportIds?: string[]
  reportId?: string
  matchedReportId?: string | null
  absorbedIncidentId?: string | null
  survivorIncidentId?: string | null
  distanceM?: number | null
  similarity?: number | null
  timeGapS?: number | null
  reason?: string | null
  newIncidentId?: string
  sourceIncidentId?: string
  targetIncidentId?: string
  restored?: boolean
  reportIdsMoved?: string[]
  reportIdsSkipped?: string[]
  from?: IncidentStatus
  to?: IncidentStatus
  note?: string | null
  actorName?: string | null
  [key: string]: unknown
}

export interface IncidentEvent {
  id: string
  kind: EventKind
  actor: EventActor
  actorName: string | null
  createdAt: string
  evidence: EventEvidence
  canUndo: boolean
  undoneByEventId: string | null
}

export type WorkOrderStatus = 'draft' | 'approved' | 'rejected'

// Null on the incident until Feature 8. Agreed with plan-workorder.
export interface WorkOrderSummary {
  id: string
  status: WorkOrderStatus
  isStale: boolean
  staleReason: string | null
  draftedAt: string
  decidedBy: string | null
  decidedAt: string | null
  rejectionReason: string | null
  descriptionSource: 'llm' | 'template'
  canDraft: boolean
}

export interface IncidentDetail {
  id: string
  // Set when the requested ID was merged away and this is the survivor.
  redirectedFrom: string | null
  status: IncidentStatus
  closedReason: ClosedReason | null
  version: number
  damageType: DamageType | null
  priority: number | null
  priorityBand: PriorityBand | null
  priorityCapped: boolean
  priorityReasons: PriorityReason[]
  centroid: Centroid | null
  radiusM: number | null
  locationSource: LocationSource
  peopleInDanger: boolean
  minConfidence: number
  updatedAt: string
  reports: IncidentReport[]
  history: IncidentEvent[]
  workOrder: WorkOrderSummary | null
}

export interface IncidentSideSummary {
  id: string
  version: number
  reportCount: number
  priority: number | null
}

export interface SplitIncidentRequest {
  incidentId: string
  reportIds: string[]
  expectedVersion: number
}

export interface SplitIncidentResponse {
  source: IncidentSideSummary
  created: IncidentSideSummary
  mergeBlocksCreated: number
}

export interface UndoMergeRequest {
  incidentId: string
  eventId: string
  expectedVersion: number
}

export interface UndoMergeResponse {
  source: IncidentSideSummary
  target: IncidentSideSummary & { restored: boolean }
  reportIdsMoved: string[]
  reportIdsSkipped: string[]
  mergeBlocksCreated: number
}

export interface CloseIncidentRequest {
  incidentId: string
  expectedVersion: number
  reason: ClosedReason
  note?: string
}

export interface ReopenIncidentRequest {
  incidentId: string
  expectedVersion: number
}

export interface IncidentStatusResponse {
  id: string
  status: IncidentStatus
  closedReason: ClosedReason | null
  version: number
}
