import { postJson } from '../lib/api'
import type { IncidentFilter, IncidentListResponse, IncidentMapResponse, IncidentSort } from '../types/incident'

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
