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
