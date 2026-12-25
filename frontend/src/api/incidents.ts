import { getJson, postJson } from '../lib/api'
import type {
  CloseIncidentRequest,
  IncidentDetail,
  IncidentFilter,
  IncidentListResponse,
  IncidentMapResponse,
  IncidentSort,
  IncidentStatusResponse,
  ReopenIncidentRequest,
  SplitIncidentRequest,
  SplitIncidentResponse,
  UndoMergeRequest,
  UndoMergeResponse,
} from '../types/incident'

export interface ListIncidentsRequest {
  filter: IncidentFilter
  // Omitted means the server's default: priority desc, unranked last, then oldest first.
  sort?: IncidentSort
  offset: number
  limit: number
}

export interface MapIncidentsRequest {
  filter: IncidentFilter
}

export function listIncidents(request: ListIncidentsRequest, signal?: AbortSignal): Promise<IncidentListResponse> {
  return postJson<IncidentListResponse>('/api/v1/incidents/list', request, { signal })
}

export function mapIncidents(request: MapIncidentsRequest, signal?: AbortSignal): Promise<IncidentMapResponse> {
  return postJson<IncidentMapResponse>('/api/v1/incidents/map', request, { signal })
}

// Feature 7: one incident and the dispatcher's actions on it. Every action sends the version the page shows, so a
// stale page gets 409 instead of changing something it didn't see.

export function getIncident(id: string, signal?: AbortSignal): Promise<IncidentDetail> {
  return getJson<IncidentDetail>(`/api/v1/incident?id=${encodeURIComponent(id)}`, { signal })
}

export function splitIncident(request: SplitIncidentRequest): Promise<SplitIncidentResponse> {
  return postJson<SplitIncidentResponse>('/api/v1/incident/split', request)
}

export function undoMerge(request: UndoMergeRequest): Promise<UndoMergeResponse> {
  return postJson<UndoMergeResponse>('/api/v1/incident/undo-merge', request)
}

export function closeIncident(request: CloseIncidentRequest): Promise<IncidentStatusResponse> {
  return postJson<IncidentStatusResponse>('/api/v1/incident/close', request)
}

export function reopenIncident(request: ReopenIncidentRequest): Promise<IncidentStatusResponse> {
  return postJson<IncidentStatusResponse>('/api/v1/incident/reopen', request)
}
